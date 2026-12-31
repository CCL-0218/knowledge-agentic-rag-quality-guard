from sqlalchemy import select

from app.db import Audit, Evaluation, Result, Session, User
from app.security import token_for


def seed():
    with Session.begin() as db:
        task = Evaluation(dataset_id=1, created_by='engineer', status='completed', snapshot={
            'cases': [{'id': 7}], 'connection': {'mode': 'http'},
            'gate': {'enabled': True, 'minimum_scored_samples': 1,
                     'thresholds': {m: .8 for m in ('recall', 'precision', 'faithfulness', 'relevancy')}}},
            summary={'recall': 1, 'precision': 1, 'scored_count': 1}, gate={'status': 'inconclusive'})
        db.add(task); db.flush()
        result = Result(evaluation_id=task.id, case_id=7, payload={'answer': '测试回答', 'judge': {'status': 'scored'}})
        db.add(result); db.flush()
        return task.id, result.id


def test_review_bound_to_result_and_does_not_rewrite_machine_data(client, admin):
    tid, rid = seed()
    original = client.get(f'/api/tasks/{tid}/human-review', headers=admin).json()
    assert original['status'] == 'blocked'
    body = {'fingerprint': original['items'][0]['fingerprint'], 'decision': 'approve',
            'faithfulness': 1., 'relevancy': 1., 'reason': '逐条核对上下文原文与回答，未发现事实遗漏或冲突。'}
    bad = {**body, 'fingerprint': '0'*64}
    assert client.post(f'/api/results/{rid}/human-review', headers=admin, json=bad).status_code == 409
    out = client.post(f'/api/results/{rid}/human-review', headers=admin, json=body).json()
    assert out['status'] == 'human_approved'
    with Session() as db:
        assert db.get(Evaluation, tid).gate == {'status': 'inconclusive'}
        assert db.get(Result, rid).payload['judge']['status'] == 'scored'
        assert db.scalar(select(Audit).where(Audit.action == 'result.human_review')).actor == 'admin'
    body['decision'] = 'reject'
    assert client.post(f'/api/results/{rid}/human-review', headers=admin, json=body).json()['status'] == 'blocked'


def test_review_permission_and_unsafe_runs_blocked(client, admin):
    tid, rid = seed()
    assert client.get(f'/api/tasks/{tid}/human-review').status_code == 401
    with Session.begin() as db:
        task = db.get(Evaluation, tid)
        task.status = 'completed_with_errors'
    data = client.get(f'/api/tasks/{tid}/human-review', headers=admin).json()
    assert data['status'] == 'blocked' and any('错误' in s for s in data['blockers'])
    assert client.post(f'/api/results/{rid}/human-review', headers=admin, json={
        'fingerprint': data['items'][0]['fingerprint'], 'decision': 'approve', 'faithfulness': 1., 'relevancy': 1.,
        'reason': ' '*20}).status_code == 422


def test_engineer_cannot_approve_and_business_can(client, admin):
    tid, rid = seed()
    item = client.get(f'/api/tasks/{tid}/human-review', headers=admin).json()['items'][0]
    body = {'fingerprint': item['fingerprint'], 'decision': 'approve', 'faithfulness': 1., 'relevancy': 1.,
            'reason': '逐条核对原始证据，确认所有事实与问题覆盖。'}
    with Session.begin() as db:
        engineer = User(username='engineer-review-test', role='engineer', password='unused')
        business = User(username='business-review-test', role='business', password='unused')
        db.add_all([engineer, business]); db.flush()
        eh = {'Authorization': 'Bearer ' + token_for(engineer)}
        bh = {'Authorization': 'Bearer ' + token_for(business)}
    assert client.post(f'/api/results/{rid}/human-review', headers=eh, json=body).status_code == 403
    assert client.post(f'/api/results/{rid}/human-review', headers=bh, json=body).json()['status'] == 'human_approved'
    with Session.begin() as db:
        row = db.get(Result, rid); row.payload = {'answer': '变更后的内容'}
    assert client.get(f'/api/tasks/{tid}/human-review', headers=admin).json()['items'][0]['review'] is None
    assert client.post(f'/api/results/{rid}/human-review', headers=bh, json=body).status_code == 409


def test_refusal_requires_null_manual_scores(client, admin):
    tid, rid = seed()
    with Session.begin() as db:
        row = db.get(Result, rid); row.payload = {'case': {'expected_refusal': True}, 'response': {'status': 'refused'}}
    item = client.get(f'/api/tasks/{tid}/human-review', headers=admin).json()['items'][0]
    body = {'fingerprint': item['fingerprint'], 'decision': 'approve', 'faithfulness': 1., 'relevancy': 1.,
            'reason': '核对原文无答案，此处拒答符合标注预期。'}
    assert client.post(f'/api/results/{rid}/human-review', headers=admin, json=body).status_code == 422
    body.update(faithfulness=None, relevancy=None)
    result = client.post(f'/api/results/{rid}/human-review', headers=admin, json=body).json()
    assert result['scores']['faithfulness'] is None and result['status'] == 'blocked'


def test_human_unified_policy_observes_precision_but_blocks_zero_score(client, admin):
    tid, rid = seed()
    with Session.begin() as db:
        task = db.get(Evaluation, tid)
        task.snapshot = {**task.snapshot, 'gate': {**task.snapshot['gate'], 'policy': 'unified_v2',
            'thresholds': {'recall': .9, 'faithfulness': .95, 'relevancy': .9}}}
        task.summary = {**task.summary, 'precision': .01, 'zero_faithfulness_count': 0}
    item = client.get(f'/api/tasks/{tid}/human-review', headers=admin).json()['items'][0]
    body = {'fingerprint': item['fingerprint'], 'decision': 'approve', 'faithfulness': 1., 'relevancy': 1.,
            'reason': '逐条核对证据与覆盖范围，确认满足质量要求。'}
    result = client.post(f'/api/results/{rid}/human-review', headers=admin, json=body).json()
    assert result['status'] == 'human_approved'
    body['faithfulness'] = 0.
    assert client.post(f'/api/results/{rid}/human-review', headers=admin, json=body).json()['status'] == 'blocked'
