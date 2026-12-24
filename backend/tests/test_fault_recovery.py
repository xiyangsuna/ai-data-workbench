from datetime import timedelta

import pytest
from sqlalchemy import select, text

from app import jobs, services
from app.database import make_engine, migrate
from app.models import Job, Task, utcnow
from tests.conftest import drain


def test_queue_survives_api_restart(client):
    result = client.post("/api/v1/inspections/run")
    id = result.json()["id"]
    with client.app.state.session_factory() as db:
        assert db.get(Job, id).status == "queued"
    drain(client)
    assert client.get(f"/api/v1/jobs/{id}").json()["status"] == "succeeded"


def test_atomic_claim_and_active_object_deduplication(client):
    factory = client.app.state.session_factory
    with factory() as db:
        first = jobs.enqueue(db, "inspect", {}, "one", "test", active_key="inspection")
        second = jobs.enqueue(db, "inspect", {}, "two", "test", active_key="inspection")
        assert first.id == second.id
        db.commit()
    with factory() as db:
        first_id = jobs.claim(db, client.app.state.settings, "worker-one")
    with factory() as db:
        assert jobs.claim(db, client.app.state.settings, "worker-two") is None
        assert db.get(Job, first_id).owner == "worker-one"


def test_expired_lease_requeues_then_fails_boundedly(client):
    settings = client.app.state.settings
    with client.app.state.session_factory() as db:
        job = jobs.enqueue(db, "inspect", {}, "lease", "test")
        job.status = "running"
        job.owner = "old"
        job.lease_until = utcnow() - timedelta(seconds=1)
        job.attempts = 1
        db.commit()
        id = job.id
        jobs.recover_expired(db, settings)
        assert db.get(Job, id).status == "queued"
        job = db.get(Job, id)
        job.status = "running"
        job.attempts = settings.max_job_attempts
        job.lease_until = utcnow() - timedelta(seconds=1)
        db.commit()
        jobs.recover_expired(db, settings)
        assert db.get(Job, id).status == "failed" and db.get(Job, id).active_key is None


def test_idempotency_conflict_is_honest(client):
    with client.app.state.session_factory() as db:
        jobs.enqueue(db, "inspect", {}, "shared", "test")
        db.commit()
        with pytest.raises(services.ApiError, match=""):
            jobs.enqueue(db, "analyze", {"task_id": 1}, "shared", "test")


def test_real_clock_does_not_flag_future_task(imported):
    with imported.app.state.session_factory() as db:
        task = db.scalar(select(Task))
        task.scheduled_at = utcnow() + timedelta(days=1)
        assert services.evaluate_task(task, utcnow(), imported.app.state.settings) == []


def test_inspection_marks_failed_analysis_and_resolves_invalid(imported):
    with imported.app.state.session_factory() as db:
        task = db.scalar(select(Task))
        task.analysis_status = "analysis_failed"
        db.commit()
    result = imported.post("/api/v1/inspections/run")
    assert result.status_code == 202
    drain(imported)
    items = imported.get("/api/v1/incidents").json()["items"]
    assert any(i["incident_type"] == "analysis_failed" for i in items)
    id = next(i["id"] for i in items if i["incident_type"] == "analysis_failed")
    result = imported.post(
        f"/api/v1/incidents/{id}/resolve", json={"action": "mark_invalid"}
    )
    assert result.status_code == 202
    drain(imported)
    assert (
        imported.get("/api/v1/incidents", params={"status": "open"}).json()["total"]
        == 0
    )


def test_daily_quota_is_durable(client):
    settings = client.app.state.settings
    for _ in range(settings.daily_call_limit):
        jobs.reserve_call(client.app.state.engine, settings, "test-provider")
    with pytest.raises(services.ApiError) as error:
        jobs.reserve_call(client.app.state.engine, settings, "test-provider")
    assert error.value.code == "daily_call_limit"


def test_migration_preserves_legacy_rows(settings):
    engine = make_engine(settings)
    with engine.begin() as db:
        db.execute(
            text(
                "CREATE TABLE brand (id INTEGER PRIMARY KEY, name VARCHAR(120) NOT NULL UNIQUE)"
            )
        )
        db.execute(text("INSERT INTO brand (id,name) VALUES (1,'legacy-name')"))
    engine.dispose()
    migrate(settings)
    engine = make_engine(settings)
    with engine.connect() as db:
        assert db.execute(text("SELECT name,enabled FROM brand WHERE id=1")).one() == (
            "legacy-name",
            1,
        )
    engine.dispose()
