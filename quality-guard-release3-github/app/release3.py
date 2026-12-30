import hashlib
import json
import secrets
from datetime import datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import inspect, select, text

from .db import Evaluation, Session, ShareLink, engine, now
from .gate import gate_of
from .release2 import dashboard as dashboard_data
from .security import audit, roles


router = APIRouter(prefix="/api")
EXECUTE = roles("admin", "engineer")
READ = roles("admin", "engineer", "business")

METRICS = ("recall", "precision", "faithfulness", "relevancy")
SHARE_SCHEMA = "quality-share-v1"
EXPORT_SCHEMA = "quality-dashboard-export-v1"
UNAVAILABLE = "分享链接不可用"


class Filters(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dataset_id: int | None = None
    version_id: int | None = None
    start: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    end: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    task_id: int | None = None
    group_by: Literal["scenario", "parameters"] = "scenario"


class ShareCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scope: Literal["task", "dashboard"] = "task"
    evaluation_id: int | None = None
    expires_hours: int = Field(default=24, ge=1, le=120)
    filters: Filters = Field(default_factory=Filters)

    @model_validator(mode="after")
    def target(self):
        if self.scope == "task" and self.evaluation_id is None:
            raise ValueError("按任务分享时必须提供 evaluation_id")
        return self


class ExportIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    format: Literal["png", "pdf"]
    filters: Filters = Field(default_factory=Filters)


def token_digest(token):
    return hashlib.sha256(token.encode("utf8")).hexdigest()


def state(link, at=None):
    at = at or now()
    if link.revoked_at is not None:
        return "revoked"
    if link.expires_at <= at:
        return "expired"
    return "active"


def share_dict(link):
    lifecycle = state(link)
    return {
        "id": link.id,
        "evaluation_id": link.evaluation_id,
        "scope": link.scope,
        "created_by": link.created_by,
        "created_at": link.created_at.isoformat(),
        "expires_at": link.expires_at.isoformat(),
        "revoked_at": link.revoked_at.isoformat() if link.revoked_at else None,
        "revoked_by": link.revoked_by,
        "state": lifecycle,
        "active": lifecycle == "active",
    }


def filters_dict(filters, task_id=None):
    return {
        "dataset_id": filters.dataset_id,
        "version_id": filters.version_id,
        "start": filters.start,
        "end": filters.end,
        "task_id": task_id if task_id is not None else filters.task_id,
        "group_by": filters.group_by,
    }


def dashboard_result(filters, user):
    return dashboard_data(
        dataset_id=filters.dataset_id,
        version_id=filters.version_id,
        start=filters.start,
        end=filters.end,
        user=user,
    )


def safe_version(task, frozen_version=None):
    frozen = frozen_version if frozen_version is not None else task.snapshot.get("frozen_version")
    frozen = frozen or {}
    version_id = frozen.get("id")
    return {
        "id": version_id,
        "label": f"版本 #{version_id}" if version_id is not None else "未归档快照",
        "digest": task.snapshot.get("dataset_version"),
    }


def safe_summary(task):
    summary = task.summary or {}
    metrics = {name: summary.get(name) for name in METRICS}
    score = (
        sum(metrics[name] for name in METRICS) / len(METRICS)
        if all(metrics[name] is not None for name in METRICS)
        else None
    )
    return {
        "task_id": task.id,
        "status": task.status,
        "created_at": task.created_at.isoformat(),
        "completed_at": task.completed_at.isoformat() if task.completed_at else None,
        "source": (task.snapshot.get("connection") or {}).get("mode", "unknown"),
        "dataset_version": safe_version(task),
        "metrics": metrics,
        "valid_counts": {
            "sample": summary.get("count", 0),
            "retrieval": summary.get("scored_count", 0),
            "judge": summary.get("judge_scored_count", 0),
        },
        "quality_score": score,
        "gate": {"status": gate_of(task).get("status", "inconclusive"),
                 "conclusion_allowed": gate_of(task).get("status") in ("pass", "fail")},
    }


def build_share_payload(body, user, published_at):
    expires_at = published_at + timedelta(hours=body.expires_hours)
    with Session() as db:
        if body.scope == "task":
            task = db.get(Evaluation, body.evaluation_id)
            if task is None:
                raise HTTPException(404, "评测任务不存在")
            if task.status not in ("completed", "completed_with_errors"):
                raise HTTPException(409, "只有已完成任务可以创建分享")
            summary = safe_summary(task)
            return {
                "schema_version": SHARE_SCHEMA,
                "scope": "task",
                "published_at": published_at.isoformat(),
                "expires_at": expires_at.isoformat(),
                "summary": summary,
                "scope_details": None,
            }, task.id

        dash = dashboard_result(body.filters, user)
        points = dash["points"]
        if not points:
            raise HTTPException(409, "当前筛选范围没有可分享的完整评测记录")
        allowed_ids = {point["task_id"] for point in points}
        selected_id = body.filters.task_id
        if selected_id is not None and selected_id not in allowed_ids:
            raise HTTPException(422, "所选任务不在当前看板筛选范围内")
        if selected_id is None:
            selected_id = points[-1]["task_id"]
        task = db.get(Evaluation, selected_id)
        if task is None:
            raise HTTPException(409, "所选任务快照不存在")
        return {
            "schema_version": SHARE_SCHEMA,
            "scope": "dashboard",
            "published_at": published_at.isoformat(),
            "expires_at": expires_at.isoformat(),
            "summary": safe_summary(task),
            "scope_details": {
                "filters": filters_dict(body.filters, selected_id),
                "task_count": len(points),
                "first_task_at": points[0]["created_at"],
                "last_task_at": points[-1]["created_at"],
            },
        }, selected_id


@router.post("/shares", status_code=201)
def share_create(body: ShareCreateIn, response: Response, user=Depends(EXECUTE)):
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    published_at = now()
    payload, evaluation_id = build_share_payload(body, user, published_at)
    token = secrets.token_urlsafe(32)
    with Session.begin() as db:
        link = ShareLink(
            evaluation_id=evaluation_id,
            scope=body.scope,
            token_hash=token_digest(token),
            created_by=user.username,
            created_at=published_at,
            expires_at=published_at + timedelta(hours=body.expires_hours),
            payload=payload,
        )
        db.add(link)
        db.flush()
        result = share_dict(link)
    audit(user.username, "share.create", f"{body.scope}:{evaluation_id}:hours={body.expires_hours}")
    # The plaintext token is deliberately returned only by this creation call.
    return {**result, "token": token, "url": f"/#share={token}"}


@router.get("/shares")
def share_list(evaluation_id: int | None = None, user=Depends(EXECUTE)):
    with Session() as db:
        query = select(ShareLink)
        if user.role != "admin":
            query = query.where(ShareLink.created_by == user.username)
        if evaluation_id is not None:
            query = query.where(ShareLink.evaluation_id == evaluation_id)
        return [share_dict(link) for link in db.scalars(query.order_by(ShareLink.id.desc()))]


@router.post("/shares/{id}/revoke")
def share_revoke(id: int, user=Depends(EXECUTE)):
    with Session.begin() as db:
        link = db.get(ShareLink, id)
        if link is None or (user.role != "admin" and link.created_by != user.username):
            raise HTTPException(404, "分享记录不存在")
        if link.revoked_at is None:
            link.revoked_at = now()
            link.revoked_by = user.username
        result = share_dict(link)
    audit(user.username, "share.revoke", f"{result['scope']}:{result['evaluation_id']}")
    return {"id": id, "state": result["state"], "revoked": True}


@router.get("/public/shares/{token}")
def share_public(token: str, response: Response):
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    response.headers["Referrer-Policy"] = "no-referrer"
    # Unknown, expired, revoked, and malformed links intentionally look the
    # same and never reveal whether the token or record once existed.
    if not token or len(token) > 256:
        raise HTTPException(404, UNAVAILABLE)
    with Session() as db:
        link = db.scalar(select(ShareLink).where(ShareLink.token_hash == token_digest(token)))
        if link is None or state(link) != "active" or not isinstance(link.payload, dict) or not link.payload:
            raise HTTPException(404, UNAVAILABLE)
        return dict(link.payload)


@router.post("/dashboard/export-snapshot")
def dashboard_export(body: ExportIn, response: Response, user=Depends(READ)):
    response.headers["Cache-Control"] = "no-store"
    dash = dashboard_result(body.filters, user)
    points = dash["points"]
    if not points:
        raise HTTPException(409, "当前筛选范围没有可导出的完整评测记录")
    allowed_ids = {point["task_id"] for point in points}
    selected_id = body.filters.task_id
    if selected_id is not None and selected_id not in allowed_ids:
        raise HTTPException(422, "所选任务不在当前导出筛选范围内")
    if selected_id is None:
        selected_id = points[-1]["task_id"]
    generated_at = now()
    result = {
        "schema_version": EXPORT_SCHEMA,
        "format": body.format,
        "generated_at": generated_at.isoformat(),
        "filters": filters_dict(body.filters, selected_id),
        "dashboard": dash,
        "selected_task_id": selected_id,
    }
    audit(
        user.username,
        "dashboard.export",
        json.dumps(
            {
                "format": body.format,
                "filters": result["filters"],
                "task_count": len(points),
                "first_task_id": points[0]["task_id"],
                "last_task_id": points[-1]["task_id"],
            },
            ensure_ascii=False,
            sort_keys=True,
        ),
    )
    return result


def ensure_schema(target_engine=engine):
    """Extend the existing share table without dropping older share records."""
    columns = {column["name"] for column in inspect(target_engine).get_columns("share_links")}
    additions = {
        "scope": "VARCHAR(20) NOT NULL DEFAULT 'task'",
        "revoked_by": "VARCHAR(80) NULL",
        "payload": "JSON NULL",
    }
    missing = [(name, ddl) for name, ddl in additions.items() if name not in columns]
    if missing:
        with target_engine.begin() as connection:
            for name, ddl in missing:
                connection.execute(text(f"ALTER TABLE share_links ADD COLUMN {name} {ddl}"))
