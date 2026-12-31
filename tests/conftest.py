import os
import tempfile
from pathlib import Path

_test_dir = tempfile.TemporaryDirectory(prefix="quality-guard-test-")
os.environ["DATABASE_URL"] = "sqlite:///" + (Path(_test_dir.name) / "test.db").as_posix()
os.environ["BOOTSTRAP_ADMIN_PASSWORD"] = "Test-admin-3948"
os.environ["JWT_SECRET"] = "test-only-key-" + "x" * 48
os.environ["SCHEDULER_ENABLED"] = "0"

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete
from app.main import app
from app.db import CalibrationRun, Annotation, DatasetVersion, Audit, Case, Dataset, Evaluation, Experiment, Notification, RegressionSchedule, ShareLink, Result, Session, Setting, User, engine


@pytest.fixture
def client():
    with TestClient(app) as c:
        with Session.begin() as db:
            for model in (CalibrationRun, ShareLink, Notification, RegressionSchedule, Annotation, Experiment, Result, Evaluation, DatasetVersion, Case, Dataset, Setting, Audit):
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
    try:
        _test_dir.cleanup()
    except PermissionError:
        # Windows sandbox may deny cleanup after SQLite has closed; preserve
        # the actual test result instead of masking it with teardown noise.
        pass
