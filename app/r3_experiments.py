"""Shared frozen-evaluation creation; no experiment comparison or scheduling policy."""
import copy
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException

from . import gate, judge, runner
from .db import Dataset, DatasetVersion, Evaluation, Session, now
from .release2 import freeze, require, version_dict, version_lock
from .schemas import TaskIn
from .security import audit, roles
from .studio import archives

router = APIRouter(prefix="/api/r3")


class FrozenTaskIn(TaskIn):
    version_id: int


def validate_mapping(body, config, dataset, cases):
    mapping = body.index_mapping
    if body.chunk_size is None:
        if mapping is not None:
            raise HTTPException(422, "索引金标映射仅用于声明 chunk_size 的独立索引")
        return
    if config["mode"] != "http":
        raise HTTPException(422, "chunk_size 需要真实独立索引，教学回放不可用于该实验")
    if mapping is None:
        raise HTTPException(422, "待联调：chunk_size 需要独立索引 revision 和覆盖全部题目的 UUID 金标映射")
    if mapping.kb_id != dataset["kb_id"] or mapping.index_revision != body.index_revision:
        raise HTTPException(409, "映射 KB alias 或索引 revision 与冻结题集/任务不一致")
    bindings = config.get("index_bindings", [])
    binding = next((b for b in bindings if b["kb_id"] == mapping.kb_id and b["index_revision"] == mapping.index_revision
                    and b["chunk_size"] == body.chunk_size and b["chunk_size_unit"] == body.chunk_size_unit
                    and b.get("confirmation", "").strip()), None)
    if binding is None:
        raise HTTPException(409, "待联调：管理员尚未登记服务方确认的 KB/独立索引 revision/分块配置")
    # The upstream API cannot choose a revision: one alias must route to one index.
    if any(b["kb_id"] == mapping.kb_id and (b["index_revision"], b["chunk_size"], b["chunk_size_unit"]) !=
           (mapping.index_revision, body.chunk_size, body.chunk_size_unit) for b in bindings):
        raise HTTPException(409, "同一 KB alias 绑定多个索引配置；上游接口不能按 revision 切换")
    if set(mapping.references_by_case) != {str(c["id"]) for c in cases}:
        raise HTTPException(422, "索引金标映射必须恰好覆盖冻结版本全部题目，不能缺项或多项")
    for case in cases:
        refs = mapping.references_by_case[str(case["id"])]
        if case["expected_refusal"]:
            if refs:
                raise HTTPException(422, "拒答题的索引映射必须为空列表")
        elif not refs:
            raise HTTPException(422, "非拒答题缺少实际索引金标")
        try:
            for ref in refs:
                UUID(ref.doc_id)
                UUID(ref.chunk_id)
        except ValueError:
            raise HTTPException(422, "真实索引金标的文档和子块 ID 必须为 UUID，不能使用教学编号")
        pairs = {(r.doc_id, r.chunk_id) for r in refs}
        if len(pairs) != len(refs):
            raise HTTPException(422, "索引映射不能包含重复证据")
        case["references"] = [r.model_dump() for r in refs]
        case["reference_chunk_ids"] = list(dict.fromkeys(r.chunk_id for r in refs))


def create_evaluation(body: TaskIn, actor: str, connection_snapshot: dict, judge_snapshot: dict):
    """Validate, persist atomically, then enqueue. Inputs are copied, never mutated."""
    config = copy.deepcopy(connection_snapshot)
    if config["mode"] == "fixture" and not body.acknowledge_fixture:
        raise HTTPException(422, "请明确确认：离线教学回放不代表线上模型质量")
    grade = judge.snapshot(copy.deepcopy(judge_snapshot)) if body.judge_enabled else {"enabled": False}
    if body.judge_enabled and not grade.get("enabled"):
        raise HTTPException(422, "请先在裁判配置中启用并保存实际模型；未配置时不会生成评分")
    if body.judge_enabled and not grade.get("api_key_encrypted"):
        raise HTTPException(422, "裁判凭证未配置，无法创建可信评测")
    with version_lock, Session.begin() as db:
        if str(body.dataset_id) in archives(db):
            raise HTTPException(409, '题集已归档；恢复后才可创建新评测，历史结果仍可查看')
        if body.version_id is not None:
            frozen = require(db, DatasetVersion, body.version_id)
            if frozen.dataset_id != body.dataset_id:
                raise HTTPException(422, "冻结版本不属于所选数据集")
        else:
            frozen = freeze(db, require(db, Dataset, body.dataset_id), actor, reuse=True)
        dataset = copy.deepcopy(frozen.payload["dataset"])
        cases = copy.deepcopy(frozen.payload["cases"])
        if not cases:
            raise HTTPException(422, "数据集没有样例")
        if any(c.get("reference_status") == "source_only" for c in cases):
            raise HTTPException(422, "此版本仍有待对齐的原文证据；请绑定实际 UUID 并冻结新版本")
        if config["mode"] == "http":
            if not config.get("api_key_encrypted"):
                raise HTTPException(422, "待联调：请先配置第二组评测凭证")
            if not config.get("authorized_kb_ids"):
                raise HTTPException(422, "待联调：请登记服务方确认的实际 KB 授权范围")
            if dataset["kb_id"] not in config["authorized_kb_ids"]:
                raise HTTPException(409, "冻结题集的 KB alias 不在已确认授权范围内")
        elif any(c.get("source_corpus_id") for c in cases):
            raise HTTPException(422, "业务资料题集不可使用教学回放冒充评测")
        validate_mapping(body, config, dataset, cases)
        parameters = body.model_dump(exclude={"dataset_id", "acknowledge_fixture", "version_id", "index_mapping"})
        if body.judge_enabled:
            parameters.update(judge_model=grade["model"], judge_prompt=grade["prompt_version"])
        snap = {"release": 2, "snapshot_schema": "r3-evaluation-v1",
                "dataset": dataset, "dataset_version": frozen.digest, "cases": cases,
                "frozen_version": version_dict(frozen), "judge": grade,
                "parameters": parameters, "connection": config,
                "gate": gate.config_snapshot(),
                "metric_contract": "group2-v0.3-first-attempt-pair-precision-denominator-k",
                "index_mapping": body.index_mapping.model_dump() if body.index_mapping else None,
                "chunk_size_policy": "不发送 chunk_size/revision；仅运行服务方确认的独立 alias 索引及全题映射"}
        task = Evaluation(dataset_id=body.dataset_id, created_by=actor, snapshot=snap)
        db.add(task)
        db.flush()
        task_id = task.id
    audit(actor, "evaluation.create", str(task_id))
    try:
        runner.schedule(task_id)
    except Exception:
        with Session.begin() as db:
            failed = db.get(Evaluation, task_id)
            failed.status = "failed"
            failed.completed_at = now()
        raise HTTPException(502, "任务执行器不可用，任务已标记失败")
    return {"task_id": task_id, "status": "queued"}


@router.post("/evaluations", status_code=202)
def frozen_evaluation(body: FrozenTaskIn, user=Depends(roles("admin", "engineer"))):
    from .main import connection
    return create_evaluation(body, user.username, connection(), judge.config())
