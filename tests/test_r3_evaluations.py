import copy
import secrets
from uuid import uuid4

import pytest

from app import runner
from app.db import Dataset, Session
from test_release1 import ds, add_case, task_body


def frozen(client, admin):
    dataset = ds(client, admin)
    case = add_case(client, admin, dataset["id"])
    version = client.post(f"/api/datasets/{dataset['id']}/versions", headers=admin, json={}).json()
    return dataset, case, version, {**task_body(dataset["id"]), "version_id": version["id"]}


def configure(client, admin, **extra):
    body = {"mode": "http", "base_url": "http://contract.invalid",
            "api_key": secrets.token_urlsafe(24), **extra}
    response = client.put("/api/config", headers=admin, json=body)
    assert response.status_code == 200
    return body


def test_required_version_and_ownership(client, admin):
    a, c, v, body = frozen(client, admin)
    assert client.post("/api/r3/evaluations", headers=admin, json=task_body(a["id"])).status_code == 422
    assert client.post("/api/r3/evaluations", headers=admin, json={**body, "version_id": 99999}).status_code == 404
    other = ds(client, admin, "other")
    assert client.post("/api/r3/evaluations", headers=admin, json={**body, "dataset_id": other["id"]}).status_code == 422


@pytest.mark.parametrize("scope,status", [([], 422), (["different-alias"], 409)])
def test_http_scope_blocks_creation(client, admin, scope, status):
    _, _, _, body = frozen(client, admin)
    configure(client, admin, authorized_kb_ids=scope)
    assert client.post("/api/evaluations", headers=admin, json=body).status_code == status
    assert client.get("/api/evaluations", headers=admin).json() == []


def test_snapshot_is_stable_and_archived_version_can_run(client, admin, monkeypatch):
    scheduled = []
    monkeypatch.setattr(runner, "schedule", scheduled.append)
    a, c, v, body = frozen(client, admin)
    response = client.post("/api/r3/evaluations", headers=admin, json=body)
    assert response.status_code == 202
    task_id = response.json()["task_id"]
    assert scheduled == [task_id]
    before = client.get(f"/api/evaluations/{task_id}", headers=admin).json()["snapshot"]
    assert before["dataset_version"] == v["digest"]
    assert before["cases"][0]["question"] == c["question"]
    assert before["parameters"]["top_k"] == 5
    assert before["judge"]["enabled"] is False
    assert before["connection"]["mode"] == "fixture"
    configure(client, admin)
    assert client.get(f"/api/evaluations/{task_id}", headers=admin).json()["snapshot"] == before
    with Session.begin() as db:
        db.delete(db.get(Dataset, a["id"]))
    client.put("/api/config", headers=admin, json={"mode": "fixture"})
    assert client.post("/api/r3/evaluations", headers=admin, json=body).status_code == 202


def chunk_setup(client, admin):
    a, c, v, body = frozen(client, admin)
    refusal = add_case(client, admin, a["id"], {"question": "拒答测试", "ground_truth": "无依据",
                       "scenario": "refusal", "expected_refusal": True})
    v = client.post(f"/api/datasets/{a['id']}/versions", headers=admin, json={}).json()
    binding = {"kb_id": a["kb_id"], "index_revision": "mock-index-v2", "chunk_size": 300,
               "chunk_size_unit": "characters", "confirmation": "mock-only-contract-test"}
    configure(client, admin, authorized_kb_ids=[a["kb_id"]], index_bindings=[binding])
    body.update(version_id=v["id"], chunk_size=300, chunk_size_unit="characters", index_revision="mock-index-v2",
                index_mapping={"kb_id": a["kb_id"], "index_revision": "mock-index-v2", "references_by_case": {
                    str(c["id"]): [{"doc_id": str(uuid4()), "chunk_id": str(uuid4())}], str(refusal["id"]): []}})
    return c, refusal, v, body


@pytest.mark.parametrize("fault,status", [("missing",422),("revision",409),("alias",409),("coverage",422),
                                         ("uuid",422),("refusal",422),("binding",409)])
def test_chunk_constraints(client, admin, fault, status):
    c, refusal, v, body = chunk_setup(client, admin)
    mapping = body["index_mapping"]
    if fault == "missing": body.pop("index_mapping")
    if fault == "revision": mapping["index_revision"] = "unknown"
    if fault == "alias": mapping["kb_id"] = "another-kb"
    if fault == "coverage": mapping["references_by_case"].pop(str(c["id"]))
    if fault == "uuid": mapping["references_by_case"][str(c["id"])][0]["chunk_id"] = "17"
    if fault == "refusal": mapping["references_by_case"][str(refusal["id"])] = mapping["references_by_case"][str(c["id"])]
    if fault == "binding": configure(client, admin, authorized_kb_ids=["hr"])
    response = client.post("/api/r3/evaluations", headers=admin, json=body)
    assert response.status_code == status, response.text
    assert client.get("/api/evaluations", headers=admin).json() == []


def test_valid_mapping_freezes_effective_references(client, admin, monkeypatch):
    monkeypatch.setattr(runner, "schedule", lambda _: None)
    c, refusal, v, body = chunk_setup(client, admin)
    original = client.get(f"/api/versions/{v['id']}", headers=admin).json()
    response = client.post("/api/r3/evaluations", headers=admin, json=body)
    assert response.status_code == 202, response.text
    task = client.get(f"/api/evaluations/{response.json()['task_id']}", headers=admin).json()
    assert task["snapshot"]["cases"][0]["references"] == body["index_mapping"]["references_by_case"][str(c["id"])]
    assert task["snapshot"]["dataset_version"] == v["digest"]
    assert client.get(f"/api/versions/{v['id']}", headers=admin).json() == original


def test_executor_failure_not_success(client, admin, monkeypatch):
    _, _, _, body = frozen(client, admin)
    def fail(_):
        raise RuntimeError("executor unavailable")
    monkeypatch.setattr(runner, "schedule", fail)
    assert client.post("/api/r3/evaluations", headers=admin, json=body).status_code == 502
    assert client.get("/api/evaluations", headers=admin).json()[0]["status"] == "failed"


def test_missing_credential_and_pending_evidence(client, admin):
    from app.db import DatasetVersion
    _, _, v, body = frozen(client, admin)
    configure(client, admin, api_key="", authorized_kb_ids=["hr"])
    assert client.post("/api/r3/evaluations", headers=admin, json=body).status_code == 422
    configure(client, admin, authorized_kb_ids=["hr"])
    with Session.begin() as db:
        version = db.get(DatasetVersion, v["id"])
        payload = copy.deepcopy(version.payload)
        payload["cases"][0]["reference_status"] = "source_only"
        version.payload = payload
    response = client.post("/api/r3/evaluations", headers=admin, json=body)
    assert response.status_code == 422 and "待对齐" in response.text


def test_connection_failure_returns_502(client, admin, monkeypatch):
    from app import adapter
    configure(client, admin)
    async def fail(*_):
        raise TimeoutError()
    monkeypatch.setattr(adapter, "query", fail)
    response = client.post("/api/config/test", headers=admin, json={"kb_id": "mock", "question": "q"})
    assert response.status_code == 502 and response.json()["ok"] is False


def test_valid_chunk_run_sends_only_upstream_fields(client, admin, monkeypatch):
    import json
    import httpx
    from app import adapter
    monkeypatch.setattr(runner, "schedule", runner.run)
    c, refusal, v, body = chunk_setup(client, admin)
    original_client = httpx.AsyncClient
    requests = []
    def respond(request):
        sent = json.loads(request.content)
        requests.append(sent)
        answer = adapter.fixture({"kb_id": "hr", "question": c["question"]})
        answer.update(sent)
        return httpx.Response(200, json=answer)
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: original_client(transport=httpx.MockTransport(respond), **kw))
    response = client.post("/api/r3/evaluations", headers=admin, json=body)
    assert response.status_code == 202
    assert len(requests) == 2
    assert all(set(r) == {"question", "kb_id", "top_k", "rerank_enabled", "previous_question"} for r in requests)
    task_id = response.json()["task_id"]
    assert client.get(f"/api/evaluations/{task_id}", headers=admin).json()["status"] == "completed"
