import asyncio
import copy
import csv
import io
import json

import httpx
import pytest
from sqlalchemy import select

from app import adapter, judge, runner, transfers
from app.db import DatasetVersion, Evaluation, Session
from app.schemas import CaseIn
from test_release1 import ds, add_case, gold_case, task_body, wait_task
REAL_HTTP_CLIENT = httpx.AsyncClient


def json_import(client, admin, dataset, rows):
    return client.post(f"/api/datasets/{dataset}/import", headers=admin, json={"format":"json", "content":json.dumps(rows,ensure_ascii=False)})


def teaching(client, admin):
    r=client.post('/api/demo/release2',headers=admin)
    assert r.status_code==201,r.text
    return r.json()['dataset_id']


def fast(client,admin):
    assert client.put('/api/config',headers=admin,json={"mode":"fixture","concurrency":4,"requests_per_second":20}).status_code==200


def mock_judge(monkeypatch, responder=None):
    original=REAL_HTTP_CLIENT
    calls=[]
    def default(request):
        body=json.loads(request.content)
        calls.append(body)
        result={"faithfulness":{"score":.9,"reason":"回答中的陈述均可在实际上下文中找到依据。"},"relevancy":{"score":.8,"reason":"回答直接回应问题，未涵盖的细节已明确指出。"}}
        return httpx.Response(200,json={"model":"protocol-test-stub","choices":[{"finish_reason":"stop","message":{"content":json.dumps(result,ensure_ascii=False)}}],"usage":{"total_tokens":100}})
    monkeypatch.setattr(judge.httpx,'AsyncClient',lambda **kwargs:original(transport=httpx.MockTransport(responder or default),**kwargs))
    return calls


def enable_judge(client,admin):
    r=client.put('/api/judge/config',headers=admin,json={"enabled":True,"model":"protocol-test-stub","base_url":"http://judge-test/v1","api_key":"test-only-secret-token","provider_revision":"test-stub-not-real-quality"})
    assert r.status_code==200,r.text


def test_bulk_import_50_roundtrip_templates_and_errors(client,admin):
    a=ds(client,admin)
    rows=[{**gold_case(),"external_id":f"I{i}","question":f"教学题{i}"} for i in range(50)]
    bad={**gold_case(),"question":"非法证据题","references":[{"doc_id":"d","chunk_id":"invalid / id"}]}
    r=json_import(client,admin,a['id'],rows+[bad,rows[0],{**gold_case(),"question":""}])
    assert r.status_code==200,r.text
    assert (r.json()['success_count'],r.json()['failed_count'])==(50,3)
    assert [e['row'] for e in r.json()['errors']]==[51,52,53]
    csv_data=client.get(f"/api/datasets/{a['id']}/export?format=csv",headers=admin)
    b=ds(client,admin,'roundtrip')
    imported=client.post(f"/api/datasets/{b['id']}/import",headers=admin,json={"format":"csv","content":csv_data.text})
    assert imported.json()['success_count']==50,imported.text
    one=client.get(f"/api/datasets/{a['id']}/export",headers=admin).json()
    two=client.get(f"/api/datasets/{b['id']}/export",headers=admin).json()
    assert one==two
    assert client.get('/api/cases/template?format=csv',headers=admin).status_code==200
    assert client.get('/api/cases/template?format=json',headers=admin).json()[0]['references']


def test_csv_reports_physical_line_and_does_not_save_bad_rows(client,admin):
    a=ds(client,admin)
    text='question,ground_truth,references\n有效问题,标准答案,"[{""doc_id"":""d"",""chunk_id"":""c""}]"\n错误问题,,[]\n'
    r=client.post(f"/api/datasets/{a['id']}/import",headers=admin,json={"format":"csv","content":text})
    assert r.json()['success_count']==1 and r.json()['errors'][0]['row']==3,r.text
    bad=client.post(f"/api/datasets/{a['id']}/import",headers=admin,json={"format":"json","content":'{broken'})
    assert bad.json()['success_count']==0 and bad.json()['failed_count']==1


def test_scenarios_history_and_filtered_export(client,admin):
    id=teaching(client,admin)
    rows=client.get(f'/api/datasets/{id}/cases',headers=admin).json()
    assert {r['scenario'] for r in rows}=={'positive','multihop','refusal','coreference'}
    multi=next(r for r in rows if r['scenario']=='multihop')
    assert len({r['doc_id'] for r in multi['references']})==2
    coref=next(r for r in rows if r['scenario']=='coreference')
    assert coref['history'][-1]['content']==coref['previous_question']
    refused=client.get(f'/api/datasets/{id}/export?scenario=refusal',headers=admin).json()
    assert len(refused)==2 and all(r['expected_refusal'] and not r['references'] for r in refused)
    with pytest.raises(ValueError):
        CaseIn(**{**gold_case(),"scenario":"coreference","previous_question":"不一致","history":[{"role":"user","content":"前一问"}]})


def test_freeze_immutable_copy_and_task_version_binding(client,admin,monkeypatch):
    monkeypatch.setattr(runner,'schedule',runner.run)
    a=ds(client,admin)
    c=add_case(client,admin,a['id'])
    v=client.post(f"/api/datasets/{a['id']}/versions",headers=admin,json={"label":"验收版"}).json()
    assert v['frozen'] and v['number']==1
    before=client.get('/api/versions/'+str(v['id']),headers=admin).content
    update={k:x for k,x in c.items() if k!='id'}
    update['question']='草稿后来改了'
    client.put(f"/api/datasets/{a['id']}/cases/{c['id']}",headers=admin,json=update)
    assert client.get('/api/versions/'+str(v['id']),headers=admin).content==before
    r=client.post('/api/evaluations',headers=admin,json={**task_body(a['id']),"version_id":v['id']})
    t=wait_task(client,admin,r.json()['task_id'])
    assert t['summary']['recall']==1 and t['snapshot']['cases'][0]['question']==c['question']
    copied=client.post(f"/api/versions/{v['id']}/copy",headers=admin,json={"name":"复制的草稿"}).json()['dataset_id']
    assert client.get(f'/api/datasets/{copied}/cases',headers=admin).json()[0]['question']==c['question']
    assert client.post('/api/evaluations',headers=admin,json={**task_body(copied),"version_id":v['id']}).status_code==422
    client.delete(f"/api/datasets/{a['id']}?confirm=true",headers=admin)
    assert client.get('/api/versions/'+str(v['id']),headers=admin).content==before


def test_judge_actual_context_prompt_temperature_and_redaction(client,admin,monkeypatch):
    monkeypatch.setattr(runner,'schedule',runner.run)
    calls=mock_judge(monkeypatch)
    enable_judge(client,admin)
    a=ds(client,admin)
    c=add_case(client,admin,a['id'])
    r=client.post('/api/evaluations',headers=admin,json={**task_body(a['id']),"judge_enabled":True})
    t=wait_task(client,admin,r.json()['task_id'])
    assert t['summary']['faithfulness']==.9 and t['summary']['relevancy']==.8
    assert calls[0]['temperature']==0 and calls[0]['model']=='protocol-test-stub'
    message=json.loads(calls[0]['messages'][1]['content'])
    result=client.get(f"/api/evaluations/{t['id']}/results",headers=admin).json()[0]
    assert message['contexts']==result['response']['attempts'][-1]['contexts']
    assert result['judge']['raw_response'] and result['judge']['faithfulness']['reason']
    for path in ('/api/evaluations','/api/dashboard',f"/api/evaluations/{t['id']}/report",'/api/judge/config'):
        assert 'test-only-secret-token' not in client.get(path,headers=admin).text
    client.put('/api/judge/config',headers=admin,json={"enabled":True,"model":"different-model"})
    assert client.get(f"/api/evaluations/{t['id']}",headers=admin).json()['snapshot']['judge']['model']=='protocol-test-stub'


@pytest.mark.parametrize('raw',["not json",'{"faithfulness":{"score":2,"reason":"无依据"},"relevancy":{"score":0.5,"reason":"不完整"}}','{"faithfulness":{"score":true,"reason":"无依据"},"relevancy":{"score":0.5,"reason":"不完整"}}'])
def test_judge_invalid_is_unknown_not_zero(monkeypatch,raw):
    mock_judge(monkeypatch,lambda r:httpx.Response(200,json={"choices":[{"finish_reason":"stop","message":{"content":raw}}]}))
    case=CaseIn(**gold_case()).model_dump()
    response=adapter.fixture({'kb_id':'hr','question':case['question']})
    config=judge.snapshot({**judge.JudgeConfigIn(enabled=True,model='test').model_dump(exclude={'api_key'}),'api_key_encrypted':''})
    grade=asyncio.run(judge.score(config,case,response))
    assert grade['status']=='unknown' and grade['faithfulness'] is None


def test_retry_query_is_child_and_preserves_original(client,admin,monkeypatch):
    monkeypatch.setattr(runner,'schedule',runner.run)
    a=ds(client,admin)
    add_case(client,admin,a['id'])
    good=runner.query
    async def fail(config,body):
        raise TimeoutError()
    monkeypatch.setattr(runner,'query',fail)
    parent=client.post('/api/evaluations',headers=admin,json=task_body(a['id'])).json()['task_id']
    assert wait_task(client,admin,parent)['summary']['fault_count']==1
    original=client.get(f'/api/evaluations/{parent}/report',headers=admin).content
    monkeypatch.setattr(runner,'query',good)
    retry=client.post(f'/api/evaluations/{parent}/retry',headers=admin,json={'kind':'query'})
    assert retry.status_code==202,retry.text
    child=wait_task(client,admin,retry.json()['task_id'])
    assert child['summary']['fault_count']==0 and child['snapshot']['retry']['parent_task_id']==parent
    assert client.get(f'/api/evaluations/{parent}/report',headers=admin).content==original
    points=client.get('/api/dashboard',headers=admin).json()['points']
    assert child['id'] not in [p['task_id'] for p in points]


def test_retry_judge_does_not_call_question_again(client,admin,monkeypatch):
    monkeypatch.setattr(runner,'schedule',runner.run)
    mock_judge(monkeypatch,lambda r:httpx.Response(503))
    enable_judge(client,admin)
    a=ds(client,admin)
    add_case(client,admin,a['id'])
    parent=client.post('/api/evaluations',headers=admin,json={**task_body(a['id']),'judge_enabled':True}).json()['task_id']
    t=wait_task(client,admin,parent)
    assert t['summary']['judge_unknown_count']==1 and t['summary']['faithfulness'] is None
    original=client.get(f'/api/evaluations/{parent}/results',headers=admin).content
    mock_judge(monkeypatch)
    async def forbidden(*args):
        raise AssertionError('judge retry must not regenerate answer')
    monkeypatch.setattr(runner,'query',forbidden)
    r=client.post(f'/api/evaluations/{parent}/retry',headers=admin,json={'kind':'judge'})
    child=wait_task(client,admin,r.json()['task_id'])
    assert child['summary']['faithfulness']==.9
    assert client.get(f'/api/evaluations/{parent}/results',headers=admin).content==original


def test_refusal_badcase_annotation_dashboard_and_access(client,admin,monkeypatch):
    monkeypatch.setattr(runner,'schedule',runner.run)
    fast(client,admin)
    id=teaching(client,admin)
    task=client.post('/api/evaluations',headers=admin,json=task_body(id)).json()['task_id']
    t=wait_task(client,admin,task)
    assert t['summary']['refusal_correct_rate']==.5 and t['summary']['refusal_false_answer_rate']==.5
    assert t['summary']['fault_count']==1 and t['summary']['judge_scored_count']==0
    bad=client.get(f'/api/evaluations/{task}/bad-cases?scenario=refusal',headers=admin).json()
    assert len(bad)==1 and 'false_answer' in bad[0]['reasons']
    rid=bad[0]['result_id']
    r=client.put(f'/api/evaluations/{task}/results/{rid}/annotation',headers=admin,json={'category':'hallucination','note':'人工复核：原文未提及家属机票。'})
    assert r.status_code==200
    assert len(client.get(f'/api/evaluations/{task}/bad-cases?category=hallucination',headers=admin).json())==1
    dash=client.get('/api/dashboard',headers=admin).json()
    assert dash['latest']['task_id']==task and dash['latest']['quality_score'] is None
    assert client.get('/api/dashboard?start=bad-date',headers=admin).status_code==422
    assert client.get('/api/dashboard?start=2026-12-31&end=2026-01-01',headers=admin).status_code==422
    assert client.get('/api/dashboard?start=2099-01-01',headers=admin).json()['points']==[]
    client.post('/api/users',headers=admin,json={'username':'viewer','password':'Viewer-pass-123','role':'business'})
    token=client.post('/api/auth/login',json={'username':'viewer','password':'Viewer-pass-123'}).json()['access_token']
    h={'Authorization':'Bearer '+token}
    assert client.get('/api/dashboard',headers=h).status_code==200
    assert client.post(f'/api/evaluations/{task}/retry',headers=h,json={'kind':'query'}).status_code==403
    assert client.post(f'/api/datasets/{id}/import',headers=h,json={'format':'json','content':'[]'}).status_code==403
    assert client.put(f'/api/evaluations/{task}/results/{rid}/annotation',headers=h,json={'category':'other'}).status_code==403


def test_unsupported_history_is_preserved_and_explicit_failure(client,admin,monkeypatch):
    monkeypatch.setattr(runner,'schedule',runner.run)
    a=ds(client,admin)
    payload={**gold_case(),'scenario':'coreference','history':[{'role':'user','content':'前一个问题'},{'role':'assistant','content':'助手上一轮回答'}]}
    add_case(client,admin,a['id'],payload)
    id=client.post('/api/evaluations',headers=admin,json=task_body(a['id'])).json()['task_id']
    task=wait_task(client,admin,id)
    assert len(task['snapshot']['cases'][0]['history'])==2
    result=client.get(f'/api/evaluations/{id}/results',headers=admin).json()[0]
    assert 'history_unsupported' in result['error'] and result['response']['status']=='error'


def test_deleted_dataset_identity_not_reused(client,admin):
    a=ds(client,admin)
    add_case(client,admin,a['id'])
    version=client.post(f"/api/datasets/{a['id']}/versions",headers=admin,json={}).json()
    client.delete(f"/api/datasets/{a['id']}?confirm=true",headers=admin)
    b=ds(client,admin,'new identity')
    assert b['id']!=a['id']
    assert client.get(f"/api/datasets/{b['id']}/versions",headers=admin).json()==[]
    assert client.get(f"/api/versions/{version['id']}",headers=admin).json()['dataset_id']==a['id']


def test_judge_missing_refused_and_timeout_have_no_scores(client,admin,monkeypatch):
    case=CaseIn(**gold_case()).model_dump()
    response=adapter.fixture({'kb_id':'hr','question':case['question']})
    config=judge.snapshot({**judge.JudgeConfigIn(enabled=True,model='test',timeout_seconds=.1).model_dump(exclude={'api_key'}),'api_key_encrypted':''})
    assert asyncio.run(judge.score({},case,response))['status']=='not_configured'
    assert asyncio.run(judge.score(config,case,{**response,'status':'refused'}))['status']=='not_applicable_refusal'
    assert asyncio.run(judge.score(config,case,{**response,'attempts':[]}))['status']=='unknown'
    async def slow(*args):
        await asyncio.sleep(1)
    monkeypatch.setattr(judge,'grade',slow)
    assert asyncio.run(judge.score(config,case,response))=={'status':'unknown','error':'judge_timeout','faithfulness':None,'relevancy':None}
