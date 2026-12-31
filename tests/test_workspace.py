import json

import httpx
from sqlalchemy import func, select

from app import judge
from app.db import Audit, Evaluation, Session


def saved_judge(client, admin, **extra):
    response = client.put('/api/judge/config', headers=admin, json={
        'enabled': True, 'model': 'protocol-test-only', 'base_url': 'http://judge.test/v1',
        'api_key': 'local-test-only-secret', **extra})
    assert response.status_code == 200, response.text


def test_offline_diagnostic_has_no_network_and_never_enables_live_judge(client, admin, monkeypatch):
    original = httpx.AsyncClient
    def isolated(**kwargs):
        assert isinstance(kwargs.get('transport'), httpx.MockTransport)
        return original(**kwargs)
    monkeypatch.setattr(judge.httpx, 'AsyncClient', isolated)
    result = client.post('/api/judge/test', headers=admin, json={'mode': 'protocol'})
    assert result.status_code == 200
    assert result.json()['ok'] and result.json()['mode'] == 'protocol'
    assert result.json()['is_quality_evaluation'] is False
    assert 'faithfulness' not in result.json()
    status = client.get('/api/workspace', headers=admin).json()
    assert not status['judge']['enabled'] and status['judge']['last_test'] is None
    with Session() as db:
        assert db.scalar(select(func.count()).select_from(Evaluation)) == 0


def test_live_diagnostic_requires_saved_model_and_forbids_destination_override(client, admin):
    assert client.post('/api/judge/test', headers=admin, json={'mode': 'live'}).status_code == 422
    assert client.post('/api/judge/test', headers=admin, json={'mode': 'protocol', 'base_url': 'https://elsewhere'}).status_code == 422
    assert client.post('/api/judge/test', json={'mode': 'protocol'}).status_code == 401


def test_real_transport_success_tracks_config_and_redacts_secret(client, admin, monkeypatch):
    saved_judge(client, admin)
    original = httpx.AsyncClient
    def responder(request):
        assert str(request.url) == 'http://judge.test/v1/chat/completions'
        assert request.headers['Authorization'] == 'Bearer local-test-only-secret'
        message = json.loads(request.content)
        assert message['temperature'] == 0 and 'contexts' in message['messages'][1]['content']
        grades = {m: {'score': .8, 'reason': '回答有证据支持，切合问题。'} for m in ('faithfulness', 'relevancy')}
        return httpx.Response(200, json={'choices': [{'finish_reason': 'stop', 'message': {'content': json.dumps(grades)}}]})
    monkeypatch.setattr(judge.httpx, 'AsyncClient', lambda **kw: original(transport=httpx.MockTransport(responder), **kw))
    result = client.post('/api/judge/test', headers=admin, json={'mode': 'live'})
    assert result.json()['ok'] and 'local-test-only-secret' not in result.text
    current = client.get('/api/judge/last-test', headers=admin).json()
    assert current['current'] and current['ok'] and 'config_fingerprint' not in current
    saved_judge(client, admin, model='changed-model')
    stale = client.get('/api/judge/last-test', headers=admin).json()
    assert not stale['current'] and not stale['ok']


def test_live_failure_explains_http_error_without_leaking_credentials(client, admin, monkeypatch):
    saved_judge(client, admin)
    original = httpx.AsyncClient
    monkeypatch.setattr(judge.httpx, 'AsyncClient', lambda **kw: original(
        transport=httpx.MockTransport(lambda req: httpx.Response(401, text='local-test-only-secret')), **kw))
    result = client.post('/api/judge/test', headers=admin, json={'mode': 'live'})
    assert result.status_code == 200 and not result.json()['ok']
    assert result.json()['error_code'] == 'judge_http_401'
    assert '认证失败' in result.json()['message'] and 'local-test-only-secret' not in result.text
    with Session() as db:
        logs = [r.detail for r in db.scalars(select(Audit))]
        assert all('local-test-only-secret' not in text for text in logs)


def test_business_cannot_send_model_diagnostics(client, admin):
    client.post('/api/users', headers=admin, json={'username': 'viewer', 'password': 'Viewer-test-123', 'role': 'business'})
    login = client.post('/api/auth/login', json={'username': 'viewer', 'password': 'Viewer-test-123'}).json()
    headers = {'Authorization': 'Bearer ' + login['access_token']}
    assert client.post('/api/judge/test', headers=headers, json={'mode': 'protocol'}).status_code == 403
    assert client.get('/api/workspace', headers=headers).status_code == 403
