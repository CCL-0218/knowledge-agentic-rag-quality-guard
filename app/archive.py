"""R3 US23: archived report search & audit.

Filters are explicitly validated; pagination is bounded; results are ordered by
creation time and contain only list-level summaries plus a drill-down task ID.
Authorised source text, per-case questions/answers, judge reasons and secrets
are never copied into a search index or public summary.
"""
from __future__ import annotations

from datetime import datetime, time

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select

from .db import Evaluation, Session
from .gate import gate_of
from .schemas import ArchiveQueryIn
from .security import audit, roles

router = APIRouter(prefix="/api")
READ = roles("admin", "engineer", "business")

# Allow-listed summary fields only. No per-case / answer / context / quote / key.
SUMMARY_FIELDS = (
    "id", "created_at", "completed_at", "created_by", "status", "dataset_id",
)


def _parse_dates(start: str | None, end: str | None):
    try:
        start_dt = datetime.combine(datetime.strptime(start, "%Y-%m-%d").date(), time.min) if start else None
        end_dt = datetime.combine(datetime.strptime(end, "%Y-%m-%d").date(), time.max) if end else None
    except ValueError:
        raise HTTPException(422, "日期格式应为 YYYY-MM-DD")
    if start_dt and end_dt and start_dt > end_dt:
        raise HTTPException(422, "开始日期不能晚于结束日期")
    return start_dt, end_dt


def _summary(task: Evaluation) -> dict:
    snap = task.snapshot or {}
    summary = task.summary or {}
    gate = gate_of(task)
    ds = snap.get("dataset", {})
    version = snap.get("frozen_version") or {}
    params = snap.get("parameters", {})
    return {
        "task_id": task.id,
        "created_at": task.created_at.isoformat(),
        "completed_at": task.completed_at.isoformat() if task.completed_at else None,
        "status": task.status,
        "dataset_id": task.dataset_id,
        "dataset_name": ds.get("name", ""),
        "dataset_version": snap.get("dataset_version", ""),
        "version_id": version.get("id"),
        "version_label": version.get("label"),
        "created_by": task.created_by,
        "source": snap.get("connection", {}).get("mode", ""),
        "top_k": params.get("top_k"),
        "rerank_enabled": params.get("rerank_enabled"),
        "retry": bool(snap.get("retry")),
        "gate_status": gate["status"],
        "scored_count": summary.get("scored_count"),
        "judge_scored_count": summary.get("judge_scored_count"),
        "fault_count": summary.get("fault_count", 0),
        "judge_unknown_count": summary.get("judge_unknown_count", 0),
        "metrics": {m: summary.get(m) for m in ("recall", "precision", "faithfulness", "relevancy")},
    }


@router.get("/archive")
def archive_search(
    dataset_id: int | None = Query(None, ge=1),
    version_id: int | None = Query(None, ge=1),
    start: str | None = None,
    end: str | None = None,
    gate_status: str | None = Query(None, pattern="^(pass|fail|inconclusive|disabled)$"),
    task_status: str | None = Query(None, pattern="^(queued|running|completed|completed_with_errors|failed|interrupted)$"),
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    newest_first: bool = False,
    user=Depends(READ),
):
    # Explicit validation through the shared contract model.
    ArchiveQueryIn(dataset_id=dataset_id, version_id=version_id, start=start, end=end,
                   gate_status=gate_status, task_status=task_status, limit=limit, offset=offset)
    start_dt, end_dt = _parse_dates(start, end)
    with Session() as db:
        query = select(Evaluation)
        if dataset_id:
            query = query.where(Evaluation.dataset_id == dataset_id)
        if start_dt:
            query = query.where(Evaluation.created_at >= start_dt)
        if end_dt:
            query = query.where(Evaluation.created_at <= end_dt)
        if task_status:
            query = query.where(Evaluation.status == task_status)
        order = (Evaluation.created_at.desc(), Evaluation.id.desc()) if newest_first else (Evaluation.created_at, Evaluation.id)
        tasks = db.scalars(query.order_by(*order)).all()

    items = [_summary(t) for t in tasks]
    if version_id:
        items = [x for x in items if x["version_id"] == version_id]
    if gate_status:
        items = [x for x in items if x["gate_status"] == gate_status]
    total = len(items)
    page = items[offset: offset + limit]
    detail = ";".join(f"{k}={v}" for k, v in {
        "dataset_id": dataset_id, "version_id": version_id, "start": start, "end": end,
        "gate_status": gate_status, "task_status": task_status, "limit": limit, "offset": offset,
    }.items() if v is not None)
    audit(user.username, "archive.search", detail or "all")
    return {"total": total, "limit": limit, "offset": offset, "items": page}


@router.get("/archive/{task_id}")
def archive_detail(task_id: int, user=Depends(READ)):
    """Drill-down summary only: no authorised source text or per-case payload."""
    with Session() as db:
        task = db.get(Evaluation, task_id)
        if task is None:
            raise HTTPException(404, "记录不存在")
        data = _summary(task)
        data["gate"] = gate_of(task)
    audit(user.username, "archive.view", str(task_id))
    return data
