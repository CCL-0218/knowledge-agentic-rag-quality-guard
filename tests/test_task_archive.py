from scripts.install_delivery_demo import install


def test_task_archive_hides_default_views_preserves_report_and_restores(client, admin):
    task_id = install()['task_id']
    before = client.get(f'/api/evaluations/{task_id}/report', headers=admin).json()
    assert client.put(f'/api/studio/tasks/{task_id}/archive', headers=admin, json={'archived': True}).status_code == 200
    assert all(t['id'] != task_id for t in client.get('/api/evaluations', headers=admin).json())
    assert all(t['task_id'] != task_id for t in client.get('/api/dashboard', headers=admin).json()['points'])
    assert any(t['id'] == task_id and t['archived'] for t in client.get('/api/evaluations?include_archived=true', headers=admin).json())
    assert client.get(f'/api/evaluations/{task_id}/report', headers=admin).json() == before
    dataset_id = before['dataset_id']
    assert client.put(f'/api/studio/datasets/{dataset_id}/archive', headers=admin, json={'archived': True}).status_code == 200
    assert all(t['id'] != task_id for t in client.get('/api/evaluations', headers=admin).json())
    assert client.put(f'/api/studio/tasks/{task_id}/archive', headers=admin, json={'archived': False}).status_code == 200
    assert any(t['id'] == task_id for t in client.get('/api/evaluations', headers=admin).json())
