import asyncio
import hashlib
import json
import os
from collections import Counter
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from starlette.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from . import adapter, runner, judge, gate, scheduler
from .release2 import freeze, version_dict, version_lock, router as release2_router
from .corpus import router as corpus_router
from .experiments import router as experiments_router
from .gate import router as gate_router, ensure_schema
from .archive import router as archive_router
from .r3_api import router as r3_router
from .r3_experiments import router as frozen_evaluation_router
from .release3 import router as release3_router, ensure_schema as ensure_share_schema
from .workspace import router as workspace_router
from .human_review import router as human_review_router
from .calibration import router as calibration_router
from .studio import router as studio_router, archives
from . import deployment
from .db import Audit, Base, Case, Dataset, DatasetVersion, Evaluation, Result, Session, Setting, User, engine, now, next_dataset_id
from .report import docx_report
from .schemas import CaseIn, ConfigIn, DatasetIn, Login, QueryIn, TaskIn, UserIn
from .security import CIPHER, audit, check_password, current_user, password_hash, roles, token_for

ROOT = Path(__file__).resolve().parents[1]
ADMIN = roles("admin")
EXECUTE = roles("admin", "engineer")
READ = roles("admin", "engineer", "business")


@asynccontextmanager
async def lifespan(app):
    deployment.validate_environment()
    Base.metadata.create_all(engine)
    from .db import CalibrationRun
    with Session.begin() as db:
        for diagnostic in db.scalars(select(CalibrationRun).where(CalibrationRun.status.in_(['queued','running']))):
            diagnostic.status='interrupted'
            diagnostic.completed_at=now()
    ensure_schema(engine)
    ensure_share_schema()
    with Session.begin() as db:
        for task in db.scalars(select(Evaluation).where(Evaluation.status.in_(["queued", "running"]))):
            task.status = "interrupted"
            task.completed_at = now()
            task.gate = gate.evaluate(task.snapshot or {}, task.summary or {}, task.status)
        if not db.scalar(select(User).limit(1)):
            password = os.getenv("BOOTSTRAP_ADMIN_PASSWORD", "")
            if len(password) >= 10:
                db.add(User(username=os.getenv("BOOTSTRAP_ADMIN_USERNAME", "admin"), password=password_hash(password), role="admin"))
            else:
                raise RuntimeError("首次启动需要 BOOTSTRAP_ADMIN_PASSWORD（至少 10 位）；本地请使用 python run.py 交互设置")
    scheduler.recover_after_restart()
    scheduler.start()
    try:
        yield
    finally:
        await scheduler.stop()


app = FastAPI(title="质量卫士 · 独立复核与评分可信度交付版", version="3.3.0", lifespan=lifespan)
if deployment.production():
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=[h.strip() for h in os.getenv('ALLOWED_HOSTS', '').split(',') if h.strip()])


@app.middleware('http')
async def deployment_headers(request: Request, call_next):
    if deployment.production() and request.url.path == '/api/auth/login':
        peer = request.client.host if request.client else 'unknown'
        if not deployment.login_limiter.allow(peer):
            return JSONResponse({'detail': '登录请求过多，请稍后重试'}, status_code=429, headers={'Retry-After': '60'})
    response = await call_next(request)
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['X-Frame-Options'] = 'DENY'
    response.headers['Referrer-Policy'] = 'no-referrer'
    if request.url.path.startswith('/api/'):
        response.headers['Cache-Control'] = 'no-store'
    return response

app.include_router(workspace_router)
app.include_router(human_review_router)
app.include_router(calibration_router)
app.include_router(studio_router)


def get_or_404(db, model, id):
    obj = db.get(model, id)
    if obj is None:
        raise HTTPException(404, "记录不存在")
    return obj


def defaults():
    data = ConfigIn().model_dump(exclude={"api_key"})
    return {**data, "api_key_encrypted": ""}


def connection():
    with Session() as db:
        setting = db.get(Setting, 1)
        return dict(setting.payload) if setting else defaults()


def safe_connection(config):
    return {k: v for k, v in config.items() if k != "api_key_encrypted"} | {"api_key_configured": bool(config.get("api_key_encrypted"))}


def dataset_dict(db, obj):
    cases = db.scalars(select(Case).where(Case.dataset_id == obj.id)).all()
    return {"id": obj.id, "name": obj.name, "kb_id": obj.kb_id, "description": obj.description,
            "corpus_revision": obj.corpus_revision, "updated_at": obj.updated_at.isoformat(),
            "case_count": len(cases), "scenarios": dict(Counter(c.payload["scenario"] for c in cases)),
            "pending_reference_count": sum(c.payload.get("reference_status") == "source_only" for c in cases),
            "source_corpus_id": next((c.payload.get("source_corpus_id") for c in cases if c.payload.get("source_corpus_id")), ""),
            "task_count": len(db.scalars(select(Evaluation.id).where(Evaluation.dataset_id == obj.id)).all())}


def case_dict(case):
    return {"id": case.id, **case.payload}


def task_dict(task):
    snap = {**task.snapshot, "connection": safe_connection(task.snapshot["connection"])}
    if "judge" in snap:
        snap["judge"] = judge.safe_config(snap["judge"])
    return {"id": task.id, "dataset_id": task.dataset_id, "created_by": task.created_by,
            "created_at": task.created_at.isoformat(), "completed_at": task.completed_at.isoformat() if task.completed_at else None,
            "status": task.status, "progress": task.progress, "total": len(snap["cases"]),
            "snapshot": snap, "summary": task.summary, "gate": gate.gate_of(task)}


@app.get("/api/health")
def health():
    return {"status": "ok", "release": 3, "version": "3.3.0", "database": engine.dialect.name,
            "release_policy": "human_review_required"}


@app.post("/api/auth/login")
def login(body: Login):
    with Session() as db:
        user = db.scalar(select(User).where(User.username == body.username))
        # Constant-cost dummy check for unknown usernames.
        stored = user.password if user else "pbkdf2_sha256$600000$00000000000000000000000000000000$" + "0" * 64
        valid = check_password(body.password, stored)
    if not user or not valid:
        audit(body.username, "login.failed")
        raise HTTPException(401, "账号或密码错误")
    audit(user.username, "login.success")
    return {"access_token": token_for(user), "token_type": "bearer", "user": {"username": user.username, "role": user.role}}


@app.get("/api/auth/me")
def me(user=Depends(current_user)):
    return {"username": user.username, "role": user.role}


@app.get("/api/users")
def users(user=Depends(ADMIN)):
    with Session() as db:
        return [{"id": u.id, "username": u.username, "role": u.role} for u in db.scalars(select(User))]


@app.post("/api/users", status_code=201)
def add_user(body: UserIn, user=Depends(ADMIN)):
    try:
        with Session.begin() as db:
            record = User(username=body.username, password=password_hash(body.password), role=body.role)
            db.add(record)
            db.flush()
            result = {"id": record.id, "username": record.username, "role": record.role}
    except IntegrityError:
        raise HTTPException(409, "用户名已存在")
    audit(user.username, "user.create", body.username + ":" + body.role)
    return result


@app.get("/api/config")
def config_get(user=Depends(EXECUTE)):
    return safe_connection(connection())


@app.put("/api/config")
def config_put(body: ConfigIn, user=Depends(ADMIN)):
    old = connection()
    secret = old.get("api_key_encrypted", "") if body.api_key is None else CIPHER.encrypt(body.api_key.encode()).decode() if body.api_key else ""
    config = {**body.model_dump(exclude={"api_key"}), "api_key_encrypted": secret}
    with Session.begin() as db:
        setting = db.get(Setting, 1)
        if setting:
            setting.payload = config
        else:
            db.add(Setting(id=1, payload=config))
    audit(user.username, "config.update", config["mode"])
    return safe_connection(config)


@app.post("/api/config/test")
async def config_test(body: QueryIn, user=Depends(EXECUTE)):
    config = connection()
    try:
        result = await asyncio.wait_for(adapter.query(config, body.model_dump()), timeout=config["timeout_seconds"])
        saved = {"ok": True, **result}
    except (ValueError, TimeoutError) as exc:
        saved = {"ok": False, "request": body.model_dump(), "error": "问答大脑请求超时" if isinstance(exc, TimeoutError) else str(exc)}
    with Session.begin() as db:
        row = db.get(Setting, 2)
        if row:
            row.payload = saved
        else:
            db.add(Setting(id=2, payload=saved))
    audit(user.username, "connection.test", "success" if saved["ok"] else "failed")
    if not saved["ok"] and config["mode"] == "http":
        return JSONResponse(saved, status_code=502)
    return saved


@app.get("/api/config/last-test")
def last_test(user=Depends(EXECUTE)):
    with Session() as db:
        row = db.get(Setting, 2)
        return row.payload if row else None


@app.get("/api/knowledge/bases")
async def knowledge_bases(user=Depends(ADMIN)):
    return await knowledge_request("/knowledge/bases")


async def knowledge_request(path):
    try:
        async with httpx.AsyncClient(timeout=15, trust_env=False) as client:
            r = await client.get(connection()["knowledge_base_url"] + path)
            r.raise_for_status()
            return r.json()
    except (httpx.HTTPError, ValueError):
        raise HTTPException(502, "知识中枢调用失败，请检查配置和服务状态")


@app.get("/api/knowledge/bases/{kb_id}/documents")
async def knowledge_documents(kb_id: str, user=Depends(ADMIN)):
    from uuid import UUID
    try:
        UUID(kb_id)
    except ValueError:
        raise HTTPException(422, "知识中枢知识库 ID 必须为 UUID，教学库别名不可用于此接口")
    return await knowledge_request(f"/knowledge/bases/{kb_id}/documents")


@app.get("/api/knowledge/documents/{document_id}/chunks")
async def knowledge_chunks(document_id: str, user=Depends(ADMIN)):
    from uuid import UUID
    try:
        UUID(document_id)
    except ValueError:
        raise HTTPException(422, "文档 ID 必须为 UUID")
    return await knowledge_request(f"/knowledge/documents/{document_id}/chunks?chunk_type=child")


@app.get("/api/datasets")
def datasets(include_archived: bool = False, user=Depends(EXECUTE)):
    with Session() as db:
        archived = archives(db)
        return [{**dataset_dict(db, x), 'archived': str(x.id) in archived}
                for x in db.scalars(select(Dataset).order_by(Dataset.id.desc()))
                if include_archived or str(x.id) not in archived]


@app.post("/api/datasets", status_code=201)
def dataset_add(body: DatasetIn, user=Depends(ADMIN)):
    try:
        with Session.begin() as db:
            obj = Dataset(**body.model_dump())
            # Older SQLite databases did not use AUTOINCREMENT. Avoid reusing
            # a deleted dataset ID still referenced by immutable versions/tasks.
            obj.id = next_dataset_id(db)
            db.add(obj)
            db.flush()
            result = dataset_dict(db, obj)
    except IntegrityError:
        raise HTTPException(409, "数据集名称已存在")
    audit(user.username, "dataset.create", str(result["id"]))
    return result


@app.put("/api/datasets/{id}")
def dataset_update(id: int, body: DatasetIn, user=Depends(ADMIN)):
    try:
        with Session.begin() as db:
            obj = get_or_404(db, Dataset, id)
            count = db.scalar(select(Case.id).where(Case.dataset_id == id).limit(1))
            existing_cases = db.scalars(select(Case).where(Case.dataset_id == id)).all()
            mapping_draft = existing_cases and all(c.payload.get("source_corpus_id") == "guanglian-v1" for c in existing_cases)
            if count and obj.kb_id != body.kb_id and not mapping_draft:
                raise HTTPException(409, "已有样例时不能更换绑定知识库，请新建数据集")
            for k, v in body.model_dump().items():
                setattr(obj, k, v)
            obj.updated_at = now()
            db.flush()
            result = dataset_dict(db, obj)
    except IntegrityError:
        raise HTTPException(409, "数据集名称已存在")
    audit(user.username, "dataset.update", str(id))
    return result


@app.delete("/api/datasets/{id}")
def dataset_delete(id: int, confirm: bool = False, user=Depends(ADMIN)):
    with Session.begin() as db:
        obj = get_or_404(db, Dataset, id)
        count = len(db.scalars(select(Evaluation.id).where(Evaluation.dataset_id == id)).all())
        if not confirm:
            raise HTTPException(409, f"请二次确认删除；关联 {count} 个评测任务，历史快照与报告将保留")
        db.execute(delete(Case).where(Case.dataset_id == id))
        db.delete(obj)
    audit(user.username, "dataset.delete", str(id))
    return {"deleted": True, "retained_tasks": count}


@app.get("/api/datasets/{id}/cases")
def cases(id: int, user=Depends(EXECUTE)):
    with Session() as db:
        get_or_404(db, Dataset, id)
        return [case_dict(c) for c in db.scalars(select(Case).where(Case.dataset_id == id).order_by(Case.id))]


@app.post("/api/datasets/{id}/cases", status_code=201)
def case_add(id: int, body: CaseIn, user=Depends(ADMIN)):
    with Session.begin() as db:
        ds = get_or_404(db, Dataset, id)
        obj = Case(dataset_id=id, payload=body.model_dump())
        db.add(obj)
        ds.updated_at = now()
        db.flush()
        result = case_dict(obj)
    audit(user.username, "case.create", str(result["id"]))
    return result


@app.put("/api/datasets/{id}/cases/{case_id}")
def case_update(id: int, case_id: int, body: CaseIn, user=Depends(ADMIN)):
    with Session.begin() as db:
        ds = get_or_404(db, Dataset, id)
        obj = get_or_404(db, Case, case_id)
        if obj.dataset_id != id:
            raise HTTPException(404, "样例不属于当前数据集")
        obj.payload = body.model_dump()
        ds.updated_at = now()
        result = case_dict(obj)
    audit(user.username, "case.update", str(case_id))
    return result


@app.delete("/api/datasets/{id}/cases/{case_id}")
def case_delete(id: int, case_id: int, user=Depends(ADMIN)):
    with Session.begin() as db:
        ds = get_or_404(db, Dataset, id)
        obj = get_or_404(db, Case, case_id)
        if obj.dataset_id != id:
            raise HTTPException(404, "样例不属于当前数据集")
        db.delete(obj)
        ds.updated_at = now()
    audit(user.username, "case.delete", str(case_id))
    return {"deleted": True}


@app.post("/api/demo/load")
def demo_load(user=Depends(ADMIN)):
    """Explicit development fixture loader, not Release 2 general bulk import."""
    if connection()["mode"] != "fixture":
        raise HTTPException(409, "仅离线回放模式可加载教学样例")
    gold = [json.loads(x) for x in (adapter.FIXTURES / "gold.jsonl").read_text(encoding="utf8").splitlines()]
    with Session.begin() as db:
        created = []
        for kb in sorted({x["kb_id"] for x in gold}):
            name = "第二组离线教学样例 · " + kb
            if db.scalar(select(Dataset.id).where(Dataset.name == name)):
                continue
            ds = Dataset(name=name, kb_id=kb, description="仅开发验证；local 检索、extract 摘录，不代表线上模型质量", corpus_revision="group2-handoff-v0.3-teaching")
            ds.id = next_dataset_id(db)
            db.add(ds)
            db.flush()
            for g in (x for x in gold if x["kb_id"] == kb):
                refused = g["expected_status"] == "refused"
                case = CaseIn(external_id=g["id"], question=g["question"], ground_truth=g["ground_truth"],
                              references=g["references"], reference_chunk_ids=g["reference_chunk_ids"],
                              scenario="refusal" if refused else "positive", expected_refusal=refused)
                db.add(Case(dataset_id=ds.id, payload=case.model_dump()))
            created.append(ds.id)
    audit(user.username, "demo.load", json.dumps(created))
    return {"created_dataset_ids": created, "warning": "教学数据仅用于开发验证，未覆盖全部复杂场景"}


@app.post("/api/evaluations", status_code=202)
def task_add(body: TaskIn, user=Depends(EXECUTE)):
    from .r3_experiments import create_evaluation
    return create_evaluation(body, user.username, connection(), judge.config())


@app.get("/api/evaluations")
def tasks(include_archived: bool = False, user=Depends(READ)):
    with Session() as db:
        from .studio import task_archives
        hidden = task_archives(db)
        return [{**task_dict(t), 'archived': str(t.id) in hidden} for t in db.scalars(select(Evaluation).order_by(Evaluation.id.desc()))
                if include_archived or str(t.id) not in hidden]


@app.get("/api/evaluations/{id}")
def task_get(id: int, user=Depends(READ)):
    with Session() as db:
        return task_dict(get_or_404(db, Evaluation, id))


def report_data(id, include_review=True):
    with Session() as db:
        task = get_or_404(db, Evaluation, id)
        result = task_dict(task)
        result["results"] = [{**r.payload, "result_id": r.id} for r in db.scalars(select(Result).where(Result.evaluation_id == id).order_by(Result.case_id))]
        from .human_review import state as review_state
        if include_review:
            result['human_review'] = review_state(db, task)
    return result


@app.get("/api/evaluations/{id}/results")
def results(id: int, user=Depends(READ)):
    return report_data(id, include_review=False)["results"]


@app.get("/api/evaluations/{id}/report")
def report_get(id: int, format: str = Query("json", pattern="^(json|docx)$"), user=Depends(READ)):
    data = report_data(id)
    if data["status"] not in ("completed", "completed_with_errors"):
        raise HTTPException(409, "任务尚未完成，不能导出正式报告")
    audit(user.username, "report.export", f"{id}:{format}")
    audit(user.username, "archive.export", f"{id}:{format}:{data['gate']['status']}")
    if format == "docx":
        return Response(docx_report(data), media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document", headers={"Content-Disposition": f'attachment; filename="quality-report-{id}.docx"'})
    return Response(json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2), media_type="application/json", headers={"Content-Disposition": f'attachment; filename="quality-report-{id}.json"'})


@app.get("/api/audit")
def audit_list(user=Depends(ADMIN)):
    with Session() as db:
        return [{"id": r.id, "actor": r.actor, "action": r.action, "detail": r.detail, "created_at": r.created_at.isoformat()} for r in db.scalars(select(Audit).order_by(Audit.id.desc()).limit(200))]


app.include_router(release2_router)
app.include_router(corpus_router)
app.include_router(r3_router)
app.include_router(experiments_router)
app.include_router(gate_router)
app.include_router(archive_router)
app.include_router(frozen_evaluation_router)
app.include_router(release3_router)

STATIC = ROOT / "frontend" / "dist"
if STATIC.exists():
    app.mount("/", StaticFiles(directory=STATIC, html=True), name="frontend")
