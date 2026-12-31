import pytest
import io
from docx import Document

from app import runner
from app.db import Evaluation, Session
from test_release1 import add_case, ds, task_body, wait_task


def completed_baseline(client, admin, monkeypatch):
    monkeypatch.setattr(runner, "schedule", runner.run)
    dataset = ds(client, admin, "实验数据集")
    add_case(client, admin, dataset["id"])
    version = client.post(f"/api/datasets/{dataset['id']}/versions", headers=admin,
                          json={"label": "实验冻结版"}).json()
    response = client.post("/api/evaluations", headers=admin,
                           json={**task_body(dataset["id"]), "version_id": version["id"]})
    assert response.status_code == 202, response.text
    task = wait_task(client, admin, response.json()["task_id"])
    assert task["status"] == "completed"
    return task


def mock_variant_query(monkeypatch, references):
    references = [{"doc_id": r["doc_id"], "chunk_id": r["chunk_id"]} for r in references]
    async def query(config, body):
        retrieved = [{**r, "rank": i + 1} for i, r in enumerate(references)]
        contexts = [{**r, "text": "测试依据"} for r in references]
        return {"request": body, "source": "protocol-test-mock", "cited_chunk_ids": [r["chunk_id"] for r in references],
                "response": {"request_id": "experiment-mock", "question": body["question"],
                             "kb_id": body["kb_id"], "top_k": body["top_k"],
                             "rerank_enabled": body["rerank_enabled"], "status": "answered",
                             "answer": "测试回答", "attempts": [{"query": body["question"],
                                 "retrieved": retrieved, "contexts": contexts}],
                             "citations": contexts}}
    monkeypatch.setattr(runner, "query", query)


def test_experiment_word_report_contains_saved_conclusion_and_no_secret(client, admin, monkeypatch):
    baseline = completed_baseline(client, admin, monkeypatch)
    mock_variant_query(monkeypatch, baseline['snapshot']['cases'][0]['references'])
    created = client.post('/api/experiments', headers=admin, json={
        'name': '报告验收', 'baseline_task_id': baseline['id'], 'variable': 'top_k',
        'variants': [{'label': 'K=3', 'value': 3}]}).json()
    experiment_id = created['experiment_id']
    saved = client.put(f'/api/experiments/{experiment_id}/conclusion', headers=admin,
                      json={'recommendation': '暂不推荐', 'conclusion': '仅协议测试，尚无真实调优结论。',
                            'limitations': '需真实模型验收。'})
    assert saved.status_code == 200
    exported = client.get(f'/api/experiments/{experiment_id}/report', headers=admin)
    assert exported.status_code == 200
    document = Document(io.BytesIO(exported.content))
    text = '\n'.join(p.text for p in document.paragraphs)
    assert '暂不推荐' in text and '仅协议测试' in text and '冻结版本摘要' in text
    assert 'api_key_encrypted' not in text
    assert client.get(f'/api/experiments/{experiment_id}/report').status_code == 401


def test_top_k_experiment_runs_same_frozen_cases_and_saves_conclusion(client, admin, monkeypatch):
    baseline = completed_baseline(client, admin, monkeypatch)
    mock_variant_query(monkeypatch, baseline["snapshot"]["cases"][0]["references"])
    response = client.post("/api/experiments", headers=admin, json={
        "name": "K 对照", "baseline_task_id": baseline["id"], "variable": "top_k",
        "variants": [{"label": "K=3", "value": 3}, {"label": "K=8", "value": 8}],
        "rationale": "保持其余配置相同，只比较 K。",
    })
    assert response.status_code == 202, response.text
    created = response.json()
    assert len(created["task_ids"]) == 2
    detail = client.get(f"/api/experiments/{created['experiment_id']}", headers=admin).json()
    assert detail["status"] == "completed"
    assert detail["fairness"]["dataset_version"] == baseline["snapshot"]["dataset_version"]
    assert [x["metrics"]["recall"] for x in detail["variants"]] == [1, 1]
    assert all(x["task_id"] in created["task_ids"] for x in detail["variants"])
    saved = client.put(f"/api/experiments/{created['experiment_id']}/conclusion", headers=admin,
                       json={"recommendation": "K=3", "conclusion": "本 fixture 只验证流程。",
                             "limitations": "不是线上质量结论。"})
    assert saved.status_code == 200
    assert saved.json()["conclusion"]["recommendation"] == "K=3"


def test_experiment_rejects_same_value_and_retry_subset(client, admin, monkeypatch):
    baseline = completed_baseline(client, admin, monkeypatch)
    mock_variant_query(monkeypatch, baseline["snapshot"]["cases"][0]["references"])
    same = client.post("/api/experiments", headers=admin, json={
        "name": "重复基线", "baseline_task_id": baseline["id"], "variable": "top_k",
        "variants": [{"label": "same", "value": baseline["snapshot"]["parameters"]["top_k"]}],
    })
    assert same.status_code == 422
    with Session.begin() as db:
        task = db.get(Evaluation, baseline["id"])
        task.snapshot = {**task.snapshot, "retry": {"scope": "failed_subset_only"}}
    rejected = client.post("/api/experiments", headers=admin, json={
        "name": "子集不能做基线", "baseline_task_id": baseline["id"], "variable": "top_k",
        "variants": [{"label": "K=7", "value": 7}],
    })
    assert rejected.status_code == 422
    assert "重试子集" in rejected.json()["detail"]


def test_rerank_boolean_is_strict_and_chunk_size_requires_real_mapping(client, admin, monkeypatch):
    baseline = completed_baseline(client, admin, monkeypatch)
    mock_variant_query(monkeypatch, baseline["snapshot"]["cases"][0]["references"])
    bad_boolean = client.post("/api/experiments", headers=admin, json={
        "name": "错误开关", "baseline_task_id": baseline["id"], "variable": "rerank_enabled",
        "variants": [{"label": "关闭", "value": 0}],
    })
    assert bad_boolean.status_code == 422
    chunk = client.post("/api/experiments", headers=admin, json={
        "name": "分块待联调", "baseline_task_id": baseline["id"], "variable": "chunk_size",
        "variants": [{"label": "新索引", "value": 600, "index_revision": "index-v2",
                      "kb_id": baseline["snapshot"]["dataset"]["kb_id"], "reference_mapping": {}}],
    })
    assert chunk.status_code == 422
    assert "映射" in chunk.json()["detail"]


def test_business_user_can_read_but_not_create_experiment(client, admin, monkeypatch):
    baseline = completed_baseline(client, admin, monkeypatch)
    mock_variant_query(monkeypatch, baseline["snapshot"]["cases"][0]["references"])
    user = client.post("/api/users", headers=admin,
                       json={"username": "viewer", "password": "viewer-password-1", "role": "business"})
    assert user.status_code == 201
    login = client.post("/api/auth/login", json={"username": "viewer", "password": "viewer-password-1"}).json()
    headers = {"Authorization": "Bearer " + login["access_token"]}
    create = client.post("/api/experiments", headers=headers, json={
        "name": "越权", "baseline_task_id": baseline["id"], "variable": "top_k",
        "variants": [{"label": "K=8", "value": 8}],
    })
    assert create.status_code == 403
    assert client.get("/api/experiments", headers=headers).status_code == 200
