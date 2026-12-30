"""In-app inbox notifications for scheduled regression runs.

The payload is intentionally a small, redacted summary. Question text, answers,
credentials and raw connection/judge snapshots are never copied here.
"""
from sqlalchemy import select

from .db import Evaluation, Notification, RegressionSchedule, Session, User

GATE_STATUSES = {"pass", "fail", "inconclusive", "disabled"}
KINDS = {
    "completed": ("regression_completed", "定时回归完成"),
    "completed_with_errors": ("regression_completed_with_errors", "定时回归完成（有异常）"),
    "failed": ("regression_failed", "定时回归执行失败"),
    "interrupted": ("regression_interrupted", "定时回归已中断"),
}
SUMMARY_KEYS = (
    "count", "scored_count", "judge_scored_count", "recall", "precision",
    "faithfulness", "relevancy", "fault_count", "judge_unknown_count", "judge_status",
)


def notification_dict(item):
    return {
        "id": item.id,
        "recipient": item.recipient,
        "kind": item.kind,
        "title": item.title,
        "payload": item.payload or {},
        "created_at": item.created_at.isoformat(),
        "read_at": item.read_at.isoformat() if item.read_at else None,
        "read": item.read_at is not None,
    }


def _safe_summary(task):
    summary = task.summary or {}
    return {key: summary.get(key) for key in SUMMARY_KEYS if key in summary}


def _extract_gate_status(task):
    summary = task.summary or {}
    snapshot = task.snapshot or {}
    stored = task.gate if isinstance(task.gate, dict) else {}
    candidates = [stored.get("status"), summary.get("gate_status"), snapshot.get("gate_status")]
    for container in (summary.get("gate"), summary.get("gate_result"), snapshot.get("gate"), snapshot.get("gate_result")):
        if isinstance(container, dict):
            candidates.append(container.get("status"))
    return next((value for value in candidates if value in GATE_STATUSES), None)


def _recipients(db, creator):
    names = {creator} if creator else set()
    names.update(db.scalars(select(User.username).where(User.role == "admin")).all())
    return sorted(name for name in names if name)


def _event_exists(db, event_key):
    if not event_key:
        return False
    return db.scalar(select(Notification.id).where(Notification.event_key == event_key)) is not None


def _add(db, *, recipient, kind, title, payload, event_key):
    if _event_exists(db, event_key):
        return None
    item = Notification(
        username=recipient,
        recipient=recipient,
        kind=kind,
        title=title[:200],
        payload=payload,
        event_key=event_key,
    )
    db.add(item)
    return item


def notify_evaluation_finished(task_id):
    """Create completion/failure and gate-change inbox items for a scheduled task."""
    created = []
    with Session.begin() as db:
        task = db.get(Evaluation, task_id)
        if task is None or task.status in ("queued", "running"):
            return []
        snapshot = task.snapshot or {}
        # Retry child tasks are diagnostic subsets; they must not emit plan-level
        # completion or gate-change notices that look like a full regression run.
        if snapshot.get("retry"):
            return []
        meta = snapshot.get("schedule") if isinstance(snapshot.get("schedule"), dict) else {}
        schedule_id = meta.get("id") or snapshot.get("schedule_id")
        if schedule_id is None:
            return []
        try:
            schedule_id = int(schedule_id)
        except (TypeError, ValueError):
            return []
        schedule = db.get(RegressionSchedule, schedule_id)
        plan_name = meta.get("name") or (schedule.name if schedule else f"回归计划 #{schedule_id}")
        creator = meta.get("created_by") or (schedule.created_by if schedule else task.created_by)
        recipients = _recipients(db, creator)
        status = task.status
        kind, title_prefix = KINDS.get(status, KINDS["failed"])
        gate_status = _extract_gate_status(task)
        previous_gate = schedule.last_gate_status if schedule else None
        if schedule and schedule.last_task_id == task.id:
            schedule.last_status = status
            if gate_status:
                schedule.last_gate_status = gate_status
        summary = _safe_summary(task)
        payload = {
            "schedule_id": schedule_id,
            "task_id": task_id,
            "status": status,
            "scheduled_for": meta.get("scheduled_for"),
            "manual_trigger": bool(meta.get("manual_trigger")),
            "metrics": summary,
            "gate_status": gate_status,
            "gate_status_display": gate_status or "待联调",
            "timezone": "UTC",
        }
        for recipient in recipients:
            item = _add(
                db,
                recipient=recipient,
                kind=kind,
                title=f"{title_prefix}：{plan_name}",
                payload=payload,
                event_key=f"evaluation:{task_id}:{status}:{recipient}",
            )
            if item is not None:
                created.append(item)
        if gate_status and gate_status != previous_gate:
            gate_payload = {
                "schedule_id": schedule_id,
                "task_id": task_id,
                "previous_gate_status": previous_gate,
                "gate_status": gate_status,
                "gate_status_display": gate_status,
                "metrics": summary,
                "timezone": "UTC",
            }
            for recipient in recipients:
                item = _add(
                    db,
                    recipient=recipient,
                    kind="gate_status_changed",
                    title=f"门禁状态变化：{plan_name}（{previous_gate or '待联调'} → {gate_status}）",
                    payload=gate_payload,
                    event_key=f"evaluation:{task_id}:gate:{gate_status}:{recipient}",
                )
                if item is not None:
                    created.append(item)
    return [notification_dict(item) for item in created]


def notify_schedule_paused(schedule_id, reason):
    created = []
    with Session.begin() as db:
        schedule = db.get(RegressionSchedule, schedule_id)
        if schedule is None:
            return []
        stamp = schedule.updated_at.isoformat() if schedule.updated_at else "paused"
        recipients = _recipients(db, schedule.created_by)
        payload = {
            "schedule_id": schedule.id,
            "status": "paused",
            "reason": reason,
            "next_run_at": None,
            "timezone": "UTC",
        }
        for recipient in recipients:
            item = _add(
                db,
                recipient=recipient,
                kind="schedule_paused",
                title=f"定时回归已暂停：{schedule.name}",
                payload=payload,
                event_key=f"schedule:{schedule.id}:paused:{stamp}:{recipient}",
            )
            if item is not None:
                created.append(item)
    return [notification_dict(item) for item in created]
