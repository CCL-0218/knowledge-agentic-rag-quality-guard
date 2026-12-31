"""Run frozen diagnostic references against the real judge and capture honest replay."""
import asyncio,json,sys
from pathlib import Path
from datetime import datetime,timezone
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app.db import Base,Session,CalibrationRun,engine
from app import calibration,judge

data,digest=calibration.suite()
cfg=judge.snapshot(judge.config())
if '--probe' in sys.argv:
    case=data['cases'][0]
    grade=asyncio.run(judge.score(cfg,{'question':case['question'],'ground_truth':''},{'status':'answered','answer':case['answer'],
        'attempts':[{'contexts':[{'text':t} for t in case['contexts']]}]}))
    print(json.dumps({'status':grade['status'],'error':grade.get('error'),'model':cfg['model']}))
    raise SystemExit(0 if grade['status']=='scored' else 3)
Base.metadata.create_all(engine)
with Session.begin() as db:
    run=CalibrationRun(name='交付验收 · 六类24例真实裁判诊断',suite_id=data['id'],suite_digest=digest,mode='live',created_by='AI-Codex',
        snapshot={'suite':data,'suite_digest':digest,'judge':cfg},payload={})
    db.add(run);db.flush();rid=run.id
print(json.dumps({'run_id':rid,'suite_digest':digest}),flush=True)
calibration.execute(rid)
with Session() as db:
    run=db.get(CalibrationRun,rid)
    out=calibration.present(run,True)
    folder=Path(__file__).resolve().parents[1]/'data/exports/3.3-交付验收'
    folder.mkdir(parents=True,exist_ok=True)
    (folder/f'真实校准诊断-{rid}.json').write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding='utf8')
    items=out['items']
    connection_errors=[r for r in items if r['judge'].get('error') in {'judge_connection_error','judge_timeout','judge_http_429','judge_http_500','judge_http_503'}]
    if len(items)==24 and not connection_errors:
        recording={'suite_digest':digest,'captured_at':datetime.now(timezone.utc).isoformat(),'live_run_id':rid,
            'source':'actual live judge outputs; replay is not a new cloud evaluation','not_human_gold':True,
            'judge_identity':{k:cfg.get(k) for k in ('model','provider_revision','prompt_version','prompt_sha256','temperature')},
            'grades':{i['id']:i['judge'] for i in items}}
        target=Path(__file__).resolve().parents[1]/'fixtures/calibration/recorded-delivery-v1.json'
        target.write_text(json.dumps(recording,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps({'run_id':rid,'status':run.status,'summary':out['summary'],'replay_saved':len(items)==24 and not connection_errors},ensure_ascii=True))
