"""Install portable, explicitly historical evidence; never copies credentials."""
import copy,json,sys
from pathlib import Path
from datetime import datetime
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from sqlalchemy import select
from app.db import Base,Case,Dataset,Evaluation,Result,Audit,Session,Setting,engine,now
from app.schemas import CaseIn
from app.release2 import freeze,version_dict
from app.human_review import digest
from app import calibration

ROOT=Path(__file__).resolve().parents[1]

def install():
    source=ROOT/'fixtures/delivery-demo/recorded-task.json'
    if not source.exists():return {'installed':False,'reason':'交付演示资料尚未生成'}
    report=json.loads(source.read_text(encoding='utf8'))
    with Session.begin() as db:
        if db.get(Setting,33):return {'installed':False,'reason':'已安装，保留现有复核记录'}
        ds=Dataset(name='[历史实测] HR52题 · 独立复核演示',kb_id='hr',description='交付包历史真实HTTP与千问裁判记录；不是本机新运行。AI审核独立标记，未导入人类批准。',corpus_revision=report['snapshot']['dataset']['corpus_revision'])
        db.add(ds);db.flush()
        mapping={}
        for item in report['results']:
            payload={k:v for k,v in item['case'].items() if k in CaseIn.model_fields}
            row=Case(dataset_id=ds.id,payload=payload);db.add(row);db.flush();mapping[item['case']['id']]=row.id
        version=freeze(db,ds,'delivery-import','交付历史实测固定版本')
        snapshot=copy.deepcopy(report['snapshot'])
        snapshot.update(dataset=version.payload['dataset'],cases=version.payload['cases'],dataset_version=version.digest,
            frozen_version=version_dict(version),recorded_demo=True,
            provenance={'type':'historical-live-results','original_task_id':report['id'],'new_cloud_calls':False})
        task=Evaluation(dataset_id=ds.id,created_by='delivery-import',status=report['status'],progress=len(report['results']),
            snapshot=snapshot,summary=report['summary'],gate=report['gate'],completed_at=now())
        db.add(task);db.flush()
        refs={i['external_id']:i for i in version.payload['cases']}
        audit_file=ROOT/'fixtures/delivery-demo/ai-reviews.json'
        ai={i['external_id']:i for i in json.loads(audit_file.read_text(encoding='utf8'))} if audit_file.exists() else {}
        for item in report['results']:
            payload=copy.deepcopy(item);payload.pop('result_id',None)
            payload['case']=refs[item['case']['external_id']]
            result=Result(evaluation_id=task.id,case_id=mapping[item['case']['id']],payload=payload)
            db.add(result);db.flush()
            review=ai.get(item['case']['external_id'])
            if review:
                details={k:review[k] for k in ('decision','faithfulness','relevancy','reason','review_method')}
                details.update(task_id=task.id,result_id=result.id,fingerprint=digest(task,result),reviewer_kind='ai',
                    imported_historical_review=True,original_reviewed_at=review['reviewed_at'])
                db.add(Audit(actor='delivery-import / AI-Codex',action='result.ai_review',detail=json.dumps(details,ensure_ascii=False)))
        db.add(Setting(id=33,payload={'dataset_id':ds.id,'task_id':task.id,'notice':'历史演示记录；未包含凭证，未导入人工批准。'}))
        result={'installed':True,'dataset_id':ds.id,'task_id':task.id,'ai_reviews':len(ai)}
    # An offline replay lives only in the diagnostic table, never business tasks.
    data,suite_digest=calibration.suite()
    recording=ROOT/'fixtures/calibration/recorded-delivery-v1.json'
    if recording.exists():
        from app.db import CalibrationRun
        capture=json.loads(recording.read_text(encoding='utf8'))
        with Session.begin() as db:
            run=CalibrationRun(name='交付演示 · 历史真实诊断回放',suite_id=data['id'],suite_digest=suite_digest,mode='recorded',created_by='delivery-import',
                snapshot={'suite':data,'suite_digest':suite_digest,'judge':capture['judge_identity']},payload={})
            db.add(run);db.flush();rid=run.id
        calibration.execute(rid)
    return result

if __name__=='__main__':
    Base.metadata.create_all(engine)
    print(json.dumps(install(),ensure_ascii=True))
