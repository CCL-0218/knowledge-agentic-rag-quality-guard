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
    missing = [m for m in METRICS if metrics[m] is None]
    if missing:
        base["reasons"].append("必需指标缺失或裁判未评分：" + ", ".join(missing))
        base["status"] = "inconclusive"
        return base

    # 6. Effective sample floor must be met for every metric.
    minimum = int(cfg.get("minimum_scored_samples", 1))
    short = [f"{m}={denominators[m]}<{minimum}" for m in METRICS if denominators[m] < minimum]
    if short:
        base["reasons"].append("有效评分样本不足：" + ", ".join(short))
        base["status"] = "inconclusive"
        return base

    # 7. All four metrics present, sufficient, no blocking faults -> threshold.
    failed = [f"{m}={metrics[m]:.4f}<{cfg['thresholds'][m]}"
              for m in METRICS if metrics[m] < cfg["thresholds"][m]]
    if failed:
        base["reasons"].append("低于门禁阈值：" + ", ".join(failed))
        base["status"] = "fail"
    else:
        base["reasons"].append("四项指标均达到阈值且有效样本充足")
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
