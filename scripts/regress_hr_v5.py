"""Run the unchanged frozen HR acceptance set against actual local services."""
import sys,json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from sqlalchemy import select
import httpx
from app.db import Session,User,Evaluation,DatasetVersion,Dataset
from app.security import token_for
from app.schemas import JudgeConfigIn
from app import judge

with Session() as db:
    token=token_for(db.scalar(select(User).where(User.role=='admin')))
    previous=db.get(Evaluation,5)
    version=db.scalar(select(DatasetVersion).where(DatasetVersion.dataset_id==6).order_by(DatasetVersion.id.desc())).id
    revision=db.get(Dataset,6).corpus_revision
with httpx.Client(base_url='http://127.0.0.1:8020',headers={'Authorization':'Bearer '+token},trust_env=False,timeout=150) as c:
    def post(path,body):
        return c.post(path,json=body).raise_for_status().json()
    cfg=JudgeConfigIn(**{k:v for k,v in judge.config().items() if k in JudgeConfigIn.model_fields})
    cfg.prompt_version='quality-judge-evidence-v5'
    c.put('/api/judge/config',json=cfg.model_dump()).raise_for_status()
    diag=post('/api/judge/test',{'mode':'protocol'})
    assert diag['ok'],diag
    if '--live-test' in sys.argv:
        diag=post('/api/judge/test',{'mode':'live'})
        assert diag['ok'],diag
    task=post('/api/evaluations',{'dataset_id':6,'version_id':version,'top_k':5,'rerank_enabled':True,
        'brain_version':'group2-v1.2.0-local-extract-facet-fix3','index_revision':revision,
        'judge_enabled':True,'acknowledge_fixture':False})
    print(json.dumps(task))
