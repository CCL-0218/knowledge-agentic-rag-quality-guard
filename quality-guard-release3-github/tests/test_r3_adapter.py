import asyncio
import copy
import json
import secrets

import httpx
import pytest

from app import adapter
from app.security import CIPHER


def response():
    context = {"doc_id": "demo-doc", "chunk_id": "final", "text": "脱敏教学上下文"}
    return {"request_id": "test-request", "question": "测试问题", "kb_id": "test-kb",
            "top_k": 5, "rerank_enabled": False, "previous_question": "前一问",
            "status": "answered", "cause": "answered", "answer": "测试回答",
            "attempts": [
                {"query": "首轮", "retrieved": [{"doc_id": "demo-doc", "chunk_id": "first", "rank": 1}], "contexts": []},
                {"query": "补查", "retrieved": [], "contexts": [context]}],
            "citations": [context], "latency_ms": 10, "retries": 1,
            "trace": ["retrieve", "generate"], "search": "http",
            "generation": "test", "model": None, "token_usage": None, "extract_chars": None}


def request_body():
    return {"question": "测试问题", "kb_id": "test-kb", "top_k": 5,
            "rerank_enabled": False, "previous_question": "前一问"}


def mock_client(monkeypatch, handler):
    original = httpx.AsyncClient
    monkeypatch.setattr(adapter.httpx, "AsyncClient",
                        lambda **kwargs: original(transport=httpx.MockTransport(handler), **kwargs))


def config():
    return {"mode": "http", "base_url": "https://brain.test", "timeout_seconds": 1}


def test_exact_request_bearer_and_separate_retrieval_contexts(monkeypatch, caplog):
    secret = secrets.token_urlsafe(32)
    called = []
    def respond(req):
        assert req.method == "POST" and req.url.path == "/api/evaluation/query"
        assert secrets.compare_digest(req.headers["Authorization"], "Bearer " + secret)
        called.append(json.loads(req.content))
        return httpx.Response(200, json=response())
    mock_client(monkeypatch, respond)
    cfg = config() | {"api_key_encrypted": CIPHER.encrypt(secret.encode()).decode()}
    record = asyncio.run(adapter.query(cfg, request_body()))
    assert called == [request_body()]
    assert record["first_retrieved"][0]["chunk_id"] == "first"
    assert record["final_contexts"][0]["chunk_id"] == "final"
    assert record["response"] == response()
    assert secret not in json.dumps(record) and secret not in caplog.text


@pytest.mark.parametrize("status", [401, 403, 500])
def test_http_errors_do_not_include_upstream_body(monkeypatch, status):
    secret = secrets.token_urlsafe(32)
    mock_client(monkeypatch, lambda req: httpx.Response(status, text=secret))
    with pytest.raises(ValueError, match=f"HTTP {status}") as exc:
        asyncio.run(adapter.query(config(), request_body()))
    assert secret not in str(exc.value)


def test_invalid_json_and_timeout_are_safe(monkeypatch):
    secret = secrets.token_urlsafe(32)
    mock_client(monkeypatch, lambda req: httpx.Response(200, text=secret))
    with pytest.raises(ValueError, match="不是 JSON") as exc:
        asyncio.run(adapter.query(config(), request_body()))
    assert secret not in str(exc.value)
    # Restore before replacing again, avoiding nested mock clients.
    monkeypatch.undo()
    def timeout(req):
        raise httpx.ReadTimeout(secret, request=req)
    mock_client(monkeypatch, timeout)
    with pytest.raises(TimeoutError, match="请求超时") as exc:
        asyncio.run(adapter.query(config(), request_body()))
    assert secret not in str(exc.value)


@pytest.mark.parametrize("extra", [{"chunk_size": 512}, {"tenant_id": "demo"}, {"top_k": 21}])
def test_invalid_request_is_rejected_before_network(monkeypatch, extra):
    def unexpected(req):
        pytest.fail("Invalid request reached upstream")
    mock_client(monkeypatch, unexpected)
    with pytest.raises(ValueError, match="请求字段"):
        asyncio.run(adapter.query(config(), request_body() | extra))


@pytest.mark.parametrize("status", ["refused", "timeout", "unavailable", "budget", "interrupted"])
def test_original_failure_status_and_cause_are_preserved(monkeypatch, status):
    payload = response() | {"status": status, "cause": "upstream-specific-cause",
                            "answer": "", "citations": []}
    mock_client(monkeypatch, lambda req: httpx.Response(200, json=payload))
    record = asyncio.run(adapter.query(config(), request_body()))
    assert record["response"] == payload


@pytest.mark.parametrize("field", ["cause", "retries", "trace", "search", "generation", "model"])
def test_missing_runtime_contract_fields_are_not_silently_accepted(monkeypatch, field):
    payload = copy.deepcopy(response())
    del payload[field]
    mock_client(monkeypatch, lambda req: httpx.Response(200, json=payload))
    with pytest.raises(ValueError, match="响应字段"):
        asyncio.run(adapter.query(config(), request_body()))
