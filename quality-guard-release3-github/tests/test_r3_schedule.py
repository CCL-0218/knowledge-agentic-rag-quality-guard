import asyncio
import json
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app import notifications, runner, scheduler
from app.db import DatasetVersion, Evaluation, Notification, RegressionSchedule, Session
from test_release1 import add_case, ds, gold_case, wait_task
from test_release2 import enable_judge, fast


def freeze(client, admin, dataset_id, label="v1"):
    response = client.post(
        f"/api/datasets/{dataset_id}/versions",
        headers=admin,
        json={"label": label},
    )
    assert response.status_code == 201, response.text
    return response.json()


def plan_body(dataset_id, version_id, **overrides):
    body = {
        "name": "每日回归计划",
        "dataset_id": dataset_id,
        "version_id": version_id,
        "frequency": "daily",
        "day_of_week": None,
        "hour": 9,
        "minute": 30,
        "enabled": True,
        "top_k": 5,
        "rerank_enabled": True,
        "brain_version": "group2-contract-v0.3",
        "index_revision": "teaching-v1",
        "chunk_size": None,
        "chunk_size_unit": "unknown",
        "judge_enabled": False,
        "acknowledge_fixture": True,
    }
    body.update(overrides)
    return body


def create_plan(client, admin, dataset_id, version_id, **overrides):
    response = client.post(
        "/api/schedules",
        headers=admin,
        json=plan_body(dataset_id, version_id, **overrides),
    )
    assert response.status_code == 201, response.text
    return response.json()


def set_due(schedule_id, value, **fields):
    with Session.begin() as db:
        schedule = db.get(RegressionSchedule, schedule_id)
        assert schedule is not None
        schedule.next_run_at = value
        schedule.enabled = True
        for key, item in fields.items():
            setattr(schedule, key, item)


def test_next_run_utc_boundaries_weekly_and_no_dst_shift():
    assert scheduler.compute_next_run("daily", 9, 30, datetime(2026, 1, 1, 9, 29, 59)) == datetime(2026, 1, 1, 9, 30)
    assert scheduler.compute_next_run("daily", 9, 30, datetime(2026, 1, 1, 9, 30)) == datetime(2026, 1, 2, 9, 30)
    assert scheduler.compute_next_run("daily", 0, 0, datetime(2026, 12, 31, 23, 59)) == datetime(2027, 1, 1, 0, 0)

    # An aware datetime is converted to UTC before calculating the slot.
    aware = datetime(2026, 3, 8, 7, 29, tzinfo=timezone(timedelta(hours=-4)))
    assert scheduler.compute_next_run("daily", 12, 0, aware) == datetime(2026, 3, 8, 12, 0)
    # 2026-03-08 is a local-US DST transition date, but schedules are fixed UTC.
    before = datetime(2026, 3, 8, 9, 30)
    assert scheduler.compute_next_run("daily", 9, 30, before) - before == timedelta(days=1)

    monday = datetime(2026, 3, 9, 9, 0)
    assert monday.weekday() == 0
    assert scheduler.compute_next_run("weekly", 9, 30, monday, 0) == datetime(2026, 3, 9, 9, 30)
    assert scheduler.compute_next_run("weekly", 9, 30, datetime(2026, 3, 9, 9, 30), 0) == datetime(2026, 3, 16, 9, 30)
    assert scheduler.compute_next_run("weekly", 8, 0, datetime(2026, 3, 15, 8, 0), 0) == datetime(2026, 3, 16, 8, 0)
    assert scheduler.compute_next_run("weekly", 8, 0, datetime(2026, 3, 15, 8, 1), 6) == datetime(2026, 3, 22, 8, 0)


def test_schedule_creation_validates_version_fixture_judge_and_hides_secrets(client, admin):
    fast(client, admin)
    response = client.put(
        "/api/config",
        headers=admin,
        json={
            "mode": "fixture",
            "concurrency": 4,
            "requests_per_second": 20,
            "api_key": "schedule-config-secret-never-return",
        },
    )
    assert response.status_code == 200, response.text
    dataset = ds(client, admin, "plan-validation")
    add_case(client, admin, dataset["id"])
    version = freeze(client, admin, dataset["id"])
    response = client.post(
        "/api/schedules",
        headers=admin,
        json=plan_body(dataset["id"], version["id"]),
    )
    assert response.status_code == 201, response.text
    plan = response.json()
    assert plan["version_digest"] == version["digest"]
    assert plan["timezone"] == "UTC" and plan["next_run_at"]
    assert plan["parameters"]["top_k"] == 5
    assert plan["source"]["api_key_configured"] is True
    serialized = json.dumps(plan, ensure_ascii=False)
    assert "api_key_encrypted" not in serialized
    assert "schedule-config-secret-never-return" not in serialized
    listed = client.get("/api/schedules", headers=admin)
    assert listed.status_code == 200
    assert "api_key_encrypted" not in listed.text
    assert "schedule-config-secret-never-return" not in listed.text

    assert client.post(
        "/api/schedules",
        headers=admin,
        json=plan_body(dataset["id"], version["id"], acknowledge_fixture=False),
    ).status_code == 422
    missing_version = plan_body(dataset["id"], version["id"])
    missing_version.pop("version_id")
    assert client.post("/api/schedules", headers=admin, json=missing_version).status_code == 422
    assert client.post(
        "/api/schedules",
        headers=admin,
        json=plan_body(dataset["id"], version["id"], judge_enabled=True),
    ).status_code == 422

    other = ds(client, admin, "other-plan-dataset")
    add_case(client, admin, other["id"])
    other_version = freeze(client, admin, other["id"])
    assert client.post(
        "/api/schedules",
        headers=admin,
        json=plan_body(dataset["id"], other_version["id"]),
    ).status_code == 422
    assert client.post(
        "/api/schedules",
        headers=admin,
        json=plan_body(dataset["id"], version["id"], frequency="weekly"),
    ).status_code == 422
    assert client.post(
        "/api/schedules",
        headers=admin,
        json=plan_body(dataset["id"], version["id"], frequency="daily", day_of_week=1),
    ).status_code == 422
    weekly = create_plan(
        client, admin, dataset["id"], version["id"],
        name="每周回归", frequency="weekly", day_of_week=2, hour=8, minute=15,
    )
    next_run = datetime.fromisoformat(weekly["next_run_at"])
    assert next_run.weekday() == 2 and (next_run.hour, next_run.minute) == (8, 15)

    client.post(
        "/api/users",
        headers=admin,
        json={"username": "plan-business", "password": "Business-pass-123", "role": "business"},
    )
    token = client.post(
        "/api/auth/login",
        json={"username": "plan-business", "password": "Business-pass-123"},
    ).json()["access_token"]
    business = {"Authorization": "Bearer " + token}
    assert client.get("/api/schedules", headers=business).status_code == 200
    assert client.post(
        "/api/schedules",
        headers=business,
        json=plan_body(dataset["id"], version["id"]),
    ).status_code == 403
    assert client.patch(
        f"/api/schedules/{plan['id']}",
        headers=business,
        json={"enabled": False},
    ).status_code == 403


def test_poll_once_deduplicates_window_restart_and_disable(client, admin, monkeypatch):
    fast(client, admin)
    dataset = ds(client, admin, "dedupe-dataset")
    add_case(client, admin, dataset["id"])
    version = freeze(client, admin, dataset["id"])
    plan = create_plan(client, admin, dataset["id"], version["id"])
    due = datetime(2026, 1, 1, 9, 30)
    set_due(plan["id"], due, hour=9, minute=30)

    dispatched = []
    monkeypatch.setattr(runner, "schedule", lambda task_id: dispatched.append(task_id))
    created = scheduler.poll_once(clock=lambda: due)
    assert len(created) == 1 and dispatched == created
    task_id = created[0]
    with Session() as db:
        schedule = db.get(RegressionSchedule, plan["id"])
        task = db.get(Evaluation, task_id)
        assert schedule.last_task_id == task_id
        assert schedule.last_window == due
        assert schedule.last_status == "queued"
        assert schedule.next_run_at == due + timedelta(days=1)
        assert task.status == "queued"
        assert task.snapshot["schedule_id"] == plan["id"]
        assert task.snapshot["dataset_version"] == version["digest"]
        assert task.snapshot["parameters"] == plan["parameters"]
        assert task.snapshot["trigger"] == "scheduled"
        assert task.snapshot["schedule"]["scheduled_for"] == due.isoformat()
        assert task.snapshot["connection"]["mode"] == "fixture"
        count = len(db.scalars(select(Evaluation)).all())
    assert count == 1
    assert scheduler.poll_once(clock=lambda: due) == []

    # Simulated restart: the same last task is marked interrupted and notified,
    # but the already-advanced window must not create a second evaluation.
    with Session.begin() as db:
        task = db.get(Evaluation, task_id)
        task.status = "interrupted"
        task.completed_at = due
    assert scheduler.recover_after_restart() == [task_id]
    assert scheduler.poll_once(clock=lambda: due) == []
    with Session() as db:
        assert len(db.scalars(select(Evaluation)).all()) == 1
        interrupted = db.scalar(
            select(Notification).where(
                Notification.recipient == "admin",
                Notification.kind == "regression_interrupted",
            )
        )
        assert interrupted is not None

    disabled = client.patch(f"/api/schedules/{plan['id']}", headers=admin, json={"enabled": False})
    assert disabled.status_code == 200, disabled.text
    assert disabled.json()["enabled"] is False
    assert disabled.json()["next_run_at"] is None
    assert scheduler.poll_once(clock=lambda: due + timedelta(days=3)) == []
    assert client.post(f"/api/schedules/{plan['id']}/run-now", headers=admin).status_code == 409
    assert client.patch(f"/api/schedules/{plan['id']}", headers=admin, json={"enabled": True}).status_code == 200


def test_plan_keeps_frozen_snapshot_and_pauses_on_invalid_version(client, admin, monkeypatch):
    fast(client, admin)
    enable_judge(client, admin)
    dataset = ds(client, admin, "frozen-plan-dataset")
    original_case = add_case(client, admin, dataset["id"])
    version_one = freeze(client, admin, dataset["id"], "v1-frozen")
    plan = create_plan(client, admin, dataset["id"], version_one["id"], judge_enabled=True)
    assert plan["judge"]["model"] == "protocol-test-stub"

    # Editing the draft and freezing a new version must not alter the plan.
    changed_case = {**gold_case(), "question": "草稿后续新增的题目"}
    add_case(client, admin, dataset["id"], changed_case)
    version_two = freeze(client, admin, dataset["id"], "v2-draft")
    assert version_two["digest"] != version_one["digest"]
    assert client.put(
        "/api/judge/config",
        headers=admin,
        json={"enabled": True, "model": "later-different-model", "base_url": "http://judge-test/v1"},
    ).status_code == 200
    assert client.put(
        "/api/config",
        headers=admin,
        json={"mode": "fixture", "concurrency": 2, "requests_per_second": 20},
    ).status_code == 200

    dispatched = []
    monkeypatch.setattr(runner, "schedule", lambda task_id: dispatched.append(task_id))
    due = datetime(2026, 2, 1, 9, 30)
    set_due(plan["id"], due)
    created = scheduler.poll_once(clock=lambda: due)
    assert len(created) == 1
    with Session() as db:
        task = db.get(Evaluation, created[0])
        assert task.snapshot["dataset_version"] == version_one["digest"]
        assert [case["question"] for case in task.snapshot["cases"]] == [original_case["question"]]
        assert task.snapshot["judge"]["model"] == "protocol-test-stub"
        assert task.snapshot["parameters"] == plan["parameters"]
        assert task.snapshot["connection"]["concurrency"] == plan["source"]["concurrency"]
        assert "test-only-secret-token" not in json.dumps(task.snapshot["judge"], ensure_ascii=False)

    # Tampering/losing the frozen version pauses the plan instead of using v2.
    with Session.begin() as db:
        version = db.get(DatasetVersion, version_one["id"])
        version.digest = "0" * 64
        schedule = db.get(RegressionSchedule, plan["id"])
        schedule.next_run_at = due + timedelta(days=1)
    with Session() as db:
        before = len(db.scalars(select(Evaluation)).all())
    assert scheduler.poll_once(clock=lambda: due + timedelta(days=1)) == []
    with Session() as db:
        assert len(db.scalars(select(Evaluation)).all()) == before
        schedule = db.get(RegressionSchedule, plan["id"])
        assert schedule.enabled is False
        assert "digest" in schedule.disabled_reason
        paused = db.scalar(
            select(Notification).where(
                Notification.recipient == "admin",
                Notification.kind == "schedule_paused",
            )
        )
        assert paused is not None
        assert "草稿后续新增的题目" not in json.dumps(paused.payload, ensure_ascii=False)
    assert client.patch(
        f"/api/schedules/{plan['id']}",
        headers=admin,
        json={"enabled": True},
    ).status_code == 409


def test_notifications_completion_failure_gate_read_idempotent_and_isolation(client, admin, monkeypatch):
    fast(client, admin)
    assert client.put(
        "/api/config",
        headers=admin,
        json={
            "mode": "fixture",
            "concurrency": 4,
            "requests_per_second": 20,
            "api_key": "notification-secret-never-show",
        },
    ).status_code == 200
    dataset = ds(client, admin, "notification-dataset")
    add_case(client, admin, dataset["id"])
    version = freeze(client, admin, dataset["id"])
    plan = create_plan(client, admin, dataset["id"], version["id"])
    monkeypatch.setattr(runner, "schedule", runner.run)

    run = client.post(f"/api/schedules/{plan['id']}/run-now", headers=admin)
    assert run.status_code == 202, run.text
    task = wait_task(client, admin, run.json()["task_id"])
    assert task["status"] in ("completed", "completed_with_errors")
    items = client.get("/api/notifications", headers=admin).json()
    completion = next(
        item for item in items
        if item["payload"].get("task_id") == task["id"]
        and item["kind"] in ("regression_completed", "regression_completed_with_errors")
    )
    assert completion["kind"] in ("regression_completed", "regression_completed_with_errors")
    raw = json.dumps(items, ensure_ascii=False)
    assert gold_case()["question"] not in raw
    assert gold_case()["ground_truth"] not in raw
    assert "api_key" not in raw and "api_key_encrypted" not in raw
    assert "notification-secret-never-show" not in raw
    assert client.get("/api/notifications/unread-count", headers=admin).json()["unread_count"] >= 1

    read_once = client.post(f"/api/notifications/{completion['id']}/read", headers=admin)
    assert read_once.status_code == 200 and read_once.json()["read"] is True
    first_read_at = read_once.json()["read_at"]
    read_twice = client.post(f"/api/notifications/{completion['id']}/read", headers=admin)
    assert read_twice.status_code == 200
    assert read_twice.json()["read_at"] == first_read_at
    # Completion was read; a distinct gate-status-change notice stays unread.
    assert client.get("/api/notifications/unread-count", headers=admin).json()["unread_count"] == 1
    assert client.post("/api/notifications/read-all", headers=admin).status_code == 200
    assert client.get("/api/notifications/unread-count", headers=admin).json()["unread_count"] == 0

    # Notifications are copied per recipient; admins get their own copy only.
    client.post(
        "/api/users",
        headers=admin,
        json={"username": "plan-engineer", "password": "Engineer-pass-123", "role": "engineer"},
    )
    engineer_token = client.post(
        "/api/auth/login",
        json={"username": "plan-engineer", "password": "Engineer-pass-123"},
    ).json()["access_token"]
    engineer = {"Authorization": "Bearer " + engineer_token}
    engineer_plan = create_plan(client, engineer, dataset["id"], version["id"], name="工程师回归")
    engineer_run = client.post(f"/api/schedules/{engineer_plan['id']}/run-now", headers=engineer)
    assert engineer_run.status_code == 202, engineer_run.text
    wait_task(client, engineer, engineer_run.json()["task_id"])
    engineer_items = client.get("/api/notifications", headers=engineer).json()
    assert engineer_items and all(item["recipient"] == "plan-engineer" for item in engineer_items)
    engineer_copy = next(item for item in engineer_items if item["payload"].get("schedule_id") == engineer_plan["id"])
    admin_copy = next(
        item for item in client.get("/api/notifications", headers=admin).json()
        if item["payload"].get("schedule_id") == engineer_plan["id"]
    )
    assert admin_copy["id"] != engineer_copy["id"]
    assert client.get(f"/api/notifications/{engineer_copy['id']}", headers=admin).status_code == 403
    assert client.post(f"/api/notifications/{engineer_copy['id']}/read", headers=engineer).status_code == 200
    admin_again = client.get(f"/api/notifications/{admin_copy['id']}", headers=admin).json()
    assert admin_again["read"] is False

    async def fail_execute(task_id):
        raise RuntimeError("simulated internal failure with secret-value")

    monkeypatch.setattr(runner, "execute", fail_execute)
    failed_run = client.post(f"/api/schedules/{plan['id']}/run-now", headers=admin)
    assert failed_run.status_code == 202, failed_run.text
    failed = wait_task(client, admin, failed_run.json()["task_id"])
    assert failed["status"] == "failed"
    failed_items = client.get("/api/notifications", headers=admin).json()
    failure = next(
        item for item in failed_items
        if item["payload"].get("task_id") == failed["id"] and item["kind"] == "regression_failed"
    )
    assert "simulated internal failure" not in json.dumps(failure, ensure_ascii=False)
    assert "secret-value" not in json.dumps(failure, ensure_ascii=False)

    # A real gate result attached to the task produces one idempotent change notice.
    with Session.begin() as db:
        task = db.get(Evaluation, failed["id"])
        task.gate = {"status": "pass"}
    notifications.notify_evaluation_finished(failed["id"])
    gate_items = [
        item for item in client.get("/api/notifications", headers=admin).json()
        if item["payload"].get("task_id") == failed["id"] and item["kind"] == "gate_status_changed"
    ]
    assert len(gate_items) == 1
    assert gate_items[0]["payload"]["previous_gate_status"] == "disabled"
    assert gate_items[0]["payload"]["gate_status"] == "pass"
    notifications.notify_evaluation_finished(failed["id"])
    gate_items_again = [
        item for item in client.get("/api/notifications", headers=admin).json()
        if item["payload"].get("task_id") == failed["id"] and item["kind"] == "gate_status_changed"
    ]
    assert len(gate_items_again) == 1
    with Session() as db:
        schedule = db.get(RegressionSchedule, plan["id"])
        assert schedule.last_gate_status == "pass"


def test_retry_child_does_not_emit_plan_level_notification(client, admin, monkeypatch):
    fast(client, admin)
    dataset = ds(client, admin, "retry-notify-dataset")
    add_case(client, admin, dataset["id"])
    version = freeze(client, admin, dataset["id"])
    plan = create_plan(client, admin, dataset["id"], version["id"])
    monkeypatch.setattr(runner, "schedule", runner.run)
    run = client.post(f"/api/schedules/{plan['id']}/run-now", headers=admin)
    assert run.status_code == 202, run.text
    parent = wait_task(client, admin, run.json()["task_id"])
    with Session.begin() as db:
        parent_row = db.get(Evaluation, parent["id"])
        snapshot = dict(parent_row.snapshot)
        snapshot["retry"] = {
            "kind": "query",
            "parent_task_id": parent["id"],
            "root_task_id": parent["id"],
            "source_result_ids": [],
            "scope": "failed_subset_only",
        }
        child = Evaluation(
            dataset_id=parent_row.dataset_id,
            created_by="admin",
            status="completed",
            snapshot=snapshot,
            summary=parent_row.summary,
        )
        db.add(child)
        db.flush()
        child_id = child.id
    with Session() as db:
        before_count = len(db.scalars(select(Notification.id).where(Notification.recipient == "admin")).all())
    notifications.notify_evaluation_finished(child_id)
    with Session() as db:
        after_count = len(db.scalars(select(Notification.id).where(Notification.recipient == "admin")).all())
    assert after_count == before_count


def test_scheduler_pauses_plan_on_snapshot_generation_error(client, admin, monkeypatch):
    fast(client, admin)
    dataset = ds(client, admin, "snapshot-error-dataset")
    add_case(client, admin, dataset["id"])
    version = freeze(client, admin, dataset["id"])
    plan = create_plan(client, admin, dataset["id"], version["id"])
    due = datetime(2026, 4, 1, 9, 30)
    set_due(plan["id"], due)

    def fail_snapshot(*args, **kwargs):
        raise RuntimeError("secret-detail-must-not-leak")

    monkeypatch.setattr(scheduler, "_snapshot_for_run", fail_snapshot)
    assert scheduler.poll_once(clock=lambda: due) == []
    with Session() as db:
        schedule = db.get(RegressionSchedule, plan["id"])
        assert schedule.enabled is False
        assert schedule.next_run_at is None
        assert "快照" in schedule.disabled_reason
        assert "secret-detail-must-not-leak" not in schedule.disabled_reason
        assert db.scalar(select(Evaluation.id).where(Evaluation.dataset_id == dataset["id"])) is None
        paused = db.scalar(
            select(Notification).where(
                Notification.recipient == "admin",
                Notification.kind == "schedule_paused",
            )
        )
        assert paused is not None
        assert "secret-detail-must-not-leak" not in json.dumps(paused.payload, ensure_ascii=False)
