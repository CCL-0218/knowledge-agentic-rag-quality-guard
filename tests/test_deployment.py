import pytest

from app import deployment


def test_production_rejects_missing_or_placeholder_secrets(monkeypatch):
    monkeypatch.setenv('APP_ENV', 'production')
    monkeypatch.delenv('JWT_SECRET', raising=False)
    with pytest.raises(RuntimeError, match='JWT_SECRET'):
        deployment.validate_environment()
    monkeypatch.setenv('JWT_SECRET', 'a'*64)
    monkeypatch.delenv('CONFIG_ENCRYPTION_KEY', raising=False)
    with pytest.raises(RuntimeError, match='CONFIG_ENCRYPTION_KEY'):
        deployment.validate_environment()
    monkeypatch.setenv('CONFIG_ENCRYPTION_KEY', 'test-presence-only')
    monkeypatch.setenv('ALLOWED_HOSTS', '*')
    with pytest.raises(RuntimeError, match='ALLOWED_HOSTS'):
        deployment.validate_environment()
    monkeypatch.setenv('ALLOWED_HOSTS', 'quality.example.invalid')
    deployment.validate_environment()


def test_login_limit_is_bounded_and_expires(monkeypatch):
    clock = [100.]
    monkeypatch.setattr(deployment.time, 'monotonic', lambda: clock[0])
    limiter = deployment.LoginLimiter(limit=2)
    assert limiter.allow('peer') and limiter.allow('peer')
    assert not limiter.allow('peer')
    clock[0] += 61
    assert limiter.allow('peer')
    for i in range(4200):
        limiter.allow(str(i))
    assert len(limiter.peers) == 4096


def test_api_responses_are_not_cached_and_have_headers(client):
    response = client.get('/api/health')
    assert response.headers['cache-control'] == 'no-store'
    assert response.headers['x-content-type-options'] == 'nosniff'
    assert response.headers['x-frame-options'] == 'DENY'
