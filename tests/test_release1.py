import asyncio
import io
import json
import time
import zipfile
from pathlib import Path

import httpx
import jwt
import pytest
from docx import Document
from sqlalchemy import select

from app import adapter, runner
from app.db import Session, Setting, User
from app.metrics import aggregate, retrieval_metrics
from app.schemas import CaseIn


def ds(client, admin, name="测试集", kb="hr"):
    r = client.post("/api/datasets", headers=admin, json={"name": name, "kb_id": kb, "description": "验收", "corpus_revision": "test-v1"})
    assert r.status_code == 201, r.text
    return r.json()


def gold_case():
    g = json.loads((adapter.FIXTURES / "gold.jsonl").read_text(encoding="utf8").splitlines()[0])
    return {"external_id": g["id"], "question": g["question"], "ground_truth": g["ground_truth"], "references": g["references"], "reference_chunk_ids": g["reference_chunk_ids"]}


def add_case(client, admin, id, payload=None):
    r = client.post(f"/api/datasets/{id}/cases", headers=admin, json=payload or gold_case())
    assert r.status_code == 201, r.text
    return r.json()


def task_body(dataset_id):
    return {"dataset_id": dataset_id, "brain_version": "group2-v0.3", "index_revision": "teaching-v1", "acknowledge_fixture": True}


def wait_task(client, headers, id, limit=15):
    end = time.monotonic() + limit
    while time.monotonic() < end:
        r = client.get(f"/api/evaluations/{id}", headers=headers)
        assert r.status_code == 200
        if r.json()["status"] not in ("queued", "running"):
            return r.json()
        time.sleep(.04)
    raise AssertionError("task did not finish")


def test_password_jwt_rbac_and_audit(client, admin):
    assert client.get("/api/datasets").status_code == 401
    assert client.get("/api/datasets", headers={"Authorization": "Bearer invalid"}).status_code == 401
    assert client.post("/api/auth/login", json={"username": "admin", "password": "wrong"}).status_code == 401
    for role in ("engineer", "business"):
        assert client.post("/api/users", headers=admin, json={"username": role, "password": "Valid-pass-123", "role": role}).status_code == 201
        login = client.post("/api/auth/login", json={"username": role, "password": "Valid-pass-123"}).json()
        h = {"Authorization": "Bearer " + login["access_token"]}
        assert client.post("/api/datasets", headers=h, json={"name": "deny", "kb_id": "hr", "corpus_revision": "v1"}).status_code == 403
        assert client.get("/api/evaluations", headers=h).status_code == 200
        assert client.get("/api/config", headers=h).status_code == (200 if role == "engineer" else 403)
    with Session() as db:
        password = db.scalar(select(User).where(User.username == "engineer")).password
        assert password.startswith("pbkdf2_sha256$") and "Valid-pass-123" not in password
    logs = client.get("/api/audit", headers=admin).json()
    assert {x["action"] for x in logs} >= {"access.401", "access.403", "login.failed"}


def test_dataset_validation_edit_and_delete_confirmation(client, admin):
    a = ds(client, admin)
    assert client.post("/api/datasets", headers=admin, json={"name": a["name"], "kb_id": "hr", "corpus_revision": "v"}).status_code == 409
    assert client.post(f"/api/datasets/{a['id']}/cases", headers=admin, json={**gold_case(), "ground_truth": " "}).status_code == 422
    bad = {**gold_case(), "references": [{"doc_id": "doc", "chunk_id": "bad / id"}]}
    assert client.post(f"/api/datasets/{a['id']}/cases", headers=admin, json=bad).status_code == 422
    c = add_case(client, admin, a["id"])
    update = {k: v for k, v in c.items() if k != "id"}
    update["ground_truth"] = "已人工复核的答案"
    assert client.put(f"/api/datasets/{a['id']}/cases/{c['id']}", headers=admin, json=update).status_code == 200
    assert client.get(f"/api/datasets/{a['id']}/cases", headers=admin).json()[0]["ground_truth"] == update["ground_truth"]
    b = ds(client, admin, "另一个库")
    assert client.put(f"/api/datasets/{b['id']}/cases/{c['id']}", headers=admin, json=update).status_code == 404
    assert client.delete(f"/api/datasets/{a['id']}", headers=admin).status_code == 409
    assert client.delete(f"/api/datasets/{a['id']}?confirm=true", headers=admin).status_code == 200


def test_metrics_use_first_retrieved_not_citations_and_dedupe():
    case = {"references": [{"doc_id": "d", "chunk_id": "a"}, {"doc_id": "d", "chunk_id": "b"}]}
    response = {"status": "answered", "attempts": [{"retrieved": [
        {"doc_id": "wrong-doc", "chunk_id": "a", "rank": 2},
        {"doc_id": "d", "chunk_id": "a", "rank": 1},
        {"doc_id": "d", "chunk_id": "a", "rank": 1}]},
        {"retrieved": [{"doc_id": "d", "chunk_id": "b", "rank": 1}]}],
        "citations": [{"doc_id": "d", "chunk_id": "b"}]}
    m = retrieval_metrics(case, response, 3)
    assert m["recall"] == .5 and m["precision"] == 1/3
    assert m["misses"] == [{"doc_id": "d", "chunk_id": "b"}]
    assert retrieval_metrics({"references": []}, response, 3)["recall"] is None
    assert retrieval_metrics(case, {**response, "status": "timeout"}, 3)["recall"] is None


def test_connection_secret_masking_and_contract(client, admin):
    config = {"mode": "fixture", "api_key": "sensitive-eval-token", "requests_per_second": 20}
    r = client.put("/api/config", headers=admin, json=config)
    assert r.status_code == 200 and "sensitive" not in r.text
    with Session() as db:
        assert "sensitive-eval-token" not in json.dumps(db.get(Setting, 1).payload)
    r = client.post("/api/config/test", headers=admin, json={"kb_id": "hr", "question": gold_case()["question"]})
    assert r.json()["ok"] is True
    assert client.get("/api/config/last-test", headers=admin).json()["request"]["kb_id"] == "hr"
    assert client.post("/api/config/test", headers=admin, json={"kb_id": "hr", "question": "未录制新题"}).json()["ok"] is False
    assert client.post("/api/config/test", headers=admin, json={"kb_id": "hr", "question": "q", "chunk_size": 400}).status_code == 422


def test_end_to_end_snapshot_report_and_archival(client, admin, monkeypatch):
    monkeypatch.setattr(runner, "schedule", runner.run)
    a = ds(client, admin)
    c = add_case(client, admin, a["id"])
    r = client.post("/api/evaluations", headers=admin, json=task_body(a["id"]))
    assert r.status_code == 202, r.text
    id = r.json()["task_id"]
    task = wait_task(client, admin, id)
    assert task["status"] == "completed"
    assert task["summary"]["recall"] == 1 and task["summary"]["precision"] == .2
    assert task["summary"]["faithfulness"] is None
    original = client.get(f"/api/evaluations/{id}/report", headers=admin).content
    updated = {k:v for k,v in c.items() if k != "id"}
    updated["question"] = "后续编辑"
    client.put(f"/api/datasets/{a['id']}/cases/{c['id']}", headers=admin, json=updated)
    assert client.get(f"/api/evaluations/{id}/report", headers=admin).content == original
    path = f"/api/evaluations/{id}/report?format=docx"
    word = client.get(path, headers=admin)
    assert word.status_code == 200 and word.content == client.get(path, headers=admin).content
    doc = Document(io.BytesIO(word.content))
    assert any("离线教学" in p.text for p in doc.paragraphs)
    client.delete(f"/api/datasets/{a['id']}?confirm=true", headers=admin)
    assert client.get(f"/api/evaluations/{id}/report", headers=admin).content == original


def test_one_failure_does_not_abort_batch(client, admin, monkeypatch):
    monkeypatch.setattr(runner, "schedule", runner.run)
    a = ds(client, admin)
    add_case(client, admin, a["id"])
    add_case(client, admin, a["id"], {**gold_case(), "question": "模拟超时"})
    r = client.post("/api/evaluations", headers=admin, json=task_body(a["id"]))
    t = wait_task(client, admin, r.json()["task_id"])
    assert t["status"] == "completed_with_errors"
    assert t["summary"]["fault_count"] == 1 and t["summary"]["scored_count"] == 1
    assert t["progress"] == 2 and t["summary"]["recall"] == 1


def test_all_50_fixture_records_validate_and_score(client, admin, monkeypatch):
    monkeypatch.setattr(runner, "schedule", runner.run)
    client.put("/api/config", headers=admin, json={"mode": "fixture", "concurrency": 4, "requests_per_second": 20})
    assert client.post("/api/demo/load", headers=admin).status_code == 200
    datasets = client.get("/api/datasets", headers=admin).json()
    assert sum(x["case_count"] for x in datasets) == 50
    total = 0
    for d in datasets:
        r = client.post("/api/evaluations", headers=admin, json=task_body(d["id"]))
        assert r.status_code == 202
        t = wait_task(client, admin, r.json()["task_id"])
        assert t["status"] == "completed" and t["summary"]["fault_count"] == 0
        total += t["progress"]
    assert total == 50


def test_http_adapter_maps_timeout_and_validates_identity(monkeypatch):
    called = []
    expected = adapter.fixture({"kb_id":"hr", "question":gold_case()["question"]})
    def respond(request):
        called.append(json.loads(request.content))
        return httpx.Response(200, json=expected)
    original = httpx.AsyncClient
    monkeypatch.setattr(adapter.httpx, "AsyncClient", lambda **kwargs: original(transport=httpx.MockTransport(respond), **kwargs))
    config = {"mode": "http", "base_url": "http://brain", "timeout_seconds": 1}
    body = {"kb_id":"hr", "question":gold_case()["question"], "top_k":5,"rerank_enabled":True,"previous_question":""}
    result = asyncio.run(adapter.query(config, body))
    assert result["cited_chunk_ids"] == ["hr-19"]
    assert set(called[0]) == {"kb_id","question","top_k","rerank_enabled","previous_question"}
    expected["kb_id"] = "wrong"
    with pytest.raises(ValueError, match="不一致"):
        asyncio.run(adapter.query(config, body))


def test_task_parameter_and_refusal_validation(client, admin):
    a = ds(client, admin)
    add_case(client, admin, a["id"])
    for changes in ({"top_k":21},{"chunk_size":400},{"judge_model":"pretend-enabled"},{"acknowledge_fixture":False}):
        assert client.post("/api/evaluations", headers=admin, json={**task_body(a["id"]), **changes}).status_code == 422
    with pytest.raises(ValueError):
        CaseIn(**{**gold_case(), "scenario":"coreference"})
    refused = CaseIn(question="无依据问题", ground_truth="应拒答", scenario="refusal", expected_refusal=True)
    assert refused.references == []


def test_real_background_queue_and_completed_report(client, admin):
    a = ds(client, admin)
    add_case(client, admin, a["id"])
    r = client.post("/api/evaluations", headers=admin, json=task_body(a["id"]))
    assert r.status_code == 202
    t = wait_task(client, admin, r.json()["task_id"])
    assert t["status"] == "completed" and t["progress"] == 1


def test_knowledge_picker_proxy_protocol(client, admin, monkeypatch):
    import app.main as main
    paths = []
    async def upstream(path):
        paths.append(path)
        if path == "/knowledge/bases":
            return [{"id": "00000000-0000-4000-8000-000000000001", "name": "测试库"}]
        return [{"chunk_id": "00000000-0000-4000-8000-000000000002", "document_id": "00000000-0000-4000-8000-000000000003", "content": "人工确认的原文"}]
    monkeypatch.setattr(main, "knowledge_request", upstream)
    assert client.get("/api/knowledge/bases", headers=admin).json()[0]["name"] == "测试库"
    doc_id = "00000000-0000-4000-8000-000000000003"
    r = client.get(f"/api/knowledge/documents/{doc_id}/chunks", headers=admin)
    assert r.status_code == 200 and r.json()[0]["content"] == "人工确认的原文"
    assert paths[-1].endswith("/chunks?chunk_type=child")
    assert client.get("/api/knowledge/bases/hr/documents", headers=admin).status_code == 422


def test_http_timeout_and_error_redaction(monkeypatch):
    original = httpx.AsyncClient
    def timeout(request):
        raise httpx.ReadTimeout("provider may include a secret", request=request)
    monkeypatch.setattr(adapter.httpx, "AsyncClient", lambda **kwargs: original(transport=httpx.MockTransport(timeout), **kwargs))
    with pytest.raises(TimeoutError, match="请求超时"):
        asyncio.run(adapter.query({"mode":"http", "base_url":"http://brain", "timeout_seconds":.1}, {"kb_id":"hr","question":"q"}))
