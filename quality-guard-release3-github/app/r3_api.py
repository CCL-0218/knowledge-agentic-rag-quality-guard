"""R3 US22 schedules and in-app notification routes."""
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select, update

from . import gate, judge, notifications, scheduler
from .db import Dataset, Notification, RegressionSchedule, Session, now
from .evaluation_service import (
    connection,
    judge_for_task,
    parameters_for_task,
    require_dataset,
    require_version,
    safe_connection,
    validate_index_mapping,
    validate_upstream_scope,
    validate_frozen_version,
)
from .release2 import version_lock
from .schemas import ScheduleIn, ScheduleToggleIn
from .security import audit, current_user, roles

router = APIRouter(prefix="/api")
ADMIN = roles("admin")
EXECUTE = roles("admin", "engineer")
READ = roles("admin", "engineer", "business")


def _iso(value):
    return value.isoformat() if value else None


def schedule_dict(item):
    return {
        "id": item.id,
        "name": item.name,
        "dataset_id": item.dataset_id,
        "dataset_name": item.dataset_name,
        "version_id": item.version_id,
        "version_label": item.version_label,
        "version_digest": item.version_digest,
        "case_count": item.case_count,
        "frequency": item.frequency,
        "day_of_week": item.day_of_week,
        "hour": item.hour,
        "minute": item.minute,
        "timezone": "UTC",
        "enabled": item.enabled,
        "created_by": item.created_by,
        "created_at": _iso(item.created_at),
        "updated_at": _iso(item.updated_at),
        "last_run_at": _iso(item.last_run_at),
        "next_run_at": _iso(item.next_run_at),
        "last_window": _iso(item.last_window),
        "last_task_id": item.last_task_id,
        "last_status": item.last_status,
        "last_gate_status": item.last_gate_status,
        "disabled_reason": item.disabled_reason or "",
        "parameters": item.parameters or {},
        "judge": judge.safe_config(item.judge_snapshot or {"enabled": False}),
        "source": safe_connection(item.source_snapshot or {}),
        "fixture_acknowledged": bool(item.fixture_acknowledged),
    }


def _get_schedule(db, schedule_id):
    item = db.get(RegressionSchedule, schedule_id)
    if item is None:
        raise HTTPException(404, "回归计划不存在")
    return item


@router.post("/schedules", status_code=201)
def schedule_add(body: ScheduleIn, user=Depends(EXECUTE)):
    config = connection()
    if config["mode"] == "fixture" and not body.acknowledge_fixture:
        raise HTTPException(422, "请明确确认：离线教学回放不代表线上模型质量")
    judge_snapshot = judge_for_task(body.judge_enabled)
    with version_lock, Session.begin() as db:
        dataset = require_dataset(db, body.dataset_id)
        version = require_version(db, body.version_id)
        cases, dataset_payload = validate_frozen_version(db, dataset, version, config["mode"])
        validate_upstream_scope(config, dataset_payload)
        validate_index_mapping(body, config, dataset_payload, cases)
        parameters = parameters_for_task(body, judge_snapshot)
        current = now()
        next_run = (
            scheduler.compute_next_run(body.frequency, body.hour, body.minute, current, body.day_of_week)
            if body.enabled else None
        )
        item = RegressionSchedule(
            name=body.name,
            dataset_id=dataset.id,
            dataset_name=dataset_payload.get("name") or dataset.name,
            version_id=version.id,
            version_label=version.label,
            version_digest=version.digest,
            case_count=len(cases),
            frequency=body.frequency,
            day_of_week=body.day_of_week,
            hour=body.hour,
            minute=body.minute,
            time_utc=f"{body.hour:02d}:{body.minute:02d}",
            enabled=body.enabled,
            created_by=user.username,
            created_at=current,
            updated_at=current,
            next_run_at=next_run,
            disabled_reason="" if body.enabled else "计划已停用",
            parameters=parameters,
            judge_snapshot=judge_snapshot,
            source_snapshot=config,
            fixture_acknowledged=bool(body.acknowledge_fixture),
            index_mapping=body.index_mapping.model_dump() if body.index_mapping else None,
            gate_snapshot=gate.config_snapshot(),
        )
        db.add(item)
        db.flush()
        result = schedule_dict(item)
    audit(user.username, "schedule.create", str(result["id"]))
    return result


@router.get("/schedules")
def schedules(user=Depends(READ)):
    with Session() as db:
        rows = db.scalars(select(RegressionSchedule).order_by(RegressionSchedule.id.desc())).all()
        return [schedule_dict(item) for item in rows]


@router.get("/schedules/{id}")
def schedule_get(id: int, user=Depends(READ)):
    with Session() as db:
        return schedule_dict(_get_schedule(db, id))


def _toggle_schedule(schedule_id, enabled, user):
    with version_lock, Session.begin() as db:
        item = _get_schedule(db, schedule_id)
        if bool(item.enabled) == bool(enabled):
            return schedule_dict(item), False
        if enabled:
            scheduler.validate_schedule_snapshot(db, item)
            current = now()
            item.enabled = True
            item.disabled_reason = ""
            item.next_run_at = scheduler.compute_next_run(
                item.frequency, item.hour, item.minute, current, item.day_of_week
            )
            item.updated_at = current
        else:
            item.enabled = False
            item.next_run_at = None
            item.disabled_reason = "已手动停用"
            item.updated_at = now()
        db.flush()
        return schedule_dict(item), True


@router.patch("/schedules/{id}")
@router.put("/schedules/{id}")
def schedule_toggle(id: int, body: ScheduleToggleIn, user=Depends(EXECUTE)):
    result, changed = _toggle_schedule(id, body.enabled, user)
    if changed:
        audit(user.username, "schedule.enable" if body.enabled else "schedule.disable", str(id))
    return result


@router.post("/schedules/{id}/enable")
def schedule_enable(id: int, user=Depends(EXECUTE)):
    result, changed = _toggle_schedule(id, True, user)
    if changed:
        audit(user.username, "schedule.enable", str(id))
    return result


@router.post("/schedules/{id}/disable")
def schedule_disable(id: int, user=Depends(EXECUTE)):
    result, changed = _toggle_schedule(id, False, user)
    if changed:
        audit(user.username, "schedule.disable", str(id))
    return result


@router.post("/schedules/{id}/run-now", status_code=202)
def schedule_run_now(id: int, user=Depends(EXECUTE)):
    result = scheduler.trigger_now(id)
    if result.get("error") == "not_found":
        raise HTTPException(404, "回归计划不存在")
    if result.get("error") in ("disabled", "paused"):
        raise HTTPException(409, result.get("reason") or "计划当前不可运行")
    audit(user.username, "schedule.run_now", f"{id}:{result['task_id']}")
    return result


@router.get("/notifications")
def notification_list(
    unread_only: bool = False,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    user=Depends(current_user),
):
    with Session() as db:
        query = select(Notification).where(Notification.recipient == user.username)
        if unread_only:
            query = query.where(Notification.read_at.is_(None))
        rows = db.scalars(
            query.order_by(Notification.created_at.desc(), Notification.id.desc())
            .offset(offset)
            .limit(limit)
        ).all()
        return [notifications.notification_dict(item) for item in rows]


@router.get("/notifications/unread-count")
def notification_unread_count(user=Depends(current_user)):
    with Session() as db:
        count = db.scalar(
            select(func.count(Notification.id)).where(
                Notification.recipient == user.username,
                Notification.read_at.is_(None),
            )
        ) or 0
    return {"unread_count": count, "unread": count}


@router.post("/notifications/read-all")
def notification_read_all(user=Depends(current_user)):
    current = now()
    with Session.begin() as db:
        result = db.execute(
            update(Notification)
            .where(Notification.recipient == user.username, Notification.read_at.is_(None))
            .values(read_at=current)
        )
        changed = result.rowcount or 0
    return {"updated": changed, "unread_count": 0, "unread": 0}


def _owned_notification(db, notification_id, username):
    item = db.get(Notification, notification_id)
    if item is None:
        raise HTTPException(404, "通知不存在")
    if item.recipient != username:
        raise HTTPException(403, "无权访问该通知")
    return item


@router.get("/notifications/{id}")
def notification_get(id: int, user=Depends(current_user)):
    with Session() as db:
        item = _owned_notification(db, id, user.username)
        return notifications.notification_dict(item)


@router.post("/notifications/{id}/read")
@router.put("/notifications/{id}/read")
def notification_read(id: int, user=Depends(current_user)):
    with Session.begin() as db:
        item = _owned_notification(db, id, user.username)
        if item.read_at is None:
            item.read_at = now()
            db.flush()
        return notifications.notification_dict(item)
