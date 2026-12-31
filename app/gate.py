"""R3 US21: four-metric quality gate.

Design notes
------------
* Gate configuration lives in Setting(id=4); no schema break for R1/R2 databases.
* The configuration is copied into ``Evaluation.snapshot["gate"]`` at task
  creation time. Evaluation always interprets that frozen snapshot, so later
  edits to the global configuration never rewrite historical verdicts.
* The verdict is computed by an independent service function
  (``finalize_gate``) called from the runner when a task finishes, and stored
  in ``Evaluation.gate``. Report / dashboard / task detail only read it; they
  never recompute it on request, so repeated reads are stable.
* Missing / unknown values stay ``None``; they are never coerced to 0 and never
  enter an average. A query failure alone is never a quality pass.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import inspect, text

from .db import Evaluation, Session, Setting, now
from .schemas import GateConfigIn
from .security import audit, roles

METRICS = ("recall", "precision", "faithfulness", "relevancy")
UNIFIED_METRICS = ('recall', 'faithfulness', 'relevancy')


def required_metrics(cfg):
    return UNIFIED_METRICS if cfg.get('policy') == 'unified_v2' else METRICS
GATE_STATUSES = ("pass", "fail", "inconclusive", "disabled")
SETTING_ID = 4
LEGACY_NOTE = "旧版 R2 任务，创建时无门禁配置快照，未评估门禁；不伪造历史结论"

ADMIN = roles("admin")
READ = roles("admin", "engineer", "business")
router = APIRouter(prefix="/api")


# --------------------------------------------------------------------------- #
# Configuration (Setting id=4)
# --------------------------------------------------------------------------- #
def default_config() -> dict[str, Any]:
    """Disabled by default; no example thresholds masquerade as approved config."""
    return {
        "enabled": False,
        "thresholds": {},
        "minimum_scored_samples": 1,
        "config_version": 0,
        "updated_at": None,
        "updated_by": None,
    }


def config() -> dict[str, Any]:
    with Session() as db:
        row = db.get(Setting, SETTING_ID)
        return {**default_config(), **(dict(row.payload) if row else {})}


def config_snapshot(cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    """Copy only the verdict-relevant fields into a task's immutable snapshot."""
    cfg = cfg or config()
    return {
        "enabled": bool(cfg.get("enabled")),
        "policy": cfg.get('policy', 'four_metric_v1'),
        "minimum_refusal_samples": cfg.get('minimum_refusal_samples', 5),
        "refusal_correct_rate": cfg.get('refusal_correct_rate', .95),
        "thresholds": {m: cfg["thresholds"][m] for m in METRICS if m in cfg.get("thresholds", {})},
        "minimum_scored_samples": int(cfg.get("minimum_scored_samples", 1)),
        "config_version": int(cfg.get("config_version", 0)),
    }


@router.get("/gate/config")
def gate_config_get(user=Depends(READ)):
    return config()


@router.put("/gate/config")
def gate_config_put(body: GateConfigIn, user=Depends(ADMIN)):
    old = config()
    payload = {
        "enabled": body.enabled,
        "policy": body.policy,
        "minimum_refusal_samples": body.minimum_refusal_samples,
        "refusal_correct_rate": body.refusal_correct_rate,
        "thresholds": dict(body.thresholds),
        "minimum_scored_samples": body.minimum_scored_samples,
        "config_version": int(old.get("config_version", 0)) + 1,
        "updated_at": now().isoformat() + "Z",
        "updated_by": user.username,
    }
    with Session.begin() as db:
        row = db.get(Setting, SETTING_ID)
        if row:
            row.payload = payload
        else:
            db.add(Setting(id=SETTING_ID, payload=payload))
    audit(user.username, "gate.config.update",
          f"version={payload['config_version']};enabled={payload['enabled']};"
          f"minimum={payload['minimum_scored_samples']}")
    return payload


# --------------------------------------------------------------------------- #
# Pure verdict computation
# --------------------------------------------------------------------------- #
def _denominators(summary: dict[str, Any]) -> dict[str, int]:
    """Effective sample count per metric (never includes null / fault rows)."""
    scored = int(summary.get("scored_count") or 0)
    judged = int(summary.get("judge_scored_count") or 0)
    return {"recall": scored, "precision": scored, "faithfulness": judged, "relevancy": judged}


def evaluate(snapshot: dict[str, Any], summary: dict[str, Any], status: str) -> dict[str, Any]:
    """Compute a reproducible gate verdict from frozen inputs.

    ``snapshot`` is expected to contain ``gate`` (the config snapshot) and
    optionally ``retry``. ``summary`` is the R2 aggregate outcome. ``status`` is
    the task status. Returns a JSON-serialisable gate object with ``None`` for
    unknown metric values.
    """
    cfg = snapshot.get("gate")
    evaluated_at = now().isoformat() + "Z"
    metrics = {m: summary.get(m) for m in METRICS}
    denominators = _denominators(summary)

    base = {
        "enabled": False,
        "thresholds": {},
        "metrics": metrics,
        "denominators": denominators,
        "minimum_scored_samples": None,
        "reasons": [],
        "evaluated_at": evaluated_at,
        "config_version": None,
        "legacy": False,
        "config_source": "none",
    }

    # 1. No frozen config snapshot -> legacy R2 task, disabled (never fabricated).
    if not isinstance(cfg, dict) or not cfg:
        return {**base, "status": "disabled", "reasons": [LEGACY_NOTE],
                "legacy": True, "config_source": "legacy"}

    base.update({
        "enabled": bool(cfg.get("enabled")),
        "thresholds": dict(cfg.get("thresholds", {})),
        "minimum_scored_samples": cfg.get("minimum_scored_samples"),
        "config_version": cfg.get("config_version"),
        "config_source": "snapshot",
        'policy': cfg.get('policy', 'four_metric_v1'),
        'required_metrics': list(required_metrics(cfg)),
        'observation_metrics': ['precision'] if cfg.get('policy') == 'unified_v2' else [],
    })

    # 2. Disabled configuration -> disabled, never pass.
    if not base["enabled"]:
        base["reasons"].append("门禁未启用")
        base["status"] = "disabled"
        return base

    # 3. Only a complete full evaluation can receive a pass/fail verdict.
    if snapshot.get("retry"):
        base["reasons"].append("失败重试子集，非完整全量评测，不纳入门禁结论")
        base["status"] = "inconclusive"
        return base
    if status not in ("completed", "completed_with_errors"):
        base["reasons"].append(f"任务未完成（status={status}），无法判定")
        base["status"] = "inconclusive"
        return base

    # 4. Execution / judge faults affect decidability -> inconclusive, never pass.
    fault_count = int(summary.get("fault_count") or 0)
    judge_unknown = int(summary.get("judge_unknown_count") or 0)
    if fault_count:
        base["reasons"].append(f"问答执行故障 {fault_count} 条，影响可判定性")
    if judge_unknown:
        base["reasons"].append(f"裁判未知评分 {judge_unknown} 条，影响可判定性")
    if fault_count or judge_unknown or status == "completed_with_errors":
        base["status"] = "inconclusive"
        return base

    # 5. Missing / unknown metric values stay null -> inconclusive.
    required = required_metrics(cfg)
    if any(m not in cfg.get('thresholds', {}) for m in required):
        return {**base, 'status': 'inconclusive', 'reasons': ['冻结配置缺少必需门槛']}
    missing = [m for m in required if metrics[m] is None]
    if missing:
        base["reasons"].append("必需指标缺失或裁判未评分：" + ", ".join(missing))
        base["status"] = "inconclusive"
        return base

    # 6. Effective sample floor must be met for every metric.
    minimum = int(cfg.get("minimum_scored_samples", 1))
    short = [f"{m}={denominators[m]}<{minimum}" for m in required if denominators[m] < minimum]
    if short:
        base["reasons"].append("有效评分样本不足：" + ", ".join(short))
        base["status"] = "inconclusive"
        return base

    # 7. All four metrics present, sufficient, no blocking faults -> threshold.
    failed = [f"{m}={metrics[m]:.4f}<{cfg['thresholds'][m]}"
              for m in required if metrics[m] < cfg["thresholds"][m]]
    if cfg.get('policy') == 'unified_v2':
        if summary.get('zero_faithfulness_count') is None:
            return {**base, 'status': 'inconclusive', 'reasons': ['缺少单题无依据回答统计，需重新全量评测']}
        if summary['zero_faithfulness_count']:
            failed.append(f"存在{summary['zero_faithfulness_count']}条忠实度为零的回答，不能被均分掩盖")
        if summary.get('refusal_total_count', 0):
            if summary.get('refusal_scored_count', 0) < cfg.get('minimum_refusal_samples', 5):
                return {**base, 'status': 'inconclusive', 'reasons': ['拒答有效样本不足，不能忽略边界安全性']}
            if summary.get('refusal_correct_rate') is None:
                return {**base, 'status': 'inconclusive', 'reasons': ['拒答正确率缺失']}
            if summary['refusal_correct_rate'] < cfg.get('refusal_correct_rate', .95):
                failed.append('拒答正确率未达到冻结标准')
    if failed:
        base["reasons"].append("低于门禁阈值：" + ", ".join(failed))
        base["status"] = "fail"
    else:
        if (snapshot.get("judge") or {}).get("prompt_version") in {'quality-judge-evidence-v3','quality-judge-evidence-v4','quality-judge-evidence-v5'}:
            base['machine_status'] = 'pass'
            base['release_status'] = 'pending_human_review'
            base["reasons"].append("证据裁判尚未经过业务人工校准；机器达标仅供参考，需独立人工复核放行")
            base["status"] = "inconclusive"
            return base
        base["reasons"].append("必需指标均达到阈值且有效样本充足")
        base["status"] = "pass"
    return base


def gate_of(task: Evaluation) -> dict[str, Any]:
    """Return the stored verdict, or a legacy/disabled placeholder for old tasks."""
    if isinstance(task.gate, dict) and task.gate:
        return task.gate
    # A task created before the runner wrote a verdict (or legacy R2 task).
    return evaluate(task.snapshot or {}, task.summary or {}, task.status)


def finalize_gate(task_id: int) -> dict[str, Any]:
    """Runner completion hook. Computes and persists the verdict exactly once."""
    with Session.begin() as db:
        task = db.get(Evaluation, task_id)
        if task is None:
            return {}
        verdict = evaluate(task.snapshot or {}, task.summary or {}, task.status)
        task.gate = verdict
        return verdict


# --------------------------------------------------------------------------- #
# Backward-compatible migration: add evaluations.gate column if absent
# --------------------------------------------------------------------------- #
def ensure_schema(engine) -> None:
    columns = {c["name"] for c in inspect(engine).get_columns("evaluations")}
    if "gate" not in columns:
        with engine.begin() as conn:
            conn.execute(text("ALTER TABLE evaluations ADD COLUMN gate JSON"))
