import copy
import json
from pathlib import Path
from time import perf_counter

import httpx
from pydantic import BaseModel, Field, ValidationError

from .security import CIPHER
from .schemas import QueryIn

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


class Candidate(BaseModel):
    doc_id: str
    chunk_id: str
    rank: int = Field(ge=1)


class Context(BaseModel):
    doc_id: str
    chunk_id: str
    text: str


class Attempt(BaseModel):
    query: str
    retrieved: list[Candidate] = Field(default_factory=list)
    contexts: list[Context] = Field(default_factory=list)


class BrainResponse(BaseModel):
    request_id: str
    question: str
    kb_id: str
    top_k: int
    rerank_enabled: bool = True
    previous_question: str = ""
    status: str
    answer: str
    attempts: list[Attempt]
    citations: list[Context]
    latency_ms: int | None = Field(default=None, ge=0)
    cause: str
    retries: int = Field(ge=0)
    trace: list[str]
    search: str | None
    generation: str | None
    model: str | None
    token_usage: int | None = Field(ge=0)
    extract_chars: int | None = Field(ge=0)


def key(body):
    return (body["kb_id"], body["question"], body.get("top_k", 5), body.get("rerank_enabled", True), body.get("previous_question", ""))


def fixture(body):
    lines = (FIXTURES / "runs.jsonl").read_text(encoding="utf8").splitlines()
    r2 = FIXTURES / "release2-runs.jsonl"
    if r2.exists():
        lines += r2.read_text(encoding="utf8").splitlines()
    for line in lines:
        row = json.loads(line)
        if key(row["request"]) == key(body):
            return copy.deepcopy(row["response"])
    raise ValueError("fixture_not_recorded：离线包仅支持已录制的题目与参数")


async def query(config, body):
    try:
        body = QueryIn.model_validate(body).model_dump()
    except ValidationError:
        raise ValueError("问答请求字段不符合 v0.3 契约") from None
    started = perf_counter()
    if config["mode"] == "fixture":
        response = fixture(body)
        source = response.get("data_source", "fixture/local/extract；仅开发验证")
    else:
        secret = config.get("api_key_encrypted", "")
        headers = {"Authorization": "Bearer " + CIPHER.decrypt(secret.encode()).decode()} if secret else {}
        try:
            async with httpx.AsyncClient(timeout=config["timeout_seconds"], follow_redirects=False, trust_env=False) as client:
                r = await client.post(config["base_url"].rstrip("/") + "/api/evaluation/query", json=body, headers=headers)
                r.raise_for_status()
                response = r.json()
        except httpx.TimeoutException:
            raise TimeoutError("问答大脑请求超时") from None
        except httpx.HTTPStatusError as exc:
            raise ValueError(f"问答大脑 HTTP {exc.response.status_code}，请检查接口启用状态、令牌和授权库") from None
        except (httpx.HTTPError, json.JSONDecodeError):
            raise ValueError("问答大脑连接失败或响应不是 JSON") from None
        source = "http；以返回的 search/generation/model 为准"
    try:
        parsed = BrainResponse.model_validate(response)
    except ValidationError:
        raise ValueError("问答大脑响应字段不符合 v0.3 契约") from None
    if parsed.status not in {"answered", "refused", "timeout", "unavailable", "budget", "interrupted"}:
        raise ValueError("问答大脑返回未知状态")
    if (parsed.kb_id, parsed.question, parsed.top_k, parsed.rerank_enabled, parsed.previous_question) != key(body):
        # key order is kb, question, k, rerank, previous_question.
        raise ValueError("响应的问题、知识库或参数与请求不一致")
    if parsed.status == "answered" and (not parsed.attempts or not parsed.answer.strip()):
        raise ValueError("已回答结果缺少回答或检索轨迹")
    # Keep the original response, including trace and stage ranks.
    return {"request": body, "response": response, "cited_chunk_ids": [c.chunk_id for c in parsed.citations],
            "first_retrieved": copy.deepcopy(response["attempts"][0].get("retrieved", [])) if parsed.attempts else [],
            "final_contexts": copy.deepcopy(response["attempts"][-1].get("contexts", [])) if parsed.attempts else [],
            "source": source, "client_elapsed_ms": round((perf_counter() - started) * 1000)}
