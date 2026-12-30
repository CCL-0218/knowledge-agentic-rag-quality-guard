"""Shared evaluation validation and immutable snapshot construction."""
import copy
import hashlib
import json

from fastapi import HTTPException

from . import gate, judge
from .db import Dataset, DatasetVersion, Evaluation, Session, Setting
from .release2 import freeze, version_dict
from .schemas import ConfigIn, TaskIn

METRIC_CONTRACT = "group2-v0.3-first-attempt-pair-precision-denominator-k"
CHUNK_SIZE_POLICY = "仅记录已有索引配置，不发送给问答接口；更改数值不会重建索引"


def defaults():
    data = ConfigIn().model_dump(exclude={"api_key"})
    return {**data, "api_key_encrypted": ""}


def connection_in(db):
    setting = db.get(Setting, 1)
    return dict(setting.payload) if setting else defaults()


def connection():
    with Session() as db:
        return connection_in(db)


def safe_connection(config):
    return {k: v for k, v in (config or {}).items() if k != "api_key_encrypted"} | {
        "api_key_configured": bool((config or {}).get("api_key_encrypted"))
    }


def payload_digest(payload):
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(raw.encode()).hexdigest()


def require_dataset(db, dataset_id):
    dataset = db.get(Dataset, dataset_id)
    if dataset is None:
        raise HTTPException(404, "数据集不存在或已不可用")
    return dataset


def require_version(db, version_id):
    version = db.get(DatasetVersion, version_id)
    if version is None:
        raise HTTPException(404, "冻结版本不存在或已不可用")
    return version


def validate_frozen_version(db, dataset, version, config_mode=None):
    if version.dataset_id != dataset.id:
        raise HTTPException(422, "冻结版本不属于所选数据集")
    payload = version.payload or {}
    if payload_digest(payload) != version.digest:
        raise HTTPException(422, "冻结版本摘要不一致，版本已不可用；不会改用最新草稿")
    cases = payload.get("cases") or []
    if not cases:
        raise HTTPException(422, "数据集没有样例")
    if any(case.get("reference_status") == "source_only" for case in cases):
        raise HTTPException(
            422,
            "此版本仍有待对齐的原文证据；先绑定第一组实际文档/子块 UUID，核对拒答覆盖范围并冻结新版本，再创建真实评测。原文定位编号不能计算检索分数。",
        )
    if config_mode == "fixture" and any(case.get("source_corpus_id") == "guanglian-v1" for case in cases):
        raise HTTPException(422, "业务资料题集未录制问答结果；请对接真实问答服务，不使用教学回放冒充评测。")
    dataset_payload = payload.get("dataset") or {}
    if not dataset_payload.get("kb_id"):
        raise HTTPException(422, "冻结版本缺少知识库绑定")
    return cases, dataset_payload


def validate_upstream_scope(config, dataset_payload):
    """Apply task 1's local preflight checks without treating them as upstream authorization."""
    if config.get("mode") != "http":
        return
    if not config.get("api_key_encrypted"):
        raise HTTPException(422, "待联调：请先配置第二组评测凭证")
    allowed = config.get("authorized_kb_ids") or []
    if not allowed:
        raise HTTPException(422, "待联调：请登记服务方确认的实际 KB 授权范围")
    if dataset_payload.get("kb_id") not in allowed:
        raise HTTPException(409, "冻结题集的 KB alias 不在已确认授权范围内")


def validate_index_mapping(body, config, dataset_payload, cases):
    """Reuse task 1's real-index UUID validation for manual and scheduled runs."""
    from .r3_experiments import validate_mapping
    validate_mapping(body, config, dataset_payload, cases)


def judge_for_task(enabled):
    if not enabled:
        return {"enabled": False}
    raw = judge.config()
    if not raw.get("enabled"):
        raise HTTPException(422, "请先在裁判配置中启用并保存实际模型；未配置时不会生成评分")
    snapshot = judge.snapshot(raw)
    return validate_judge_snapshot(snapshot)


def validate_judge_snapshot(snapshot):
    if not snapshot or not snapshot.get("enabled"):
        return {"enabled": False}
    if not str(snapshot.get("model", "")).strip():
        raise HTTPException(422, "计划绑定的裁判快照缺少实际模型名")
    prompt_version = snapshot.get("prompt_version")
    if prompt_version not in judge.PROMPTS:
        raise HTTPException(422, "计划绑定的裁判提示词版本不可用")
    expected = hashlib.sha256(judge.PROMPTS[prompt_version].encode()).hexdigest()
    if snapshot.get("prompt_sha256") and snapshot["prompt_sha256"] != expected:
        raise HTTPException(422, "计划绑定的裁判提示词摘要与当前版本不一致")
    if snapshot.get("prompt_text") and snapshot["prompt_text"] != judge.PROMPTS[prompt_version]:
        raise HTTPException(422, "计划绑定的裁判提示词内容与版本不一致")
    return snapshot


def parameters_for_task(body: TaskIn, judge_snapshot):
    enabled = bool(body.judge_enabled)
    return {
        "top_k": body.top_k,
        "rerank_enabled": body.rerank_enabled,
        "brain_version": body.brain_version,
        "index_revision": body.index_revision,
        "chunk_size": body.chunk_size,
        "chunk_size_unit": body.chunk_size_unit,
        "judge_model": judge_snapshot["model"] if enabled else body.judge_model,
        "judge_prompt": judge_snapshot["prompt_version"] if enabled else body.judge_prompt,
        "judge_enabled": enabled,
    }


def build_task_snapshot(*, frozen, dataset_payload, cases, parameters, judge_snapshot, config, extra=None,
                        gate_snapshot=None, index_mapping=None):
    snapshot = {
        "release": 2,
        "snapshot_schema": "r3-evaluation-v1",
        "dataset": copy.deepcopy(dataset_payload),
        "dataset_version": frozen.digest,
        "cases": copy.deepcopy(cases),
        "frozen_version": version_dict(frozen),
        "judge": copy.deepcopy(judge_snapshot),
        "parameters": copy.deepcopy(parameters),
        "connection": copy.deepcopy(config),
        "gate": copy.deepcopy(gate_snapshot if gate_snapshot is not None else gate.config_snapshot()),
        "metric_contract": METRIC_CONTRACT,
        "chunk_size_policy": CHUNK_SIZE_POLICY,
    }
    if index_mapping:
        snapshot["index_mapping"] = copy.deepcopy(index_mapping)
    if extra:
        snapshot.update(copy.deepcopy(extra))
    return snapshot


def create_evaluation_from_body(db, body: TaskIn, actor, config, judge_snapshot, extra=None):
    dataset = require_dataset(db, body.dataset_id)
    if body.version_id is not None:
        frozen = require_version(db, body.version_id)
    else:
        frozen = freeze(db, dataset, actor, reuse=True)
    cases, dataset_payload = validate_frozen_version(db, dataset, frozen, config.get("mode"))
    validate_upstream_scope(config, dataset_payload)
    validate_index_mapping(body, config, dataset_payload, cases)
    parameters = parameters_for_task(body, judge_snapshot)
    snapshot = build_task_snapshot(
        frozen=frozen,
        dataset_payload=dataset_payload,
        cases=cases,
        parameters=parameters,
        judge_snapshot=judge_snapshot,
        config=config,
        extra=extra,
    )
    task = Evaluation(dataset_id=dataset.id, created_by=actor, snapshot=snapshot)
    db.add(task)
    db.flush()
    return task, frozen, dataset_payload, cases, parameters
