"""Load the user's fixed source corpus without manufacturing upstream chunk IDs."""
import json
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from sqlalchemy import select

from .db import Case, Dataset, Session, next_dataset_id
from .schemas import CaseIn
from .security import audit, roles

ROOT = Path(__file__).resolve().parents[1] / "corpora/guanglian-v1"
router = APIRouter(prefix="/api/corpora")


def manifest():
    return json.loads((ROOT / "manifest.json").read_text(encoding="utf8"))


def load(db):
    data = manifest()
    # Only reuse the named original draft, not a user's copied dataset.
    name = "广联智造 · files.rar 标准题集（待对齐）"
    existing = db.scalar(select(Dataset).where(Dataset.name == name))
    if existing:
        return {"dataset_id": existing.id, "created": False, "case_count": len(db.scalars(select(Case.id).where(Case.dataset_id == existing.id)).all())}
    ds = Dataset(id=next_dataset_id(db), name=name, kb_id="guanglian-pending", corpus_revision="guanglian-v1:" + data["archive_sha256"][:16],
                 description="依据用户 files.rar 的11份业务资料整理；64题、四场景。原文出处已定位，需第一组入库后绑定实际知识库与片段UUID；无预设问答结果或裁判分数。")
    db.add(ds)
    db.flush()
    rows = json.loads((ROOT / "cases.json").read_text(encoding="utf8"))
    for row in rows:
        db.add(Case(dataset_id=ds.id, payload=CaseIn.model_validate(row).model_dump()))
    return {"dataset_id": ds.id, "created": True, "case_count": len(rows)}


@router.get("/guanglian-v1")
def info(user=Depends(roles("admin", "engineer"))):
    return manifest()


@router.post("/guanglian-v1/load", status_code=201)
def load_corpus(user=Depends(roles("admin"))):
    with Session.begin() as db:
        result = load(db)
    audit(user.username, "corpus.load", "guanglian-v1:" + str(result["dataset_id"]))
    return result


@router.get("/guanglian-v1/download/{kind}")
def download(kind: str, user=Depends(roles("admin", "engineer"))):
    choices = {"ingestion": "knowledge-ingestion.zip", "cases-json": "cases.json", "cases-csv": "cases.csv", "mapping": "reference-mapping-template.csv"}
    if kind not in choices:
        raise HTTPException(404, "资料文件不存在")
    name = choices[kind]
    return FileResponse(ROOT / name, filename=name)
