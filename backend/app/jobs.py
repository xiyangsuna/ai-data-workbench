from __future__ import annotations

import hashlib
import uuid
from datetime import timedelta, timezone

from sqlalchemy import func, select, text, update
from sqlalchemy.orm import sessionmaker

from .models import CallQuota, Job, MonitorPlan, WorkerHeartbeat, utcnow
from .services import ApiError


def job_dict(job):
    return {
        "id": job.id,
        "job_id": job.id,
        "job_type": job.job_type,
        "status": job.status,
        "progress": job.progress,
        "result": job.result_json,
        "error": job.error,
        "created_at": job.created_at,
        "finished_at": job.finished_at,
        "scheduled_at": job.scheduled_at,
        "attempts": job.attempts,
        "actor": job.actor,
    }


def enqueue(db, kind, payload, key, actor, active_key=None, scheduled_at=None):
    if key and len(key) > 300:
        raise ApiError(422, "invalid_idempotency_key", "幂等键过长")
    if key:
        existing = db.scalar(select(Job).where(Job.idempotency_key == key))
        if existing:
            if existing.job_type != kind or existing.payload_json != payload:
                raise ApiError(409, "idempotency_key_conflict", "幂等键已用于不同参数")
            return existing
    if active_key:
        existing = db.scalar(select(Job).where(Job.active_key == active_key))
        if existing:
            if existing.job_type == kind and existing.payload_json == payload:
                return existing
            raise ApiError(409, "task_busy", "同一业务对象已有执行中的任务")
    job = Job(
        id=f"job_{uuid.uuid4().hex}",
        job_type=kind,
        payload_json=payload,
        idempotency_key=key,
        active_key=active_key,
        actor=actor,
        scheduled_at=scheduled_at or utcnow(),
    )
    db.add(job)
    db.flush()
    return job


def recover_expired(db, settings):
    now = utcnow()
    for job in db.scalars(
        select(Job)
        .where(Job.status == "running", Job.lease_until < now)
        .with_for_update(skip_locked=True)
    ):
        if job.attempts >= settings.max_job_attempts:
            job.status, job.error, job.finished_at, job.active_key = (
                "failed",
                "execution_lease_expired",
                now,
                None,
            )
        else:
            job.status, job.scheduled_at = "queued", now
        job.owner, job.lease_until = None, None
    db.commit()


def claim(db, settings, owner):
    now = utcnow()
    recover_expired(db, settings)
    query = (
        select(Job)
        .where(Job.status == "queued", Job.scheduled_at <= now)
        .order_by(Job.scheduled_at, Job.created_at)
        .with_for_update(skip_locked=True)
        .limit(30)
    )
    for job in db.scalars(query):
        platform = job.payload_json.get("platform")
        if platform:
            if db.bind.dialect.name == "postgresql":
                key = int.from_bytes(
                    hashlib.sha256(platform.encode()).digest()[:8], "big"
                ) % (2**63)
                if not db.scalar(
                    text("SELECT pg_try_advisory_xact_lock(:key)"), {"key": key}
                ):
                    continue
            running = db.scalar(
                select(func.count())
                .select_from(Job)
                .where(
                    Job.status == "running",
                    Job.payload_json["platform"].as_string() == platform,
                )
            )
            if running >= settings.platform_concurrency:
                continue
        result = db.execute(
            update(Job)
            .where(Job.id == job.id, Job.status == "queued")
            .values(
                status="running",
                owner=owner,
                lease_until=now + timedelta(seconds=settings.lease_seconds),
                attempts=Job.attempts + 1,
                progress=10,
            )
        )
        if result.rowcount:
            job_id = job.id
            db.commit()
            return job_id
    db.commit()
    return None


def heartbeat(engine, settings, owner, job_id=None):
    with sessionmaker(bind=engine)() as db:
        now = utcnow()
        row = db.get(WorkerHeartbeat, owner)
        if row:
            row.last_seen = now
        else:
            db.add(WorkerHeartbeat(id=owner, last_seen=now))
        if job_id:
            db.execute(
                update(Job)
                .where(Job.id == job_id, Job.owner == owner, Job.status == "running")
                .values(lease_until=now + timedelta(seconds=settings.lease_seconds))
            )
        db.commit()


def reserve_call(engine, settings, provider):
    from zoneinfo import ZoneInfo

    business_date = (
        utcnow()
        .replace(tzinfo=timezone.utc)
        .astimezone(ZoneInfo(settings.business_timezone))
        .date()
    )
    with sessionmaker(bind=engine)() as db:
        if db.bind.dialect.name == "postgresql":
            from sqlalchemy.dialects.postgresql import insert
        else:
            from sqlalchemy.dialects.sqlite import insert
        db.execute(
            insert(CallQuota)
            .values(provider=provider, business_date=business_date, calls=0)
            .on_conflict_do_nothing(index_elements=["provider", "business_date"])
        )
        result = db.execute(
            update(CallQuota)
            .where(
                CallQuota.provider == provider,
                CallQuota.business_date == business_date,
                CallQuota.calls < settings.daily_call_limit,
            )
            .values(calls=CallQuota.calls + 1)
        )
        if not result.rowcount:
            raise ApiError(429, "daily_call_limit", "已达到每日调用上限")
        db.commit()


def schedule(db, settings):
    from .services import generate_plan, next_schedule

    now = utcnow()
    plans = list(
        db.scalars(
            select(MonitorPlan)
            .where(MonitorPlan.enabled.is_(True), MonitorPlan.next_run_at <= now)
            .with_for_update(skip_locked=True)
            .limit(20)
        )
    )
    for plan in plans:
        try:
            generate_plan(db, settings, plan, now)
        except ApiError as exc:
            plan.last_error = exc.message
        else:
            plan.last_error = None
        plan.next_run_at = next_schedule(settings, plan.schedule_time, now)
    slot = int(now.timestamp()) // (settings.inspection_minutes * 60)
    enqueue(
        db,
        "inspect",
        {},
        f"scheduled-inspection:{slot}",
        "system",
        active_key="inspection",
    )
    db.commit()
