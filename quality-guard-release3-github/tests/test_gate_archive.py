"""R3 US21 / US23 acceptance: quality gate verdicts, snapshot immutability,
dashboard/report consistency, archive search & audit.

All payloads are offline teaching fixtures / synthetic summaries; no real
business source text, keys or databases are used.
"""
import json

import pytest
from docx import Document
from sqlalchemy import select
from sqlalchemy import create_engine, inspect, text

from app import gate
from app.db import Evaluation, Session, Setting, User
from test_release1 import ds, add_case, gold_case, task_body, wait_task
from test_release2 import fast, mock_judge, enable_judge


def test_legacy_database_migration_adds_nullable_gate_column():
    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE evaluations (id INTEGER PRIMARY KEY, status VARCHAR(20))"))
    gate.ensure_schema(engine)
    columns = {column["name"]: column for column in inspect(engine).get_columns("evaluations")}
    assert "gate" in columns and columns["gate"]["nullable"] is True
    engine.dispose()


# --------------------------------------------------------------------------- #
# 1. Truth table on pure verdict computation
# --------------------------------------------------------------------------- #
def snapshot(cfg=None, retry=False):
    snap = {"gate": cfg or gate.config_snapshot({
        "enabled": True,
        "thresholds": {"recall": 0.8, "precision": 0.8, "faithfulness": 0.8, "relevancy": 0.8},
        "minimum_scored_samples": 5,
        "config_version": 3,
    })}
    if retry:
        snap["retry"] = {"kind": "query", "parent_task_id": 1, "scope": "failed_subset_only"}
    return snap


def summary(**over):
    base = {
        "count": 10, "scored_count": 10, "judge_scored_count": 10,
        "recall": 0.9, "precision": 0.9, "faithfulness": 0.9, "relevancy": 0.9,
        "fault_count": 0, "judge_unknown_count": 0, "judge_status": "scored",
    }
    base.update(over)
    return base


def test_truth_table_pass_fail_disabled():
    cfg = snapshot()["gate"]
    # 全项达标 + 样本充足 = pass
    v = gate.evaluate(snapshot(), summary(), "completed")
    assert v["status"] == "pass" and v["config_version"] == 3 and v["config_source"] == "snapshot"
    assert v["evaluated_at"] and v["minimum_scored_samples"] == 5
    # 任一指标低于阈值 = fail
    for m in gate.METRICS:
        s = summary(**{m: 0.5})
        assert gate.evaluate(snapshot(), s, "completed")["status"] == "fail", m
    # 未启用 = disabled（即便各项达标）
    off = {**cfg, "enabled": False}
    v = gate.evaluate(snapshot(off), summary(), "completed")
    assert v["status"] == "disabled" and v["enabled"] is False
    # 无快照 = 旧任务 disabled，不伪造
    v = gate.evaluate({}, summary(), "completed")
    assert v["status"] == "disabled" and v["legacy"] is True


@pytest.mark.parametrize("field", ["recall", "precision", "faithfulness", "relevancy"])
def test_null_and_unknown_never_pass_and_stay_null(field):
    s = summary(**{field: None})
    v = gate.evaluate(snapshot(), s, "completed")
    assert v["status"] == "inconclusive"
    assert v["metrics"][field] is None  # 不能转成 0
    assert field in " ".join(v["reasons"])


def test_insufficient_denominators_and_faults_never_pass():
    # 分母不足
    v = gate.evaluate(snapshot(), summary(scored_count=3, judge_scored_count=10), "completed")
    assert v["status"] == "inconclusive" and "有效评分样本不足" in " ".join(v["reasons"])
    v = gate.evaluate(snapshot(), summary(scored_count=10, judge_scored_count=2), "completed")
    assert v["status"] == "inconclusive"
    # 问答故障 / 裁判 unknown / 完成带错误
    for over, st in [({"fault_count": 1}, "completed_with_errors"),
                     ({"judge_unknown_count": 1, "judge_scored_count": 9}, "completed_with_errors"),
                     ({}, "completed_with_errors"), ({}, "failed")]:
        v = gate.evaluate(snapshot(), summary(**over), st)
        assert v["status"] == "inconclusive", (over, st)
    # 重试子集不能 pass
    v = gate.evaluate(snapshot(retry=True), summary(), "completed")
    assert v["status"] == "inconclusive" and "重试子集" in " ".join(v["reasons"])
    # 仅有查询失败不能当作质量通过
    v = gate.evaluate(snapshot(), summary(scored_count=0, judge_scored_count=0,
                                          recall=None, precision=None, faithfulness=None, relevancy=None,
                                          fault_count=10), "completed_with_errors")
    assert v["status"] == "inconclusive" and all(x is None for x in v["metrics"].values())


def test_config_snapshot_isolation():
    """Post-hoc changes to global config never rewrite a task's stored verdict."""
    a = gate.config_snapshot({"enabled": True, "thresholds": {m: 0.9 for m in gate.METRICS},
                              "minimum_scored_samples": 5, "config_version": 7})
    b = gate.config_snapshot({"enabled": True, "thresholds": {m: 0.1 for m in gate.METRICS},
                              "minimum_scored_samples": 1, "config_version": 8})
    assert a != b
    v = gate.evaluate({"gate": a}, summary(recall=0.85), "completed")
    assert v["status"] == "fail" and v["config_version"] == 7


# --------------------------------------------------------------------------- #
# 2. Config API & RBAC
# --------------------------------------------------------------------------- #
def test_gate_config_default_rbac_and_validation(client, admin):
    # 默认未启用，不含示例阈值
    r = client.get("/api/gate/config", headers=admin)
    assert r.status_code == 200 and r.json()["enabled"] is False and r.json()["thresholds"] == {}

    # 创建只读业务账号，读取允许、写入拒绝
    r = client.post("/api/users", headers=admin,
                    json={"username": "biz_reader", "password": "Reader-pass-1234", "role": "business"})
    assert r.status_code == 201
    r = client.post("/api/auth/login", json={"username": "biz_reader", "password": "Reader-pass-1234"})
    biz = {"Authorization": "Bearer " + r.json()["access_token"]}
    assert client.get("/api/gate/config", headers=biz).status_code == 200
    cfg = {"enabled": True, "thresholds": {m: 0.7 for m in gate.METRICS}, "minimum_scored_samples": 2}
    assert client.put("/api/gate/config", headers=biz, json=cfg).status_code == 403

    # 阈值范围与四项完备性校验
    assert client.put("/api/gate/config", headers=admin, json={**cfg, "thresholds": {"recall": 1.5}}).status_code == 422
    assert client.put("/api/gate/config", headers=admin, json={**cfg, "thresholds": {"recall": 0.7}}).status_code == 422
    assert client.put("/api/gate/config", headers=admin, json={**cfg, "minimum_scored_samples": 0}).status_code == 422
    r = client.put("/api/gate/config", headers=admin, json=cfg)
    assert r.status_code == 200 and r.json()["config_version"] == 1 and r.json()["enabled"] is True


# --------------------------------------------------------------------------- #
# 3. End-to-end: snapshot at creation, runner hook, report/dashboard consistency
# --------------------------------------------------------------------------- #
def _run_teaching_task(client, admin, monkeypatch):
    fast(client, admin)
    mock_judge(monkeypatch)
    enable_judge(client, admin)
    data = ds(client, admin, "门禁验收集", "hr")
    add_case(client, admin, data["id"])
    body = task_body(data["id"])
    body["judge_enabled"] = True
    r = client.post("/api/evaluations", headers=admin, json=body)
    assert r.status_code == 202, r.text
    task = wait_task(client, admin, r.json()["task_id"])
    assert task["status"] == "completed", task
    return task


def test_end_to_end_gate_snapshot_and_consistency(client, admin, monkeypatch):
    # 启用门禁：四项阈值 0.5，最低样本 1
    cfg = {"enabled": True, "thresholds": {m: 0.15 for m in gate.METRICS}, "minimum_scored_samples": 1}
    assert client.put("/api/gate/config", headers=admin, json=cfg).status_code == 200

    task = _run_teaching_task(client, admin, monkeypatch)
    tid = task["id"]
    # 任务创建时复制的配置快照
    snap = task["snapshot"]["gate"]
    assert snap["enabled"] is True and snap["thresholds"] == cfg["thresholds"] and snap["config_version"] == 1
    # runner 完成钩子已持久化门禁结论
    assert task["gate"]["status"] == "pass" and task["gate"]["evaluated_at"]
    assert task["gate"]["config_version"] == 1

    # 事后修改全局配置不改变历史结果
    changed = {"enabled": True, "thresholds": {m: 0.99 for m in gate.METRICS}, "minimum_scored_samples": 99}
    assert client.put("/api/gate/config", headers=admin, json=changed).status_code == 200
    after = client.get(f"/api/evaluations/{tid}", headers=admin).json()
    assert after["gate"] == task["gate"]

    # 看板 / JSON 报告 / DOCX 报告同一门禁结论
    dash = client.get("/api/dashboard", headers=admin).json()
    point = next(p for p in dash["points"] if p["task_id"] == tid)
    assert point["gate_status"] == "pass" and point["gate"]["status"] == "pass"

    jrep = client.get(f"/api/evaluations/{tid}/report?format=json", headers=admin).json()
    assert jrep["gate"]["status"] == "pass"
    drep = client.get(f"/api/evaluations/{tid}/report?format=docx", headers=admin)
    assert drep.status_code == 200
    doc = Document(__import__("io").BytesIO(drep.content))
    text = "\n".join(p.text for p in doc.paragraphs)
    assert "通过（pass）" in text and "质量门禁结论" in text


def test_legacy_task_without_gate_snapshot_is_disabled(client, admin):
    """Old R2 tasks have no gate config snapshot; never fabricate a verdict."""
    data = ds(client, admin, "旧版任务集", "hr")
    add_case(client, admin, data["id"])
    with Session.begin() as db:
        snap = {"release": 2, "dataset": {"name": "旧版任务集", "kb_id": "hr", "corpus_revision": "test-v1"},
                "dataset_version": "legacy-digest", "cases": [], "parameters": {"top_k": 5, "rerank_enabled": True},
                "connection": {"mode": "fixture"}, "frozen_version": {"id": None}}
        old = Evaluation(dataset_id=data["id"], created_by="admin", snapshot=snap,
                         summary=summary(), status="completed", gate=None)
        db.add(old)
        db.flush()
        oid = old.id
    task = client.get(f"/api/evaluations/{oid}", headers=admin).json()
    assert task["gate"]["status"] == "disabled" and task["gate"]["legacy"] is True
    rep = client.get(f"/api/evaluations/{oid}/report?format=json", headers=admin).json()
    assert rep["gate"]["status"] == "disabled"
    drep = client.get(f"/api/evaluations/{oid}/report?format=docx", headers=admin)
    doc = Document(__import__("io").BytesIO(drep.content))
    assert "旧版未评估" in "\n".join(p.text for p in doc.paragraphs)


# --------------------------------------------------------------------------- #
# 4. Archive search, bounded pagination, audit & no source-text leakage
# --------------------------------------------------------------------------- #
def test_archive_filters_pagination_and_audit(client, admin, monkeypatch):
    cfg = {"enabled": True, "thresholds": {m: 0.15 for m in gate.METRICS}, "minimum_scored_samples": 1}
    client.put("/api/gate/config", headers=admin, json=cfg)
    task = _run_teaching_task(client, admin, monkeypatch)
    tid = task["id"]
    dataset_id = task["dataset_id"]

    # 基本检索 + 摘要字段白名单
    r = client.get("/api/archive", headers=admin)
    assert r.status_code == 200
    body = r.json()
    assert body["total"] >= 1 and body["limit"] == 20 and body["offset"] == 0
    row = next(x for x in body["items"] if x["task_id"] == tid)
    assert row["gate_status"] == "pass" and row["dataset_id"] == dataset_id
    assert "created_at" in row and "task_id" in row
    # 不返回逐题问答 / 原文 / 密钥
    dumped = json.dumps(body, ensure_ascii=False)
    assert gold_case()["question"] not in dumped
    assert gold_case()["ground_truth"] not in dumped
    assert "test-only-secret-token" not in dumped

    # 过滤：数据集、门禁状态、任务状态、版本
    assert any(x["task_id"] == tid for x in client.get(f"/api/archive?dataset_id={dataset_id}&gate_status=pass", headers=admin).json()["items"])
    assert client.get("/api/archive?gate_status=fail", headers=admin).json()["total"] == 0
    assert any(x["task_id"] == tid for x in client.get("/api/archive?task_status=completed", headers=admin).json()["items"])
    ver_id = task["snapshot"]["frozen_version"]["id"]
    assert any(x["task_id"] == tid for x in client.get(f"/api/archive?version_id={ver_id}", headers=admin).json()["items"])
    # 边界日期：创建当天命中；过去区间无结果
    day = task["created_at"][:10]
    assert any(x["task_id"] == tid for x in client.get(f"/api/archive?start={day}&end={day}", headers=admin).json()["items"])
    assert client.get("/api/archive?start=2000-01-01&end=2000-01-02", headers=admin).json()["total"] == 0

    # 错误状态值 / 非法日期 / 分页边界
    assert client.get("/api/archive?gate_status=bogus", headers=admin).status_code == 422
    assert client.get("/api/archive?task_status=bogus", headers=admin).status_code == 422
    assert client.get("/api/archive?start=bad-date", headers=admin).status_code == 422
    assert client.get("/api/archive?start=2026-05-02&end=2026-05-01", headers=admin).status_code == 422
    assert client.get("/api/archive?limit=101", headers=admin).status_code == 422
    assert client.get("/api/archive?limit=0", headers=admin).status_code == 422
    p1 = client.get("/api/archive?limit=1&offset=0", headers=admin).json()
    assert len(p1["items"]) == 1 and p1["total"] >= 1
    p2 = client.get("/api/archive?limit=1&offset=1", headers=admin).json()
    assert len(p2["items"]) <= 1
    assert client.get("/api/archive?offset=99999", headers=admin).json()["items"] == []

    # 归档查看 / 导出写审计，且不含密钥或完整原文
    detail = client.get(f"/api/archive/{tid}", headers=admin)
    assert detail.status_code == 200 and detail.json()["gate"]["status"] == "pass"
    assert gold_case()["question"] not in json.dumps(detail.json(), ensure_ascii=False)
    assert client.get(f"/api/evaluations/{tid}/report?format=docx", headers=admin).status_code == 200
    logs = client.get("/api/audit", headers=admin).json()
    actions = {x["action"] for x in logs}
    assert {"archive.search", "archive.view", "archive.export"} <= actions
    for entry in logs:
        assert "test-only-secret-token" not in entry["detail"]
        assert gold_case()["ground_truth"] not in entry["detail"]


def test_gate_failed_when_threshold_high(client, admin, monkeypatch):
    """End-to-end fail: threshold above achieved scores."""
    cfg = {"enabled": True, "thresholds": {m: 0.999 for m in gate.METRICS}, "minimum_scored_samples": 1}
    client.put("/api/gate/config", headers=admin, json=cfg)
    task = _run_teaching_task(client, admin, monkeypatch)
    assert task["gate"]["status"] == "fail"
    assert client.get("/api/archive?gate_status=fail", headers=admin).json()["total"] >= 1
