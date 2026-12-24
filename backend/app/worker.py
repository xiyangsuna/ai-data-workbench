from __future__ import annotations

import logging
import signal
import threading
import uuid

from sqlalchemy import update
from sqlalchemy.orm import sessionmaker

from . import jobs, services
from .config import Settings
from .database import initialize_platforms, make_engine, migrate
from .models import Job, utcnow

LOG = logging.getLogger("workbench.worker")


def dispatch(db, settings, job, owner):
    from .services import get_task

    def charge():
        from .providers import ProviderError

        try:
            jobs.reserve_call(
                db.bind, settings, job.payload_json.get("platform", "analysis")
            )
        except services.ApiError as exc:
            raise ProviderError(exc.code)

    args = job.payload_json
    if job.job_type == "collect":
        task = get_task(db, args["task_id"])
        if task.execution_status == "collected":
            return services.run_analysis(
                db, settings, task, job.actor, charge, job.id, owner
            )
        return services.run_retry_collect(
            db, settings, task, job.actor, charge, job.id, owner
        )
    if job.job_type == "analyze":
        return services.run_analysis(
            db,
            settings,
            get_task(db, args["task_id"]),
            job.actor,
            charge,
            job.id,
            owner,
        )
    if job.job_type == "import":
        return services.import_answers(
            db, settings, args["rows"], job.actor, args["analyze"]
        )
    if job.job_type == "inspect":
        return services.run_inspection(db, settings, job.actor)
    if job.job_type == "resolve":
        return services.resolve_incident(
            db,
            settings,
            args["incident_id"],
            args["action"],
            job.actor,
            charge,
            job.id,
            owner,
        )
    raise services.ApiError(422, "unknown_job_type", "未知任务类型")


def execute(engine, settings, job_id, owner):
    stopped = threading.Event()

    def keep_alive():
        while not stopped.wait(max(1, settings.lease_seconds / 3)):
            try:
                jobs.heartbeat(engine, settings, owner, job_id)
            except Exception:
                LOG.error("heartbeat_failed job_id=%s", job_id)

    thread = threading.Thread(target=keep_alive, daemon=True)
    thread.start()
    result, error = None, None
    try:
        with sessionmaker(bind=engine, expire_on_commit=False)() as db:
            job = db.get(Job, job_id)
            result = dispatch(db, settings, job, owner)
            if result.get("validation_status") == "failed":
                error = "evidence_validation_failed"
            elif job.job_type == "resolve" and result.get("status") != "resolved":
                error = "incident_still_open"
    except services.ApiError as exc:
        error, result = exc.code, {"message": exc.message, "detail": exc.detail}
    except Exception:
        error = "execution_failed"
        LOG.error("execution_failed job_id=%s", job_id)
    finally:
        stopped.set()
        thread.join(timeout=5)
    with sessionmaker(bind=engine)() as db:
        db.execute(
            update(Job)
            .where(
                Job.id == job_id,
                Job.owner == owner,
                Job.status == "running",
                Job.lease_until >= utcnow(),
            )
            .values(
                status="failed" if error else "succeeded",
                error=error,
                result_json=result,
                progress=100,
                finished_at=utcnow(),
                active_key=None,
                lease_until=None,
                owner=None,
            )
        )
        db.commit()


def run_once(engine, settings, owner="worker-once", scheduling=True):
    jobs.heartbeat(engine, settings, owner)
    with sessionmaker(bind=engine, expire_on_commit=False)() as db:
        if scheduling:
            try:
                jobs.schedule(db, settings)
            except Exception:
                db.rollback()
                LOG.error("schedule_failed")
        job_id = jobs.claim(db, settings, owner)
    if job_id:
        execute(engine, settings, job_id, owner)
    return job_id


def main():
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s"
    )
    settings = Settings.from_env()
    if settings.auto_migrate:
        migrate(settings)
    engine = make_engine(settings)
    initialize_platforms(engine)
    owner, stopped = f"worker-{uuid.uuid4().hex}", threading.Event()
    signal.signal(signal.SIGINT, lambda *_: stopped.set())
    signal.signal(signal.SIGTERM, lambda *_: stopped.set())
    LOG.info("worker_started owner=%s", owner)
    while not stopped.is_set():
        try:
            active = run_once(engine, settings, owner)
        except Exception:
            LOG.error("worker_tick_failed")
            active = None
        if not active:
            stopped.wait(settings.worker_poll_seconds)
    engine.dispose()


if __name__ == "__main__":
    main()
