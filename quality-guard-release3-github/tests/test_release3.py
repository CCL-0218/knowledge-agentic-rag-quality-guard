import hashlib
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy import create_engine, inspect, text

from app.db import Evaluation, Session, now
from app.release3 import ShareLink
from test_release1 import add_case, ds, task_body, wait_task


def test_legacy_share_table_migration_is_additive():
    from app.release3 import ensure_schema
    local = create_engine("sqlite://")
    with local.begin() as connection:
        connection.execute(text("CREATE TABLE share_links (id INTEGER PRIMARY KEY, token_hash VARCHAR(64) UNIQUE NOT NULL, evaluation_id INTEGER NOT NULL, created_by VARCHAR(80) NOT NULL, created_at DATETIME NOT NULL, expires_at DATETIME NOT NULL, revoked_at DATETIME NULL)"))
    ensure_schema(local)
    columns = {item["name"] for item in inspect(local).get_columns("share_links")}
    assert {"scope", "revoked_by", "payload"} <= columns
    local.dispose()


def completed_task(client, admin, name="R3 验收集"):
    dataset = ds(client, admin, name=name)
    add_case(client, admin, dataset["id"])
    response = client.post("/api/evaluations", headers=admin, json=task_body(dataset["id"]))
    assert response.status_code == 202, response.text
    task = wait_task(client, admin, response.json()["task_id"])
    assert task["status"] == "completed"
    return dataset, task


def add_user(client, admin, username, role):
    response = client.post(
        "/api/users",
        headers=admin,
        json={"username": username, "password": "Synthetic-pass-123", "role": role},
    )
    assert response.status_code == 201, response.text
    login = client.post(
        "/api/auth/login",
        json={"username": username, "password": "Synthetic-pass-123"},
    )
    assert login.status_code == 200
    return {"Authorization": "Bearer " + login.json()["access_token"]}


def all_keys(value):
    if isinstance(value, dict):
        result = set(value)
        for child in value.values():
            result.update(all_keys(child))
        return result
    if isinstance(value, list):
        result = set()
        for child in value:
            result.update(all_keys(child))
        return result
    return set()


def test_dashboard_export_snapshot_preserves_filter_and_is_audited(client, admin):
    dataset, task = completed_task(client, admin)
    body = {
        "format": "png",
        "filters": {
            "dataset_id": dataset["id"],
            "start": now().date().isoformat(),
            "end": now().date().isoformat(),
            "task_id": task["id"],
            "group_by": "parameters",
        },
    }
    response = client.post("/api/dashboard/export-snapshot", headers=admin, json=body)
    assert response.status_code == 200, response.text
    snapshot = response.json()
    assert snapshot["schema_version"] == "quality-dashboard-export-v1"
    assert snapshot["format"] == "png"
    assert snapshot["filters"] == {
        "dataset_id": dataset["id"],
        "version_id": None,
        "start": now().date().isoformat(),
        "end": now().date().isoformat(),
        "task_id": task["id"],
        "group_by": "parameters",
    }
    assert snapshot["selected_task_id"] == task["id"]
    assert [point["task_id"] for point in snapshot["dashboard"]["points"]] == [task["id"]]
    logs = client.get("/api/audit", headers=admin).json()
    export_log = next(item for item in logs if item["action"] == "dashboard.export")
    assert f'"task_count": 1' in export_log["detail"]
    assert dataset["name"] not in export_log["detail"]

    wrong_scope = client.post(
        "/api/dashboard/export-snapshot",
        headers=admin,
        json={"format": "pdf", "filters": {"dataset_id": 999999}},
    )
    assert wrong_scope.status_code == 409


def test_share_token_lifecycle_storage_and_public_whitelist(client, admin):
    _, task = completed_task(client, admin)
    created = client.post(
        "/api/shares",
        headers=admin,
        json={"scope": "task", "evaluation_id": task["id"], "expires_hours": 2},
    )
    assert created.status_code == 201, created.text
    assert created.headers["cache-control"] == "no-store"
    first_response = created.json()
    token = first_response["token"]
    share_id = first_response["id"]
    assert first_response["url"] == f"/#share={token}"
    assert first_response["state"] == "active"

    listed = client.get(f"/api/shares?evaluation_id={task['id']}", headers=admin)
    assert listed.status_code == 200
    assert token not in listed.text
    assert "token_hash" not in listed.text
    assert listed.json()[0]["id"] == share_id

    with Session() as db:
        row = db.get(ShareLink, share_id)
        assert row.token_hash == hashlib.sha256(token.encode()).hexdigest()
        assert token not in repr(row.payload)
        assert row.token_hash != token

    public = client.get(f"/api/public/shares/{token}")
    assert public.status_code == 200, public.text
    assert public.headers["cache-control"] == "no-store"
    assert public.headers["x-robots-tag"] == "noindex, nofollow"
    payload = public.json()
    assert set(payload) == {
        "schema_version",
        "scope",
        "published_at",
        "expires_at",
        "summary",
        "scope_details",
    }
    assert payload["scope"] == "task" and payload["scope_details"] is None
    assert set(payload["summary"]) == {
        "task_id",
        "status",
        "created_at",
        "completed_at",
        "source",
        "dataset_version",
        "metrics",
        "valid_counts",
        "quality_score",
        "gate",
    }
    assert payload["summary"]["metrics"]["faithfulness"] is None
    assert payload["summary"]["metrics"]["relevancy"] is None
    assert payload["summary"]["gate"] == {
        "status": "disabled",
        "conclusion_allowed": False,
    }
    assert not (
        all_keys(payload)
        & {
            "case",
            "cases",
            "question",
            "answer",
            "contexts",
            "citations",
            "results",
            "snapshot",
            "parameters",
            "created_by",
            "token",
            "token_hash",
            "api_key",
            "judge_identity",
        }
    )

    unknown = client.get("/api/public/shares/not-a-real-token")
    assert unknown.status_code == 404
    assert unknown.json() == {"detail": "分享链接不可用"}

    with Session.begin() as db:
        row = db.get(ShareLink, share_id)
        row.expires_at = now() - timedelta(seconds=1)
    expired = client.get(f"/api/public/shares/{token}")
    assert expired.status_code == 404
    assert expired.json() == unknown.json()

    second = client.post(
        "/api/shares",
        headers=admin,
        json={"scope": "task", "evaluation_id": task["id"], "expires_hours": 1},
    ).json()
    revoked = client.post(f"/api/shares/{second['id']}/revoke", headers=admin)
    assert revoked.status_code == 200
    assert revoked.json()["state"] == "revoked"
    after_revoke = client.get(f"/api/public/shares/{second['token']}")
    assert after_revoke.status_code == 404
    assert after_revoke.json() == unknown.json()


def test_dashboard_share_roles_and_filtered_scope(client, admin):
    dataset, task = completed_task(client, admin)
    engineer = add_user(client, admin, "r3-engineer", "engineer")
    business = add_user(client, admin, "r3-business", "business")

    assert client.post(
        "/api/shares",
        headers=business,
        json={"scope": "task", "evaluation_id": task["id"], "expires_hours": 1},
    ).status_code == 403
    assert client.post(
        "/api/dashboard/export-snapshot",
        headers=business,
        json={"format": "pdf", "filters": {"dataset_id": dataset["id"]}},
    ).status_code == 200

    created = client.post(
        "/api/shares",
        headers=engineer,
        json={
            "scope": "dashboard",
            "expires_hours": 12,
            "filters": {
                "dataset_id": dataset["id"],
                "task_id": task["id"],
                "group_by": "parameters",
            },
        },
    )
    assert created.status_code == 201, created.text
    public = client.get("/api/public/shares/" + created.json()["token"]).json()
    assert public["scope"] == "dashboard"
    assert public["summary"]["task_id"] == task["id"]
    assert public["scope_details"]["task_count"] == 1
    assert public["scope_details"]["filters"]["dataset_id"] == dataset["id"]
    assert public["scope_details"]["filters"]["task_id"] == task["id"]
    assert public["scope_details"]["filters"]["group_by"] == "parameters"

    admin_share = client.post(
        "/api/shares",
        headers=admin,
        json={"scope": "task", "evaluation_id": task["id"], "expires_hours": 1},
    ).json()
    hidden = client.post(f"/api/shares/{admin_share['id']}/revoke", headers=engineer)
    assert hidden.status_code == 404
    assert client.get(f"/api/public/shares/{admin_share['token']}").status_code == 200
