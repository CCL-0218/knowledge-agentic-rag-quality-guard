import copy
import hashlib
import json
import threading
from collections import Counter
from datetime import datetime, time

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from . import judge, runner, transfers
from .db import Annotation, Case, Dataset, DatasetVersion, Evaluation, Result, Session, Setting, now, next_dataset_id
from .gate import gate_of
from .metrics import FAULTS, bad_reasons
from .schemas import AnnotationIn, CaseIn, CopyVersionIn, FreezeIn, ImportIn, JudgeConfigIn, RetryIn
from .security import CIPHER, audit, roles

router = APIRouter(prefix="/api")
ADMIN = roles("admin")
EXECUTE = roles("admin", "engineer")
READ = roles("admin", "engineer", "business")
version_lock = threading.RLock()


@router.post("/demo/release2", status_code=201)
def teaching_examples(user=Depends(ADMIN)):
    from .adapter import FIXTURES
    with Session.begin() as db:
        config = db.get(Setting, 1)
        if config and config.payload.get("mode") != "fixture":
            raise HTTPException(409, "请先切换至教学回放模式")
        name = "R2 多场景教学验证"
        existing = db.scalar(select(Dataset).where(Dataset.name == name))
        if existing:
            return {"dataset_id": existing.id, "created": False}
        obj = Dataset(name=name, kb_id="r2-demo", corpus_revision="r2-authored-corpus-v1", description="原创教学示例，包含故意的漏答、误答和超时；不代表真实系统质量。")
        obj.id = next_dataset_id(db)
        db.add(obj)
        db.flush()
        rows = json.loads((FIXTURES / "release2-cases.json").read_text(encoding="utf8"))
        for row in rows:
            db.add(Case(dataset_id=obj.id, payload=CaseIn.model_validate(row).model_dump()))
        id = obj.id
    audit(user.username, "demo.release2", str(id))
    return {"dataset_id": id, "created": True}


def require(db, model, id):
    obj = db.get(model, id)
    if obj is None:
        raise HTTPException(404, "记录不存在")
    return obj


def freeze(db, dataset, actor, label="", reuse=False):
    db.execute(select(Dataset).where(Dataset.id == dataset.id).with_for_update())
    cases = [{"id": c.id, **c.payload} for c in db.scalars(select(Case).where(Case.dataset_id == dataset.id).order_by(Case.id))]
    if not cases:
        raise HTTPException(422, "空数据集不能冻结")
    payload = {"dataset": {"id": dataset.id, "name": dataset.name, "kb_id": dataset.kb_id, "description": dataset.description,
                           "corpus_revision": dataset.corpus_revision}, "cases": cases}
    digest = hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    versions = db.scalars(select(DatasetVersion).where(DatasetVersion.dataset_id == dataset.id).order_by(DatasetVersion.number.desc())).all()
    if reuse:
        existing = next((v for v in versions if v.digest == digest), None)
        if existing:
            return existing
    number = versions[0].number + 1 if versions else 1
    obj = DatasetVersion(dataset_id=dataset.id, number=number, label=label or f"v{number}", digest=digest, created_by=actor, payload=payload)
    db.add(obj)
    db.flush()
    return obj


def version_dict(obj, details=False):
    counts = dict(Counter(c["scenario"] for c in obj.payload["cases"]))
    result = {"id": obj.id, "dataset_id": obj.dataset_id, "number": obj.number, "label": obj.label, "digest": obj.digest,
              "created_by": obj.created_by, "created_at": obj.created_at.isoformat(), "frozen": True,
              "case_count": len(obj.payload["cases"]), "scenarios": counts,
              "scenario_shares": {s: n / len(obj.payload["cases"]) for s, n in counts.items()}}
    if details:
        result["snapshot"] = obj.payload
    return result


@router.post("/datasets/{id}/versions", status_code=201)
def freeze_dataset(id: int, body: FreezeIn, user=Depends(ADMIN)):
    with version_lock, Session.begin() as db:
        result = version_dict(freeze(db, require(db, Dataset, id), user.username, body.label), True)
    audit(user.username, "dataset.freeze", str(result["id"]))
    return result


@router.get("/datasets/{id}/versions")
def versions(id: int, user=Depends(EXECUTE)):
    with Session() as db:
        return [version_dict(v) for v in db.scalars(select(DatasetVersion).where(DatasetVersion.dataset_id == id).order_by(DatasetVersion.number.desc()))]


@router.get("/versions/{id}")
def version_get(id: int, user=Depends(EXECUTE)):
    with Session() as db:
        return version_dict(require(db, DatasetVersion, id), True)


@router.post("/versions/{id}/copy", status_code=201)
def version_copy(id: int, body: CopyVersionIn, user=Depends(ADMIN)):
    try:
        with Session.begin() as db:
            version = require(db, DatasetVersion, id)
            source = version.payload["dataset"]
            ds = Dataset(name=body.name, kb_id=source["kb_id"], corpus_revision=source["corpus_revision"], description=source["description"] + f"\n复制自冻结版本 #{id}（{version.label}）")
            ds.id = next_dataset_id(db)
            db.add(ds)
            db.flush()
            for c in version.payload["cases"]:
                db.add(Case(dataset_id=ds.id, payload={k: v for k, v in c.items() if k != "id"}))
            result = {"dataset_id": ds.id, "source_version_id": id}
    except IntegrityError:
        raise HTTPException(409, "数据集名称已存在")
    audit(user.username, "version.copy", str(id))
    return result


@router.get("/cases/template")
def template(format: str = Query("json", pattern="^(csv|json)$"), user=Depends(EXECUTE)):
    rows = [CaseIn(question="教学问题：申请需要提前几天？", ground_truth="教学制度规定提前三天。", references=[{"doc_id": "demo-policy", "chunk_id": "demo-policy-1"}]).model_dump()]
    content, media = transfers.export_content(rows, format)
    return Response(content, media_type=media, headers={"Content-Disposition": f'attachment; filename="case-template.{format}"'})


@router.post("/datasets/{id}/import")
def import_cases(id: int, body: ImportIn, user=Depends(ADMIN)):
    valid, errors = transfers.parse_content(body.content, body.format)
    inserted = []
    with Session.begin() as db:
        ds = require(db, Dataset, id)
        existing = db.scalars(select(Case).where(Case.dataset_id == id)).all()
        ids = {c.payload.get("external_id") for c in existing if c.payload.get("external_id")}
        signatures = {(c.payload["question"], c.payload.get("previous_question", "")) for c in existing}
        for line, case in valid:
            sig = case["question"], case["previous_question"]
            if (case["external_id"] and case["external_id"] in ids) or sig in signatures:
                errors.append({"row": line, "error": "编号或问题与前一问组合重复，未覆盖原样例"})
                continue
            obj = Case(dataset_id=id, payload=case)
            db.add(obj)
            db.flush()
            inserted.append(obj.id)
            if case["external_id"]:
                ids.add(case["external_id"])
            signatures.add(sig)
        if inserted:
            ds.updated_at = now()
    audit(user.username, "cases.import", f"dataset={id};success={len(inserted)};failed={len(errors)}")
    return {"success_count": len(inserted), "failed_count": len(errors), "inserted_ids": inserted, "errors": sorted(errors, key=lambda x: x["row"])}


@router.get("/datasets/{id}/export")
def export_cases(id: int, format: str = Query("json", pattern="^(csv|json)$"), scenario: str | None = Query(None, pattern="^(positive|multihop|refusal|coreference)$"), version_id: int | None = None, user=Depends(EXECUTE)):
    with Session() as db:
        if version_id:
            version = require(db, DatasetVersion, version_id)
            if version.dataset_id != id:
                raise HTTPException(422, "版本不属于当前数据集")
            cases = version.payload["cases"]
        else:
            require(db, Dataset, id)
            cases = [c.payload for c in db.scalars(select(Case).where(Case.dataset_id == id).order_by(Case.id))]
    cases = [c for c in cases if not scenario or c["scenario"] == scenario]
    content, media = transfers.export_content(cases, format)
    audit(user.username, "cases.export", str(id))
    return Response(content, media_type=media, headers={"Content-Disposition": f'attachment; filename="dataset-{id}.{format}"'})


@router.get("/judge/config")
def judge_get(user=Depends(EXECUTE)):
    return judge.safe_config(judge.config()) | {"templates": [{"id": k, "text": v} for k, v in judge.PROMPTS.items()]}


@router.put("/judge/config")
def judge_put(body: JudgeConfigIn, user=Depends(ADMIN)):
    old = judge.config()
    encrypted = old.get("api_key_encrypted", "") if body.api_key is None else CIPHER.encrypt(body.api_key.encode()).decode() if body.api_key else ""
    config = body.model_dump(exclude={"api_key"}) | {"api_key_encrypted": encrypted}
    with Session.begin() as db:
        row = db.get(Setting, 3)
        if row:
            row.payload = config
        else:
            db.add(Setting(id=3, payload=config))
    audit(user.username, "judge.config", body.model + ":" + body.prompt_version)
    return judge.safe_config(config)


@router.post("/evaluations/{id}/retry", status_code=202)
def retry(id: int, body: RetryIn, user=Depends(EXECUTE)):
    with Session.begin() as db:
        parent = require(db, Evaluation, id)
        if parent.status in ("queued", "running"):
            raise HTTPException(409, "原任务仍在运行")
        rows = db.scalars(select(Result).where(Result.evaluation_id == id).order_by(Result.case_id)).all()
        eligible = [r for r in rows if r.payload["response"]["status"] in FAULTS] if body.kind == "query" else [r for r in rows if r.payload["metrics"].get("judge_status") == "unknown"]
        if body.result_ids:
            if not set(body.result_ids).issubset({r.id for r in eligible}):
                raise HTTPException(422, "只能选择本任务中相应类型的失败结果")
            eligible = [r for r in eligible if r.id in body.result_ids]
        if not eligible:
            raise HTTPException(422, "没有可重试的失败样例")
        snap = copy.deepcopy(parent.snapshot)
        if body.kind == "judge" and not snap.get("judge", {}).get("enabled"):
            raise HTTPException(409, "原任务未启用裁判，请新建启用裁判的评测任务")
        snap["release"] = 2
        snap["cases"] = [r.payload["case"] for r in eligible]
        snap["retry"] = {"kind": body.kind, "parent_task_id": id, "root_task_id": snap.get("retry", {}).get("root_task_id", id), "source_result_ids": [r.id for r in eligible], "scope": "failed_subset_only"}
        if body.kind == "judge":
            snap["retry_records"] = {str(r.case_id): r.payload for r in eligible}
        else:
            snap.pop("retry_records", None)
        child = Evaluation(dataset_id=parent.dataset_id, created_by=user.username, snapshot=snap)
        db.add(child)
        db.flush()
        task_id = child.id
    audit(user.username, "evaluation.retry", f"parent={id};child={task_id};kind={body.kind}")
    runner.schedule(task_id)
    return {"task_id": task_id, "parent_task_id": id, "sample_count": len(eligible), "status": "queued"}


@router.get("/evaluations/{id}/bad-cases")
def bad_cases(id: int, scenario: str | None = Query(None, pattern="^(positive|multihop|refusal|coreference)$"), metric: str = Query("any", pattern="^(any|recall|precision|faithfulness|relevancy)$"), threshold: float = Query(.8, ge=0, le=1), category: str | None = None, user=Depends(READ)):
    with Session() as db:
        require(db, Evaluation, id)
        annotations = {a.result_id: a for a in db.scalars(select(Annotation).where(Annotation.evaluation_id == id))}
        output = []
        for row in db.scalars(select(Result).where(Result.evaluation_id == id).order_by(Result.case_id)):
            record = row.payload
            if scenario and record["case"]["scenario"] != scenario:
                continue
            reasons = bad_reasons(record, threshold)
            if not reasons:
                continue
            if metric != "any" and (record["metrics"].get(metric) is None or record["metrics"][metric] >= threshold):
                continue
            a = annotations.get(row.id)
            annotation = {"category": a.category, "note": a.note, "actor": a.actor, "updated_at": a.updated_at.isoformat()} if a else None
            if category and (annotation or {}).get("category", "unclassified") != category:
                continue
            output.append({**record, "result_id": row.id, "reasons": reasons, "annotation": annotation})
        return output


@router.put("/evaluations/{id}/results/{result_id}/annotation")
def annotate(id: int, result_id: int, body: AnnotationIn, user=Depends(EXECUTE)):
    with Session.begin() as db:
        row = require(db, Result, result_id)
        if row.evaluation_id != id:
            raise HTTPException(404, "结果不属于当前任务")
        annotation = db.scalar(select(Annotation).where(Annotation.result_id == result_id))
        if annotation:
            annotation.category, annotation.note, annotation.actor, annotation.updated_at = body.category, body.note, user.username, now()
        else:
            db.add(Annotation(evaluation_id=id, result_id=result_id, category=body.category, note=body.note, actor=user.username))
    audit(user.username, "badcase.annotate", f"{id}:{result_id}:{body.category}")
    return {"saved": True}


@router.get("/dashboard")
def dashboard(dataset_id: int | None = None, version_id: int | None = None, start: str | None = None, end: str | None = None, user=Depends(READ)):
    try:
        start_dt = datetime.combine(datetime.strptime(start, "%Y-%m-%d").date(), time.min) if start else None
        end_dt = datetime.combine(datetime.strptime(end, "%Y-%m-%d").date(), time.max) if end else None
    except ValueError:
        raise HTTPException(422, "日期格式应为 YYYY-MM-DD")
    if start_dt and end_dt and start_dt > end_dt:
        raise HTTPException(422, "开始日期不能晚于结束日期")
    with Session() as db:
        query = select(Evaluation).where(Evaluation.status.in_(["completed", "completed_with_errors"]))
        from .studio import task_archives
        hidden = task_archives(db)
        if hidden:
            query = query.where(Evaluation.id.not_in([int(key) for key in hidden]))
        if dataset_id:
            query = query.where(Evaluation.dataset_id == dataset_id)
        if start_dt:
            query = query.where(Evaluation.created_at >= start_dt)
        if end_dt:
            query = query.where(Evaluation.created_at <= end_dt)
        tasks = db.scalars(query.order_by(Evaluation.created_at, Evaluation.id)).all()
    # Retry subsets must not masquerade as improvements on the full dataset.
    tasks = [t for t in tasks if not t.snapshot.get("retry") and (not version_id or t.snapshot.get("frozen_version", {}).get("id") == version_id)]
    metrics = ("recall", "precision", "faithfulness", "relevancy")
    def point(t):
        return {"task_id": t.id, "created_at": t.created_at.isoformat(), "dataset_id": t.dataset_id,
                "dataset_name": t.snapshot["dataset"]["name"], "dataset_version": t.snapshot["dataset_version"],
                "version": t.snapshot.get("frozen_version"), "parameters": t.snapshot["parameters"],
                "judge_identity": judge.safe_config(t.snapshot.get("judge", {})),
                "source": t.snapshot["connection"]["mode"], "summary": t.summary,
                "quality_score": sum(t.summary[m] for m in metrics) / 4 if all(t.summary.get(m) is not None for m in metrics) else None,
                "gate_status": gate_of(t)["status"], "gate": gate_of(t)}
    points = [point(t) for t in tasks]
    return {"points": points, "latest": points[-1] if points else None,
            "note": "趋势按任务展示；比较需固定数据版本、参数和裁判。重试子集不进入趋势；缺失分数保留 null。R2 不判上线门禁。"}
