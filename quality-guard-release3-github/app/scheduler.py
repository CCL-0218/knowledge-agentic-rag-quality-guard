"""Single-process, DB-backed regression scheduler.

Only one application process/worker is supported. The next_run_at column is
advanced in the same transaction that creates an Evaluation, so repeated polls
and restarts cannot create a second task for the same scheduled window.
UTC is used explicitly; there is no local DST adjustment.
"""
import asyncio
import copy
import logging
import os
import threading
from datetime import datetime, time, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import select

from . import notifications, runner
from .db import Dataset, DatasetVersion, Evaluation, RegressionSchedule, Session, now
from .evaluation_service import (
    build_task_snapshot, validate_frozen_version, validate_judge_snapshot,
    validate_index_mapping, validate_upstream_scope,
)
from .release2 import version_dict
from .schemas import IndexMapping, TaskIn
from .security import audit

log = logging.getLogger(__name__)
_poll_lock = threading.Lock()
_task = None


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _as_utc_naive(value):
    if value.tzinfo is not None:
        return value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


def compute_next_run(frequency, hour, minute, after, day_of_week=None):
    """Return the first configured UTC slot strictly after ``after``."""
    after = _as_utc_naive(after)
    if frequency not in ("daily", "weekly"):
        raise ValueError("frequency must be daily or weekly")
    if not 0 <= hour <= 23 or not 0 <= minute <= 59:
        raise ValueError("hour/minute out of range")
    if frequency == "weekly":
        if day_of_week is None or not 0 <= day_of_week <= 6:
            raise ValueError("weekly schedule requires day_of_week 0..6 (Monday=0)")
        candidate = datetime.combine(
            after.date() + timedelta(days=(day_of_week - after.weekday()) % 7),
            time(hour, minute),
        )
        if candidate <= after:
            candidate += timedelta(days=7)
        return candidate
    candidate = datetime.combine(after.date(), time(hour, minute))
    if candidate <= after:
        candidate += timedelta(days=1)
    return candidate


def next_run_at(frequency, hour, minute, after, day_of_week=None):
    return compute_next_run(frequency, hour, minute, after, day_of_week)


def next_run(schedule, after=None):
    return compute_next_run(
        schedule.frequency,
        schedule.hour,
        schedule.minute,
        after or utcnow(),
        schedule.day_of_week,
    )


def validate_schedule_snapshot(db, schedule):
    dataset = db.get(Dataset, schedule.dataset_id)
    if dataset is None:
        raise HTTPException(409, "绑定的数据集已删除，计划已暂停")
    version = db.get(DatasetVersion, schedule.version_id)
    if version is None:
        raise HTTPException(409, "绑定的冻结版本不存在，计划已暂停")
    if version.digest != schedule.version_digest:
        raise HTTPException(409, "绑定冻结版本的 digest 与计划快照不一致，不会改用最新草稿")
    source = schedule.source_snapshot or {}
    mode = source.get("mode")
    if mode not in ("fixture", "http"):
        raise HTTPException(409, "计划的数据来源快照无效")
    if mode == "fixture" and not schedule.fixture_acknowledged:
        raise HTTPException(409, "离线回放计划缺少 fixture 确认，计划已暂停")
    cases, dataset_payload = validate_frozen_version(db, dataset, version, mode)
    validate_upstream_scope(source, dataset_payload)
    mapping = IndexMapping.model_validate(schedule.index_mapping) if schedule.index_mapping else None
    task_body = TaskIn(
        dataset_id=dataset.id, version_id=version.id,
        top_k=(schedule.parameters or {}).get("top_k", 5),
        rerank_enabled=(schedule.parameters or {}).get("rerank_enabled", True),
        brain_version=(schedule.parameters or {}).get("brain_version", "unverified"),
        index_revision=(schedule.parameters or {}).get("index_revision", "unverified"),
        chunk_size=(schedule.parameters or {}).get("chunk_size"),
        chunk_size_unit=(schedule.parameters or {}).get("chunk_size_unit", "unknown"),
        judge_enabled=bool((schedule.parameters or {}).get("judge_enabled")),
        acknowledge_fixture=bool(schedule.fixture_acknowledged),
        index_mapping=mapping,
    )
    validate_index_mapping(task_body, source, dataset_payload, cases)
    judge_snapshot = validate_judge_snapshot(copy.deepcopy(schedule.judge_snapshot or {"enabled": False}))
    parameters = copy.deepcopy(schedule.parameters or {})
    if judge_snapshot.get("enabled"):
        if (parameters.get("judge_model") != judge_snapshot.get("model")
                or parameters.get("judge_prompt") != judge_snapshot.get("prompt_version")):
            raise HTTPException(409, "计划参数中的裁判标识与裁判快照不一致，不会静默替换")
    return version, dataset_payload, cases, parameters, judge_snapshot


def _snapshot_for_run(schedule, version, dataset_payload, cases, parameters, judge_snapshot, scheduled_for, manual):
    schedule_meta = {
        "id": schedule.id,
        "name": schedule.name,
        "created_by": schedule.created_by,
        "scheduled_for": scheduled_for.isoformat(),
        "manual_trigger": bool(manual),
    }
    return build_task_snapshot(
        frozen=version,
        dataset_payload=dataset_payload,
        cases=cases,
        parameters=parameters,
        judge_snapshot=judge_snapshot,
        config=schedule.source_snapshot,
        gate_snapshot=schedule.gate_snapshot,
        index_mapping=schedule.index_mapping,
        extra={
            "schedule_id": schedule.id,
            "schedule_created_by": schedule.created_by,
            "scheduled_for": scheduled_for.isoformat(),
            "trigger": "manual" if manual else "scheduled",
            "fixture_acknowledged": bool(schedule.fixture_acknowledged),
            "schedule": schedule_meta,
        },
    )


def _pause_in_db(schedule, current, reason):
    schedule.enabled = False
    schedule.next_run_at = None
    schedule.disabled_reason = reason
    schedule.updated_at = current
    return {"paused": reason}


def _trigger_in_db(db, schedule, current, manual=False, window=None):
    try:
        version, dataset_payload, cases, parameters, judge_snapshot = validate_schedule_snapshot(db, schedule)
        scheduled_for = window or current
        next_run = None if manual else compute_next_run(
            schedule.frequency,
            schedule.hour,
            schedule.minute,
            current,
            schedule.day_of_week,
        )
        snapshot = _snapshot_for_run(
            schedule, version, dataset_payload, cases, parameters, judge_snapshot, scheduled_for, manual
        )
    except HTTPException as exc:
        return _pause_in_db(schedule, current, str(exc.detail))
    except Exception:
        log.exception("Could not prepare scheduled evaluation for plan %s", schedule.id)
        return _pause_in_db(schedule, current, "计划快照校验或生成失败，请检查绑定版本、参数和裁判配置；计划已暂停")
    task = Evaluation(
        dataset_id=schedule.dataset_id,
        created_by=schedule.created_by,
        created_at=current,
        snapshot=snapshot,
    )
    db.add(task)
    db.flush()
    schedule.last_run_at = current
    schedule.last_task_id = task.id
    schedule.last_status = "queued"
    schedule.updated_at = current
    if not manual:
        schedule.last_window = scheduled_for
        schedule.next_run_at = next_run
    return {"task_id": task.id, "window": scheduled_for.isoformat() if not manual else None}


def poll_once(clock=None, dispatch=True):
    """Create tasks for due schedules. Returns the newly created task IDs."""
    current = _as_utc_naive((clock or utcnow)())
    created = []
    paused = []
    with _poll_lock:
        with Session.begin() as db:
            due = db.scalars(
                select(RegressionSchedule)
                .where(
                    RegressionSchedule.enabled.is_(True),
                    RegressionSchedule.next_run_at.is_not(None),
                    RegressionSchedule.next_run_at <= current,
                )
                .order_by(RegressionSchedule.next_run_at, RegressionSchedule.id)
                .with_for_update()
            ).all()
            for schedule in due:
                window = schedule.next_run_at
                outcome = _trigger_in_db(db, schedule, current, manual=False, window=window)
                if "task_id" in outcome:
                    created.append((schedule.id, outcome["task_id"], window.isoformat()))
                elif "paused" in outcome:
                    paused.append((schedule.id, outcome["paused"]))
    for schedule_id, task_id, window in created:
        audit("scheduler", "schedule.trigger", f"{schedule_id}:{task_id}:{window}")
        if dispatch:
            try:
                runner.schedule(task_id)
            except Exception:
                log.exception("Could not dispatch scheduled evaluation %s", task_id)
    for schedule_id, reason in paused:
        audit("scheduler", "schedule.pause", f"{schedule_id}:{reason}")
        notifications.notify_schedule_paused(schedule_id, reason)
    return [task_id for _, task_id, _ in created]


def trigger_now(schedule_id, clock=None):
    """Manually run a plan through the same snapshot path without consuming its next slot."""
    current = _as_utc_naive((clock or utcnow)())
    with _poll_lock:
        with Session.begin() as db:
            schedule = db.get(RegressionSchedule, schedule_id)
            if schedule is None:
                return {"error": "not_found"}
            if not schedule.enabled:
                return {"error": "disabled", "reason": schedule.disabled_reason or "计划已停用"}
            outcome = _trigger_in_db(db, schedule, current, manual=True)
        if "paused" in outcome:
            audit("scheduler", "schedule.pause", f"{schedule_id}:{outcome['paused']}")
            notifications.notify_schedule_paused(schedule_id, outcome["paused"])
            return {"error": "paused", "reason": outcome["paused"]}
        task_id = outcome["task_id"]
        audit("scheduler", "schedule.run_now", f"{schedule_id}:{task_id}")
        try:
            runner.schedule(task_id)
        except Exception:
            log.exception("Could not dispatch manual evaluation %s", task_id)
        return {"task_id": task_id, "status": "queued"}


def recover_after_restart():
    """After queued/running tasks are marked interrupted, notify for plan last tasks."""
    task_ids = []
    with Session.begin() as db:
        rows = db.execute(
            select(RegressionSchedule, Evaluation)
            .join(Evaluation, Evaluation.id == RegressionSchedule.last_task_id)
            .where(Evaluation.status == "interrupted")
        ).all()
        for schedule, task in rows:
            schedule.last_status = "interrupted"
            schedule.updated_at = now()
            task_ids.append(task.id)
    for task_id in task_ids:
        notifications.notify_evaluation_finished(task_id)
    return task_ids


def poll_interval():
    try:
        return max(0.1, float(os.getenv("SCHEDULER_POLL_SECONDS", "30")))
    except ValueError:
        return 30.0


def scheduler_enabled():
    return os.getenv("SCHEDULER_ENABLED", "1").strip().lower() not in {"0", "false", "off", "no"}


async def _run_loop():
    while True:
        try:
            await asyncio.to_thread(poll_once)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Regression scheduler poll failed")
        await asyncio.sleep(poll_interval())


def start():
    global _task
    if not scheduler_enabled():
        return None
    if _task is None or _task.done():
        _task = asyncio.create_task(_run_loop(), name="quality-guard-regression-scheduler")
    return _task


async def stop():
    global _task
    task, _task = _task, None
    if task is None:
        return
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass
    except Exception:
        log.exception("Regression scheduler stopped with an error")
