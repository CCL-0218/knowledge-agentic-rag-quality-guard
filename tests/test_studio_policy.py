from app import gate
from test_release1 import ds, add_case, task_body, wait_task


def snapshot():
    return {'gate': {'enabled': True, 'policy': 'unified_v2',
        'thresholds': {'recall': .9, 'faithfulness': .95, 'relevancy': .9},
        'minimum_scored_samples': 30, 'minimum_refusal_samples': 5, 'refusal_correct_rate': .95}}


def summary():
    return {'recall': 1., 'precision': .01, 'faithfulness': 1., 'relevancy': 1.,
            'scored_count': 40, 'judge_scored_count': 40, 'zero_faithfulness_count': 0,
            'refusal_total_count': 10, 'refusal_scored_count': 10, 'refusal_correct_rate': 1.}


def test_unified_precision_observation_preserves_historical_gate():
    result = gate.evaluate(snapshot(), summary(), 'completed')
    assert result['status'] == 'pass' and result['observation_metrics'] == ['precision']
    result = gate.evaluate(snapshot(), {**summary(), 'precision': None}, 'completed')
    assert result['status'] == 'pass' and result['metrics']['precision'] is None
    legacy = {'gate': {**snapshot()['gate'], 'policy': 'four_metric_v1',
        'thresholds': {**snapshot()['gate']['thresholds'], 'precision': .8}}}
    assert gate.evaluate(legacy, summary(), 'completed')['status'] == 'fail'


def test_unified_refusal_and_individual_failure_not_hidden_by_average():
    s = summary()
    assert gate.evaluate(snapshot(), {**s, 'zero_faithfulness_count': 1}, 'completed')['status'] == 'fail'
    assert gate.evaluate(snapshot(), {**s, 'refusal_correct_rate': .9}, 'completed')['status'] == 'fail'
    assert gate.evaluate(snapshot(), {**s, 'refusal_scored_count': 2}, 'completed')['status'] == 'inconclusive'
    assert gate.evaluate(snapshot(), {**s, 'judge_unknown_count': 1}, 'completed')['status'] == 'inconclusive'
    assert gate.evaluate(snapshot(), {**s, 'judge_scored_count': 29}, 'completed')['status'] == 'inconclusive'
    s.pop('zero_faithfulness_count')
    assert gate.evaluate(snapshot(), s, 'completed')['status'] == 'inconclusive'


def test_unified_policy_config_validation_and_snapshot(client, admin):
    payload = snapshot()['gate']
    response = client.put('/api/gate/config', headers=admin, json=payload)
    assert response.status_code == 200, response.text
    cfg = response.json()
    frozen = gate.config_snapshot(cfg)
    assert frozen['policy'] == 'unified_v2' and 'precision' not in frozen['thresholds']
    assert frozen['minimum_refusal_samples'] == 5
    invalid = {**payload, 'thresholds': {**payload['thresholds'], 'precision': .18}}
    assert client.put('/api/gate/config', headers=admin, json=invalid).status_code == 422


def test_dataset_archive_reversible_and_frozen_history_retained(client, admin, monkeypatch):
    from app import runner
    monkeypatch.setattr(runner, 'schedule', lambda id: None)
    d = ds(client, admin)
    add_case(client, admin, d['id'])
    task = client.post('/api/evaluations', headers=admin, json=task_body(d['id']))
    assert task.status_code == 202
    tid = task.json()['task_id']
    before = client.get(f'/api/evaluations/{tid}', headers=admin).json()['snapshot']
    response = client.put(f"/api/studio/datasets/{d['id']}/archive", headers=admin, json={'archived': True})
    assert response.status_code == 200
    assert client.get('/api/datasets', headers=admin).json() == []
    assert client.get('/api/datasets?include_archived=true', headers=admin).json()[0]['archived']
    assert client.get(f'/api/evaluations/{tid}', headers=admin).json()['snapshot'] == before
    assert client.post('/api/evaluations', headers=admin, json=task_body(d['id'])).status_code == 409
    assert client.put(f"/api/studio/datasets/{d['id']}/archive", headers=admin, json={'archived': False}).status_code == 200
    assert not client.get('/api/datasets', headers=admin).json()[0]['archived']
    assert client.get(f"/api/datasets/{d['id']}/cases", headers=admin).json()
    second = client.post('/api/evaluations', headers=admin, json=task_body(d['id'])).json()['task_id']
    page = client.get('/api/archive?newest_first=true', headers=admin).json()['items']
    assert [x['task_id'] for x in page] == [second, tid]
