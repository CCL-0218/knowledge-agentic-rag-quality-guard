import os
import tempfile
from pathlib import Path

_test_dir = tempfile.TemporaryDirectory(prefix="quality-guard-test-")
os.environ["DATABASE_URL"] = "sqlite:///" + (Path(_test_dir.name) / "test.db").as_posix()
os.environ["BOOTSTRAP_ADMIN_PASSWORD"] = "Test-admin-3948"
os.environ["JWT_SECRET"] = "test-only-key-" + "x" * 48

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete
from app.main import app
from app.db import Annotation, DatasetVersion, Audit, Case, Dataset, Evaluation, Result, Session, Setting, User, engine


@pytest.fixture
def client():
    with TestClient(app) as c:
        with Session.begin() as db:
            for model in (Annotation, Result, Evaluation, DatasetVersion, Case, Dataset, Setting, Audit):
                db.execute(delete(model))
            db.execute(delete(User).where(User.username != "admin"))
        yield c


@pytest.fixture
def admin(client):
    r = client.post("/api/auth/login", json={"username": "admin", "password": "Test-admin-3948"})
    assert r.status_code == 200
    return {"Authorization": "Bearer " + r.json()["access_token"]}


def pytest_sessionfinish(session, exitstatus):
    engine.dispose()
    _test_dir.cleanup()
