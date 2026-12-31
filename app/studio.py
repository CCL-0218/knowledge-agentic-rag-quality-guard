"""Reversible curation. Historical evaluations and frozen versions remain intact."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .db import Audit, Dataset, Evaluation, Session, Setting, now
from .security import roles

router = APIRouter(prefix='/api/studio', tags=['工作区整理'])


def archives(db):
    row = db.get(Setting, 6)
    return dict(row.payload.get('datasets', {})) if row else {}


def task_archives(db):
    row = db.get(Setting, 6)
    return dict(row.payload.get('tasks', {})) if row else {}


class ArchiveIn(BaseModel):
    archived: bool


@router.put('/datasets/{dataset_id}/archive')
def archive_dataset(dataset_id: int, body: ArchiveIn, user=Depends(roles('admin'))):
    with Session.begin() as db:
        if not db.get(Dataset, dataset_id):
            raise HTTPException(404, '题集不存在')
        values = archives(db)
        if body.archived:
            values[str(dataset_id)] = {'actor': user.username, 'at': now().isoformat()}
        else:
            values.pop(str(dataset_id), None)
        row = db.get(Setting, 6)
        if row:
            row.payload = {**row.payload, 'datasets': values}
        else:
            db.add(Setting(id=6, payload={'datasets': values}))
        db.add(Audit(actor=user.username, action='dataset.archive' if body.archived else 'dataset.restore', detail=str(dataset_id)))
    return {'dataset_id': dataset_id, 'archived': body.archived}


@router.put('/tasks/{task_id}/archive')
def archive_task(task_id: int, body: ArchiveIn, user=Depends(roles('admin'))):
    with Session.begin() as db:
        task = db.get(Evaluation, task_id)
        if not task:
            raise HTTPException(404, '任务不存在')
        if task.status in ('queued', 'running'):
            raise HTTPException(409, '运行中的任务不能归档')
        values = task_archives(db)
        if body.archived:
            values[str(task_id)] = {'actor': user.username, 'at': now().isoformat()}
        else:
            values.pop(str(task_id), None)
        row = db.get(Setting, 6)
        if row:
            row.payload = {**row.payload, 'tasks': values}
        else:
            db.add(Setting(id=6, payload={'tasks': values}))
        db.add(Audit(actor=user.username, action='task.archive' if body.archived else 'task.restore', detail=str(task_id)))
    return {'task_id': task_id, 'archived': body.archived}
