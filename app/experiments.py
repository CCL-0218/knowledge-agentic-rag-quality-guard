"""Controlled parameter experiments built on immutable R2 evaluation snapshots."""
import copy
import hashlib
import json
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import select

from . import runner
from .db import Evaluation, Experiment, Session, now
from .schemas import ExperimentConclusionIn, ExperimentIn, IndexMapping, TaskIn
from .security import audit, roles

router = APIRouter(prefix="/api/experiments", tags=["控制变量实验"])
ADMIN = roles("admin")
EXECUTE = roles("admin", "engineer")
READ = roles("admin", "engineer", "business")
TERMINAL = {"completed", "completed_with_errors", "failed", "interrupted"}
METRICS = ("recall", "precision", "faithfulness", "relevancy")


def require(db, model, ident):
    obj = db.get(model, ident)
    if obj is None:
        raise HTTPException(404, "记录不存在")
    return obj


def validate_baseline(task):
    if task.status not in TERMINAL:
        raise HTTPException(409, "基线任务尚未结束")
    if task.status not in ("completed", "completed_with_errors"):
        raise HTTPException(409, "基线任务执行失败或中断，不能创建对照实验")
    snap = task.snapshot
    if snap.get("retry"):
        raise HTTPException(422, "失败重试子集不能作为全量实验基线")
    if not snap.get("frozen_version") or not snap.get("dataset_version"):
        raise HTTPException(422, "基线任务没有可追溯的冻结数据版本")
    cases = snap.get("cases") or []
    if not cases:
        raise HTTPException(422, "基线任务没有完整题集")
    if any(c.get("reference_status") == "source_only" for c in cases):
        raise HTTPException(422, "基线仍有未对齐金标，不能参加公平比较")


def validate_chunk_variant(variant, baseline, cases):
    if not variant.index_revision.strip() or not variant.kb_id.strip():
        raise HTTPException(422, "chunk_size 实验需要填写已构建的索引版本和问答大脑 KB alias")
    if variant.index_revision == baseline["parameters"].get("index_revision"):
        raise HTTPException(422, "chunk_size 变体必须绑定独立的已构建索引版本")
    if variant.kb_id != baseline["dataset"].get("kb_id"):
        raise HTTPException(409, "当前共享创建契约要求索引映射 KB alias 与冻结题集一致；跨 alias 对照待上下游确认")
    case_ids = {str(c["id"]) for c in cases}
    if set(variant.reference_mapping) != case_ids:
        missing = sorted(case_ids - set(variant.reference_mapping))
        extra = sorted(set(variant.reference_mapping) - case_ids)
        raise HTTPException(422, f"chunk UUID 金标映射必须恰好覆盖冻结题集；缺少 {len(missing)} 题，多出 {len(extra)} 题")
    for case in cases:
        mapped = variant.reference_mapping[str(case["id"])]
        if case.get("expected_refusal") and mapped:
            raise HTTPException(422, f"拒答题 {case['id']} 的 chunk 映射必须为空列表")
        if not case.get("expected_refusal") and not mapped:
            raise HTTPException(422, f"可回答题 {case['id']} 缺少真实 chunk UUID 金标")
        for ref in mapped:
            try:
                UUID(ref.doc_id)
                UUID(ref.chunk_id)
            except (ValueError, AttributeError):
                raise HTTPException(422, f"题目 {case['id']} 的金标必须是第一组真实文档/子块 UUID")


def summary_point(label, value, task):
    summary = task.summary or {}
    mapping = task.snapshot.get("index_mapping")
    mapping_digest = hashlib.sha256(json.dumps(mapping, sort_keys=True, separators=(",", ":")).encode()).hexdigest() if mapping else None
    return {
        "label": label,
        "value": value,
        "task_id": task.id,
        "status": task.status,
        "progress": task.progress,
        "total": len(task.snapshot.get("cases", [])),
        "source": task.snapshot.get("connection", {}).get("mode"),
        "dataset_version": task.snapshot.get("dataset_version"),
        "index_revision": (mapping or {}).get("index_revision") or task.snapshot.get("parameters", {}).get("index_revision"),
        "index_mapping_digest": mapping_digest,
        "metrics": {key: summary.get(key) for key in METRICS},
        "scored_count": summary.get("scored_count", 0),
        "judge_scored_count": summary.get("judge_scored_count", 0),
        "judge_unknown_count": summary.get("judge_unknown_count", 0),
        "fault_count": summary.get("fault_count", 0),
    }


def experiment_dict(db, experiment):
    snap = experiment.snapshot
    baseline = db.get(Evaluation, experiment.baseline_task_id)
    if baseline is None:
        raise HTTPException(409, "实验基线任务不存在")
    variants = []
    states = [baseline.status]
    for item in snap["variants"]:
        task = db.get(Evaluation, item["task_id"])
        if task is None:
            variants.append({"label": item["label"], "value": item["value"], "task_id": item["task_id"], "status": "missing"})
            states.append("failed")
        else:
            variants.append(summary_point(item["label"], item["value"], task))
            states.append(task.status)
    if snap.get("creation_error"):
        status = "failed"
    elif any(x in ("queued", "running") for x in states):
        status = "running"
    elif any(x not in ("completed", "completed_with_errors") for x in states):
        status = "failed"
    elif any(x == "completed_with_errors" for x in states):
        status = "completed_with_errors"
    else:
        status = "completed"
    variable = experiment.variable
    base_value = baseline.snapshot.get("parameters", {}).get(variable)
    if variable == "chunk_size":
        base_value = baseline.snapshot.get("parameters", {}).get("chunk_size")
    points = [summary_point("基线", base_value, baseline), *variants]
    deltas = []
    for point in points[1:]:
        deltas.append({
            "label": point["label"], "task_id": point["task_id"],
            "metrics": {m: (point["metrics"][m] - points[0]["metrics"][m]
                            if point["metrics"].get(m) is not None and points[0]["metrics"].get(m) is not None else None)
                        for m in METRICS},
        })
    return {
        "id": experiment.id,
        "name": experiment.name,
        "created_by": experiment.created_by,
        "created_at": experiment.created_at.isoformat(),
        "baseline_task_id": experiment.baseline_task_id,
        "variable": variable,
        "status": status,
        "rationale": snap.get("rationale", ""),
        "fairness": snap["fairness"],
        "baseline": points[0],
        "variants": variants,
        "deltas": deltas,
        "conclusion": experiment.conclusion or {},
    }


@router.post("", status_code=202)
def create_experiment(body: ExperimentIn, user=Depends(EXECUTE)):
    with Session() as db:
        baseline = require(db, Evaluation, body.baseline_task_id)
        validate_baseline(baseline)
        base = copy.deepcopy(baseline.snapshot)
    base_parameters = base["parameters"]
    cases = copy.deepcopy(base["cases"])
    if body.variable == "chunk_size":
        if any(type(v.value) is not int or v.value < 1 for v in body.variants):
            raise HTTPException(422, "chunk_size 变体值必须是正整数")
        if any(v.value == base_parameters.get("chunk_size") for v in body.variants):
            raise HTTPException(422, "实验变体值不能与基线 chunk_size 重复")
        for variant in body.variants:
            validate_chunk_variant(variant, base, cases)
    elif body.variable == "top_k":
        if any(type(v.value) is not int or not 1 <= v.value <= 20 for v in body.variants):
            raise HTTPException(422, "top_k 变体值必须为 1—20 的整数")
        if any(v.value == base_parameters.get("top_k") for v in body.variants):
            raise HTTPException(422, "实验变体值不能与基线 top_k 重复")
    else:
        if any(type(v.value) is not bool for v in body.variants):
            raise HTTPException(422, "rerank_enabled 变体值必须是 true 或 false")
        if any(v.value == base_parameters.get("rerank_enabled") for v in body.variants):
            raise HTTPException(422, "实验变体值不能与基线重排状态重复")

    experiment = Experiment(name=body.name, created_by=user.username,
                            baseline_task_id=body.baseline_task_id, variable=body.variable,
                            snapshot={"rationale": body.rationale, "variants": [], "fairness": {
                                "dataset_version": base["dataset_version"],
                                "case_ids": [c["id"] for c in cases],
                                "judge": {k: v for k, v in base.get("judge", {}).items() if k != "api_key_encrypted"},
                                "connection_mode": base.get("connection", {}).get("mode"),
                                "baseline_parameters": base_parameters,
                                "retry_subset_excluded": True,
                            }}, status="queued")
    with Session.begin() as db:
        db.add(experiment)
        db.flush()
        experiment_id = experiment.id
    task_ids, variant_records = [], []
    from .r3_experiments import create_evaluation
    from .main import connection
    for variant in body.variants:
        kwargs = {
            "dataset_id": base["frozen_version"]["dataset_id"],
            "version_id": base["frozen_version"]["id"],
            "top_k": variant.value if body.variable == "top_k" else base_parameters["top_k"],
            "rerank_enabled": variant.value if body.variable == "rerank_enabled" else base_parameters["rerank_enabled"],
            "brain_version": base_parameters.get("brain_version", "unverified"),
            "index_revision": variant.index_revision if body.variable == "chunk_size" else base_parameters.get("index_revision", "unverified"),
            "chunk_size": variant.value if body.variable == "chunk_size" else base_parameters.get("chunk_size"),
            "chunk_size_unit": variant.chunk_size_unit if body.variable == "chunk_size" else base_parameters.get("chunk_size_unit", "unknown"),
            "judge_enabled": bool(base.get("judge", {}).get("enabled")),
            "acknowledge_fixture": base.get("connection", {}).get("mode") == "fixture",
        }
        if body.variable == "chunk_size":
            kwargs["index_mapping"] = IndexMapping(kb_id=variant.kb_id, index_revision=variant.index_revision,
                                                    references_by_case={k: v for k, v in variant.reference_mapping.items()})
        task_body = TaskIn(**kwargs)
        config_snapshot = copy.deepcopy(base["connection"])
        if body.variable == "chunk_size":
            # The independently confirmed index binding is read from current admin settings;
            # create_evaluation validates it before any upstream request is scheduled.
            config_snapshot = connection()
            old_config = base.get("connection", {})
            for key in ("mode", "base_url", "api_key_encrypted", "timeout_seconds", "concurrency", "requests_per_second"):
                if config_snapshot.get(key) != old_config.get(key):
                    raise HTTPException(409, "问答服务配置与基线不同，chunk_size 实验不满足同源比较")
        try:
            created = create_evaluation(task_body, user.username, config_snapshot, base.get("judge", {"enabled": False}))
        except HTTPException as exc:
            with Session.begin() as db:
                row = db.get(Experiment, experiment_id)
                row.status = "failed"
                row.snapshot = {**row.snapshot, "creation_error": exc.detail}
            raise
        task_id = created["task_id"]
        task_ids.append(task_id)
        variant_records.append({"label": variant.label, "value": variant.value, "task_id": task_id,
                                "index_revision": variant.index_revision if body.variable == "chunk_size" else None})
        with Session.begin() as db:
            row = db.get(Experiment, experiment_id)
            row.snapshot = {**row.snapshot, "variants": copy.deepcopy(variant_records)}
            row.status = "running"
    audit(user.username, "experiment.create", f"id={experiment_id};baseline={body.baseline_task_id};variable={body.variable}")
    return {"experiment_id": experiment_id, "baseline_task_id": body.baseline_task_id,
            "task_ids": task_ids, "status": "queued"}


@router.get("")
def list_experiments(user=Depends(READ)):
    with Session() as db:
        rows = db.scalars(select(Experiment).order_by(Experiment.id.desc()).limit(200)).all()
        return [experiment_dict(db, x) for x in rows]


@router.get("/{experiment_id}")
def get_experiment(experiment_id: int, user=Depends(READ)):
    with Session() as db:
        return experiment_dict(db, require(db, Experiment, experiment_id))


@router.put("/{experiment_id}/conclusion")
def save_conclusion(experiment_id: int, body: ExperimentConclusionIn, user=Depends(EXECUTE)):
    with Session.begin() as db:
        experiment = require(db, Experiment, experiment_id)
        current = experiment_dict(db, experiment)
        if current["status"] in ("running", "queued"):
            raise HTTPException(409, "实验任务尚未全部结束，暂不能保存最终结论")
        experiment.conclusion = {**body.model_dump(), "saved_by": user.username, "saved_at": now().isoformat()}
    audit(user.username, "experiment.conclusion", str(experiment_id))
    with Session() as db:
        return experiment_dict(db, require(db, Experiment, experiment_id))


@router.get("/{experiment_id}/report")
def export_experiment(experiment_id: int, format: str = Query("docx", pattern="^(docx|json)$"), user=Depends(READ)):
    with Session() as db:
        report = experiment_dict(db, require(db, Experiment, experiment_id))
        if report["status"] in {"queued", "running"}:
            raise HTTPException(409, "实验尚未结束，请完成后导出对比报告。")
    audit(user.username, "experiment.export", f"id={experiment_id};format={format}")
    if format == "json":
        return report
    from .report import experiment_docx
    return Response(experiment_docx(report),
                    media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    headers={"Content-Disposition": f'attachment; filename="experiment-{experiment_id}.docx"'})
