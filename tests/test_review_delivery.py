import asyncio
from sqlalchemy import select
from app.db import Session,Evaluation,Result,Audit,CalibrationRun
from app import calibration

def seed():
    with Session.begin() as db:
        task=Evaluation(dataset_id=1,created_by='engineer',status='completed',snapshot={'cases':[{'id':1}],
            'connection':{'mode':'http'},'gate':{'enabled':True,'policy':'unified_v2','minimum_scored_samples':1,
            'thresholds':{'recall':.9,'faithfulness':.95,'relevancy':.9}}},
            summary={'count':1,'scored_count':1,'judge_scored_count':1,'recall':1,'precision':.2,'faithfulness':1,'relevancy':1,'zero_faithfulness_count':0},gate={'status':'inconclusive'})
        db.add(task);db.flush()
        result=Result(evaluation_id=task.id,case_id=1,payload={'case':{'external_id':'T01','question':'谁维护？','ground_truth':'隐藏标准答案','scenario':'positive'},
            'response':{'status':'answered','answer':'叶宁维护。','attempts':[{'contexts':[{'text':'叶宁维护。'}]}]},
            'metrics':{'faithfulness':.75,'relevancy':1},'judge':{'status':'scored','private_test':'machine only'}})
        db.add(result);db.flush();return task.id,result.id

def body(client,admin,rid,kind='human'):
    item=client.get(f'/api/results/{rid}/blind-review',headers=admin).json()
    return {'fingerprint':item['fingerprint'],'decision':'approve','faithfulness':1.,'relevancy':1.,'reason':'核对实际原文与回答，全部事实及所问信息均有依据。','reviewer_kind':kind,'review_method':'blind-interface-v1'}

def test_blind_endpoint_never_includes_machine_or_gold(client,admin):
    _,rid=seed();r=client.get(f'/api/results/{rid}/blind-review',headers=admin)
    assert r.status_code==200
    assert not {'metrics','judge','ground_truth','reference'}&r.json().keys()
    assert '隐藏标准答案' not in r.text and 'machine only' not in r.text
    assert r.json()['contexts'][0]['text']=='叶宁维护。'
    assert client.get(f'/api/results/{rid}/review-comparison',headers=admin).status_code==409

def test_ai_review_cannot_unlock_or_replace_human_approval(client,admin):
    tid,rid=seed();r=client.post(f'/api/results/{rid}/human-review',headers=admin,json=body(client,admin,rid,'ai'))
    assert r.status_code==200
    data=r.json();assert data['status']=='blocked'
    assert data['progress']['ai_reviewed']==1 and data['progress']['human_reviewed']==0
    assert data['items'][0]['review'] is None
    assert data['items'][0]['ai_review']['reviewer_display']=='AI审核（Codex）'
    assert client.get(f'/api/results/{rid}/review-comparison',headers=admin).status_code==409
    assert client.get(f'/api/results/{rid}/review-comparison?reviewer_kind=ai',headers=admin).status_code==200
    client.post(f'/api/results/{rid}/human-review',headers=admin,json=body(client,admin,rid))
    assert client.get(f'/api/results/{rid}/review-comparison',headers=admin).json()['machine']['faithfulness']==.75
    agreement=client.get(f'/api/tasks/{tid}/review-agreement',headers=admin).json()
    assert agreement['groups']['human']['metrics']['faithfulness']['mae']==.25
    assert agreement['groups']['ai']['reviewed_count']==1
    with Session() as db:
        assert db.get(Result,rid).payload['metrics']['faithfulness']==.75
        assert db.get(Evaluation,tid).gate=={'status':'inconclusive'}
        assert {e.action for e in db.scalars(select(Audit))}>={'result.human_review','result.ai_review'}

def test_review_cannot_reuse_changed_result_fingerprint(client,admin):
    tid,rid=seed();b=body(client,admin,rid,'ai')
    client.post(f'/api/results/{rid}/human-review',headers=admin,json=b)
    with Session.begin() as db:
        r=db.get(Result,rid);r.payload={**r.payload,'case':{**r.payload['case'],'question':'变更后问题'}}
    state=client.get(f'/api/tasks/{tid}/human-review',headers=admin).json()
    assert state['progress']['ai_reviewed']==0
    assert client.post(f'/api/results/{rid}/human-review',headers=admin,json=b).status_code==409

def test_transport_unknown_is_not_successful_conflict_detection():
    case={'id':'C01','category':'context_conflict','question':'方式？','answer':'甲。','contexts':['甲。','乙。'],
        'reference':{'expected_status':'unknown','faithfulness':None,'relevancy':None}}
    failed=calibration.observed(case,{'status':'unknown','error':'judge_connection_error'})
    assert not failed['matched']
    correct=calibration.observed(case,{'status':'unknown','error':'judge_context_conflict','conflict_check':{'conflicts':[{'reason':'原文互斥'}]}})
    assert correct['matched']

def test_calibration_missing_scores_do_not_disappear_or_become_zero():
    case={'id':'C02','category':'correct','question':'谁？','answer':'甲。','contexts':['甲。'],
        'reference':{'expected_status':'scored','faithfulness':1,'relevancy':1}}
    item=calibration.observed(case,{'status':'unknown','error':'judge_timeout'})
    stats=calibration.statistics([item])
    assert stats['total']==1 and stats['matched_count']==0
    assert stats['metrics']['faithfulness']=={'expected_count':1,'paired_count':0,'missing_count':1,'mae':None,'within_0_1':None}

def test_calibration_requests_do_not_contain_reference_labels(client,admin,monkeypatch):
    captured=[]
    async def score(config,case,response):
        captured.append((case,response))
        return {'status':'scored','faithfulness':{'score':1.},'relevancy':{'score':1.}}
    monkeypatch.setattr(calibration.judge,'score',score)
    data,digest=calibration.suite()
    with Session.begin() as db:
        run=CalibrationRun(name='diagnostic',suite_id=data['id'],suite_digest=digest,mode='live',status='queued',created_by='admin',
            snapshot={'suite':data,'suite_digest':digest,'judge':{}},payload={})
        db.add(run);db.flush();rid=run.id
    asyncio.run(calibration.execute_async(rid))
    assert len(captured)==20
    for request,response in captured:
        assert set(request)=={'question','ground_truth','previous_question','history'}
        assert request['ground_truth']==''
        assert not {'reference','expected_status','category'}&response.keys()
    result=client.get(f'/api/calibrations/{rid}',headers=admin).json()
    assert result['progress']==24 and result['not_human_gold']
    assert result['summary']['matched_count']<24
    assert client.get(f'/api/calibrations/{rid}/report?format=docx',headers=admin).status_code==200

def test_no_recording_means_no_fake_offline_results(client,admin,monkeypatch,tmp_path):
    data,digest=calibration.suite()
    monkeypatch.setattr(calibration,'ROOT',tmp_path)
    monkeypatch.setattr(calibration,'suite',lambda:(data,digest))
    assert client.post('/api/calibrations',headers=admin,json={'mode':'recorded'}).status_code==422
    assert client.get('/api/calibrations').status_code==401
