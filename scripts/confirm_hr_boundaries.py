"""Apply the project owner's explicit boundary clarification; retain originals."""
import sys,json,hashlib
from pathlib import Path
from datetime import datetime,timezone
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from sqlalchemy import select
from app.db import Session,User
from app.security import token_for
import httpx

root=Path(__file__).resolve().parents[1]
upstream=root.parent/'group2/brain-of-ask-and-answer/brain-of-ask-and-answer'
target=upstream/'data/chunks.json'
original=target if target.exists() else upstream/'mock/chunks.json'
raw=original.read_bytes()
chunks=json.loads(raw)
row=next(c for c in chunks if c['kb_id']=='hr' and c['chunk_id']=='hr-18')
before=row['text']
row['text']='审批权限：\n\n请假 0.5 天至 1 天（含 1 天）         直属主管审批\n请假超过 1 天至 3 天（含 3 天）        部门负责人审批\n请假超过 3 天至 10 天（含 10 天）       分管副总审批\n请假超过 10 天             总经理审批\n产假、工伤假               部门负责人审批后报人力资源部备案'
out=root/'data/exports/HR原文验收题集-v2'
out.mkdir(parents=True,exist_ok=True)
(out/'修改前语料.json').write_bytes(raw)
new=json.dumps(chunks,ensure_ascii=False,indent=2).encode('utf8')
target.parent.mkdir(exist_ok=True)
target.write_bytes(new)
digest=hashlib.sha256(new).hexdigest()
record={'scope':'本机HR教学样例审批档位解释；不代表第二组生产制度发布','confirmation':'确认按上述连续档位，保留本次口径确认记录',
    'source':'项目负责人在当前聊天明确确认','recorded_at':datetime.now(timezone.utc).isoformat(),
    'before':before,'after':row['text'],'source_sha256_before':hashlib.sha256(raw).hexdigest(),'source_sha256_after':digest}
(out/'项目负责人-审批边界确认.json').write_text(json.dumps(record,ensure_ascii=False,indent=2),encoding='utf8')
with Session() as db: token=token_for(db.scalar(select(User).where(User.role=='admin')))
with httpx.Client(base_url='http://127.0.0.1:8020',headers={'Authorization':'Bearer '+token},trust_env=False,timeout=60) as c:
    cases=c.get('/api/datasets/6/cases').raise_for_status().json()
    before_digest=hashlib.sha256(json.dumps([{k:r[k] for k in ['external_id','question','ground_truth','references','scenario']} for r in cases],sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    for case in cases:
        if any(r['chunk_id']=='hr-18' for r in case['references']):
            cid=case.pop('id')
            case['evidence_preview']=[row if x['chunk_id']=='hr-18' else x for x in case['evidence_preview']]
            case['rationale']+=' 审批边界经项目负责人在聊天确认，按连续不重叠档位解释，确认记录见HR原文验收题集-v2。'
            c.put(f'/api/datasets/6/cases/{cid}',json=case).raise_for_status()
    d=next(x for x in c.get('/api/datasets').json() if x['id']==6)
    body={k:d[k] for k in ['name','kb_id','description','corpus_revision']}
    body['corpus_revision']='hr-local-boundary-confirmed-sha256:'+digest
    body['description']+=' v2仅按负责人确认澄清审批区间，保留全部52题和参考答案。'
    c.put('/api/datasets/6',json=body).raise_for_status()
    after=c.get('/api/datasets/6/cases').raise_for_status().json()
    after_digest=hashlib.sha256(json.dumps([{k:r[k] for k in ['external_id','question','ground_truth','references','scenario']} for r in after],sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    assert before_digest==after_digest
    v=c.post('/api/datasets/6/versions',json={'label':'v2-项目负责人确认审批边界-保留全部52题'}).raise_for_status().json()
    (out/'cases.json').write_text(json.dumps(after,ensure_ascii=False,indent=2),encoding='utf8')
    (out/'确认与冻结回执.json').write_text(json.dumps({'version_id':v['id'],'case_count':len(after),'questions_answers_refs_sha256':after_digest,'source_revision':body['corpus_revision']},ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps({'version_id':v['id'],'case_count':len(after),'all_questions_answers_and_references_unchanged':True}))
