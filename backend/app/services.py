from __future__ import annotations

import hashlib
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import case, exists, func, select
from sqlalchemy.orm import Session, selectinload

from . import analyzer
from .connectors import get_collector
from .models import (
    AnalysisResult,
    Asset,
    Attempt,
    AuditLog,
    Brand,
    CollectionRecord,
    Connector,
    Incident,
    Intent,
    Job,
    MetricSnapshot,
    MonitorPlan,
    Platform,
    Task,
    utcnow,
)
from .providers import ProviderError
from .schemas import ImportRow, PlanBody


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, detail=None):
        self.status, self.code, self.message, self.detail = (
            status,
            code,
            message,
            detail,
        )


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def audit(
    db: Session,
    action: str,
    target_type: str,
    target_id,
    before=None,
    after=None,
    actor="system",
):
    db.add(
        AuditLog(
            actor=actor,
            action=action,
            target_type=target_type,
            target_id=str(target_id),
            before_json=before,
            after_json=after,
        )
    )


def task_state(task: Task) -> dict:
    return {
        key: getattr(task, key)
        for key in (
            "execution_status",
            "analysis_status",
            "health_flags",
            "current_attempt_id",
            "marked_invalid",
            "version",
        )
    }


def current_attempt(task: Task) -> Attempt | None:
    return next((a for a in task.attempts if a.id == task.current_attempt_id), None)


def current_analysis(task: Task) -> AnalysisResult | None:
    rows = [
        r
        for r in task.analyses
        if task.current_attempt_id is not None
        and r.attempt_id == task.current_attempt_id
    ]
    return max(rows, key=lambda r: r.id) if rows else None


def passed_analysis(task: Task) -> AnalysisResult | None:
    row = current_analysis(task)
    return (
        row
        if row and row.mode == "live" and row.validation_status == "passed"
        else None
    )


def is_valid_done(task: Task) -> bool:
    return (
        task.data_origin in {"official_api", "imported"}
        and not task.marked_invalid
        and task.execution_status == "collected"
        and task.analysis_status == "analyzed"
        and passed_analysis(task) is not None
        and "evidence_mismatch" not in (task.health_flags or [])
    )


def task_query(**filters):
    query = (
        select(Task)
        .join(Asset)
        .join(Platform)
        .where(Task.data_origin.in_(["official_api", "imported"]))
    )
    for name, column in {
        "brand_id": Asset.brand_id,
        "product_id": Asset.product_id,
        "platform": Platform.code,
        "execution_status": Task.execution_status,
        "analysis_status": Task.analysis_status,
    }.items():
        if filters.get(name) is not None and filters[name] != "":
            query = query.where(column == filters[name])
    if filters.get("date_from"):
        query = query.where(Task.business_date >= filters["date_from"])
    if filters.get("date_to"):
        query = query.where(Task.business_date <= filters["date_to"])
    if filters.get("health_flag"):
        query = query.where(
            exists(
                select(Incident.id).where(
                    Incident.task_id == Task.id,
                    Incident.status == "open",
                    Incident.incident_type == filters["health_flag"],
                )
            )
        )
    return query


def task_options(detail=False):
    options = [
        selectinload(Task.asset).selectinload(Asset.brand),
        selectinload(Task.asset).selectinload(Asset.product),
        selectinload(Task.platform),
        selectinload(Task.intent),
        selectinload(Task.incidents),
    ]
    if detail:
        options += [
            selectinload(Task.attempts).selectinload(Attempt.collection),
            selectinload(Task.analyses),
        ]
    else:
        options += [
            selectinload(Task.attempts).load_only(
                Attempt.id,
                Attempt.task_id,
                Attempt.attempt_no,
                Attempt.status,
                Attempt.failure_reason,
            ),
            selectinload(Task.analyses).load_only(
                AnalysisResult.id,
                AnalysisResult.attempt_id,
                AnalysisResult.mode,
                AnalysisResult.validation_status,
                AnalysisResult.brand_mentioned,
                AnalysisResult.recommended,
            ),
        ]
    return options


def get_task(db: Session, task_id: int) -> Task:
    task = db.scalar(
        select(Task).where(Task.id == task_id).options(*task_options(True))
    )
    if task is None:
        raise ApiError(404, "task_not_found", "任务不存在")
    return task


def paged_tasks(db, page=1, page_size=20, **filters):
    query = task_query(**filters)
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.scalars(
        query.options(*task_options())
        .order_by(Task.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    return {
        "items": [task_dict(t) for t in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


def overview(db: Session, **filters):
    ids = task_query(**filters).with_only_columns(Task.id).subquery()
    latest = (
        select(func.max(AnalysisResult.id))
        .where(AnalysisResult.attempt_id == Task.current_attempt_id)
        .correlate(Task)
        .scalar_subquery()
    )
    valid = (
        (Task.execution_status == "collected")
        & (Task.analysis_status == "analyzed")
        & (~Task.marked_invalid)
        & (AnalysisResult.mode == "live")
        & (AnalysisResult.validation_status == "passed")
    )
    columns = [
        func.count(Task.id).label("expected"),
        func.sum(
            case(
                (exists(select(Attempt.id).where(Attempt.task_id == Task.id)), 1),
                else_=0,
            )
        ).label("executed"),
        func.sum(case((Task.execution_status == "collected", 1), else_=0)).label(
            "collected"
        ),
        func.sum(case((AnalysisResult.id.is_not(None), 1), else_=0)).label("analyzed"),
        func.sum(case((valid, 1), else_=0)).label("valid_done"),
        func.sum(
            case(
                (
                    exists(
                        select(Incident.id).where(
                            Incident.task_id == Task.id, Incident.status == "open"
                        )
                    )
                    & (~Task.marked_invalid),
                    1,
                ),
                else_=0,
            )
        ).label("abnormal"),
        func.sum(case((valid & AnalysisResult.brand_mentioned, 1), else_=0)).label(
            "mentioned_count"
        ),
        func.sum(case((valid & AnalysisResult.recommended, 1), else_=0)).label(
            "recommended_count"
        ),
    ]
    base = (
        select(*columns)
        .select_from(Task)
        .join(ids, Task.id == ids.c.id)
        .outerjoin(AnalysisResult, AnalysisResult.id == latest)
    )

    def metrics(row):
        result = {
            key: int(row[key] or 0)
            for key in (
                "expected",
                "executed",
                "collected",
                "analyzed",
                "valid_done",
                "abnormal",
                "mentioned_count",
                "recommended_count",
            )
        }
        result["completion_rate"] = (
            round(result["valid_done"] / result["expected"], 4)
            if result["expected"]
            else None
        )
        result["mention_rate"] = (
            round(result["mentioned_count"] / result["valid_done"], 4)
            if result["valid_done"]
            else None
        )
        result["recommended_rate"] = (
            round(result["recommended_count"] / result["valid_done"], 4)
            if result["valid_done"]
            else None
        )
        return result

    result = metrics(db.execute(base).mappings().one())
    result["by_platform"] = [
        {"platform": r["code"], "platform_name": r["name"], **metrics(r)}
        for r in db.execute(
            base.add_columns(Platform.code, Platform.name)
            .join(Platform, Platform.id == Task.platform_id)
            .group_by(Platform.code, Platform.name)
        ).mappings()
    ]
    result["by_brand"] = [
        {"brand_id": r["brand_id"], "brand_name": r["brand_name"], **metrics(r)}
        for r in db.execute(
            base.add_columns(Brand.id.label("brand_id"), Brand.name.label("brand_name"))
            .join(Asset, Asset.id == Task.asset_id)
            .join(Brand, Brand.id == Asset.brand_id)
            .group_by(Brand.id, Brand.name)
        ).mappings()
    ]
    result["metric_notes"] = {
        "completion_rate": "有效完成 / 应有任务",
        "mention_rate": "提及的有效完成 / 有效完成",
        "recommended_rate": "推荐的有效完成 / 有效完成",
        "source": "只统计官方 API 与用户导入记录；导入真实性未经独立认证；旧模拟记录排除",
    }
    return result


def analysis_dict(r):
    return {
        "id": r.id,
        "attempt_id": r.attempt_id,
        "summary": r.summary,
        "brand_mentioned": r.brand_mentioned,
        "recommended": r.recommended,
        "evidence_text": r.evidence_text,
        "citation_urls": r.citation_urls,
        "risk_flags": r.risk_flags,
        "model_name": r.model_name,
        "prompt_version": r.prompt_version,
        "mode": r.mode,
        "validation_status": r.validation_status,
        "validation_errors": r.validation_errors,
        "usage": r.usage_json,
        "created_at": r.created_at,
    }


def attempt_dict(a):
    c = a.collection
    return {
        "id": a.id,
        "attempt_no": a.attempt_no,
        "status": a.status,
        "started_at": a.started_at,
        "finished_at": a.finished_at,
        "failure_reason": a.failure_reason,
        "ignored": a.ignored,
        "raw_answer": c.raw_answer if c else None,
        "citation_urls": c.citation_urls if c else [],
        "source_kind": c.source_kind if c else None,
        "source_label": c.source_label if c else None,
        "source_url": c.source_url if c else None,
        "provider_model": c.provider_model if c else None,
        "provider_response_id": c.provider_response_id if c else None,
        "collected_at": c.collected_at if c else None,
        "latency_ms": c.latency_ms if c else None,
        "usage": c.usage_json if c else {},
    }


def task_dict(task, detail=False):
    passed = passed_analysis(task)
    failures = [a.failure_reason for a in task.attempts if a.failure_reason]
    out = {
        "id": task.id,
        "task_key": task.task_key,
        "asset_id": task.asset_id,
        "asset_name": task.asset.name,
        "brand_id": task.asset.brand_id,
        "brand_name": task.asset.brand.name,
        "product_id": task.asset.product_id,
        "product_name": task.asset.product.name if task.asset.product else None,
        "platform": task.platform.code,
        "platform_name": task.platform.name,
        "question_text": task.intent.question_text,
        "business_date": task.business_date,
        "data_origin": task.data_origin,
        "scheduled_at": task.scheduled_at,
        "deadline_at": task.deadline_at,
        **task_state(task),
        "attempt_count": len(task.attempts),
        "last_failure_reason": failures[-1] if failures else None,
        "valid_done": is_valid_done(task),
        "brand_mentioned": passed.brand_mentioned if passed else None,
        "recommended": passed.recommended if passed else None,
    }
    if detail:
        cur = current_attempt(task)
        out.update(
            {
                "raw_answer": cur.collection.raw_answer
                if cur and cur.collection
                else None,
                "citation_urls": cur.collection.citation_urls
                if cur and cur.collection
                else [],
                "current_analysis": analysis_dict(current_analysis(task))
                if current_analysis(task)
                else None,
                "analyses": [analysis_dict(r) for r in task.analyses],
                "attempts": [attempt_dict(a) for a in task.attempts],
                "incidents": [incident_dict(i) for i in task.incidents],
            }
        )
    return out


def incident_dict(i):
    return {
        "id": i.id,
        "task_id": i.task_id,
        "incident_type": i.incident_type,
        "scope_key": i.scope_key,
        "detail": i.detail_json,
        "status": i.status,
        "detected_at": i.detected_at,
        "resolved_at": i.resolved_at,
        "resolution_action": i.resolution_action,
    }


def ensure_platform(db, settings, code):
    platform = db.scalar(select(Platform).where(Platform.code == code))
    connector = (
        db.scalar(select(Connector).where(Connector.platform_id == platform.id))
        if platform
        else None
    )
    key, model = settings.provider(code)
    if not platform or not connector or not connector.enabled or not key or not model:
        raise ApiError(409, "platform_not_ready", f"平台 {code} 未配置或未启用")
    return platform


def next_schedule(settings, schedule_time, now=None):
    now = now or utcnow()
    local = now.replace(tzinfo=timezone.utc).astimezone(
        ZoneInfo(settings.business_timezone)
    )
    scheduled = datetime.combine(
        local.date(), time.fromisoformat(schedule_time), local.tzinfo
    )
    if scheduled <= local:
        scheduled += timedelta(days=1)
    return scheduled.astimezone(timezone.utc).replace(tzinfo=None)


def validate_plan(db, settings, body: PlanBody):
    count = len(body.asset_ids) * len(body.intent_ids) * len(body.platform_codes)
    if count > settings.max_batch_tasks:
        raise ApiError(
            422, "batch_too_large", f"每批最多 {settings.max_batch_tasks} 个任务"
        )
    for cls, ids in ((Asset, body.asset_ids), (Intent, body.intent_ids)):
        if db.scalar(
            select(func.count())
            .select_from(cls)
            .where(cls.id.in_(ids), cls.enabled.is_(True))
        ) != len(ids):
            raise ApiError(
                422, "invalid_plan_reference", "计划引用了不存在或禁用的资产/问题"
            )
    for code in body.platform_codes:
        ensure_platform(db, settings, code)
    if not settings.live_configured:
        raise ApiError(409, "analysis_not_configured", "请先在服务器配置真实分析接口")
    return count


def generate_plan(db, settings, plan: MonitorPlan, now=None):
    from .jobs import enqueue

    now = now or utcnow()
    body = PlanBody(
        name=plan.name,
        asset_ids=plan.asset_ids,
        intent_ids=plan.intent_ids,
        platform_codes=plan.platform_codes,
        schedule_time=plan.schedule_time,
        enabled=plan.enabled,
    )
    validate_plan(db, settings, body)
    business_date = (
        now.replace(tzinfo=timezone.utc)
        .astimezone(ZoneInfo(settings.business_timezone))
        .date()
    )
    deadline = (
        datetime.combine(
            business_date + timedelta(days=2),
            time(12),
            ZoneInfo(settings.business_timezone),
        )
        .astimezone(timezone.utc)
        .replace(tzinfo=None)
    )
    created = 0
    for asset_id in plan.asset_ids:
        for intent_id in plan.intent_ids:
            for code in plan.platform_codes:
                platform = ensure_platform(db, settings, code)
                key = f"api:{asset_id}:{intent_id}:{platform.id}:{business_date}"
                task = db.scalar(select(Task).where(Task.task_key == key))
                if task is None:
                    task = Task(
                        task_key=key,
                        asset_id=asset_id,
                        intent_id=intent_id,
                        platform_id=platform.id,
                        business_date=business_date,
                        data_origin="official_api",
                        scheduled_at=now,
                        deadline_at=deadline,
                        plan_id=plan.id,
                    )
                    db.add(task)
                    db.flush()
                    enqueue(
                        db,
                        "collect",
                        {"task_id": task.id, "platform": code},
                        f"collect:{key}",
                        plan.actor,
                        active_key=f"task:{task.id}",
                        scheduled_at=now,
                    )
                    created += 1
    audit(
        db,
        "execute_plan",
        "plan",
        plan.id,
        after={"created": created, "business_date": business_date.isoformat()},
        actor=plan.actor,
    )
    return {"created": created, "business_date": business_date.isoformat()}


def validate_import_references(db, row):
    asset, intent = db.get(Asset, row.asset_id), db.get(Intent, row.intent_id)
    if not asset or not asset.enabled or not intent or not intent.enabled:
        raise ApiError(422, "invalid_import_reference", "资产或问题不存在/已禁用")
    if not db.scalar(select(Platform.id).where(Platform.code == row.platform)):
        raise ApiError(422, "invalid_import_platform", "平台不存在")
    if row.collected_at > datetime.now(timezone.utc) + timedelta(minutes=5):
        raise ApiError(422, "future_collection_time", "采集时间不能在未来")


def import_answers(db, settings, rows, actor, analyze=False):
    from .jobs import enqueue

    models = [ImportRow.model_validate(r) for r in rows]
    for row in models:
        validate_import_references(db, row)
    created = duplicates = 0
    for row in models:
        canonical = row.model_dump_json()
        key = f"import:{_hash(canonical)}"
        if db.scalar(select(Task.id).where(Task.task_key == key)):
            duplicates += 1
            continue
        platform = db.scalar(select(Platform).where(Platform.code == row.platform))
        task = Task(
            task_key=key,
            asset_id=row.asset_id,
            intent_id=row.intent_id,
            platform_id=platform.id,
            business_date=row.business_date,
            execution_status="collected",
            data_origin="imported",
            scheduled_at=utcnow(),
            deadline_at=datetime.combine(
                row.business_date + timedelta(days=2),
                time(12),
                ZoneInfo(settings.business_timezone),
            )
            .astimezone(timezone.utc)
            .replace(tzinfo=None),
        )
        db.add(task)
        db.flush()
        attempt = Attempt(
            task_id=task.id,
            attempt_no=1,
            status="succeeded",
            started_at=row.collected_at.astimezone(timezone.utc).replace(tzinfo=None),
            finished_at=row.collected_at.astimezone(timezone.utc).replace(tzinfo=None),
            content_hash=_hash(row.raw_answer),
            idempotency_key=key,
        )
        db.add(attempt)
        db.flush()
        db.add(
            CollectionRecord(
                attempt_id=attempt.id,
                raw_answer=row.raw_answer,
                citation_urls=row.citation_urls,
                collected_at=attempt.finished_at,
                source_kind="imported",
                source_label=row.source_label,
                source_url=row.source_url,
                provider_model=row.provider_model,
                source_snapshot_hash=_hash(canonical),
            )
        )
        task.current_attempt_id = attempt.id
        if analyze:
            enqueue(
                db,
                "analyze",
                {"task_id": task.id, "platform": "analysis"},
                f"analyze:{key}",
                actor,
                active_key=f"task:{task.id}",
            )
        created += 1
    audit(
        db,
        "import_answers",
        "import",
        _hash(str(rows))[:16],
        after={
            "created": created,
            "duplicates": duplicates,
            "analysis_queued": created if analyze else 0,
        },
        actor=actor,
    )
    db.commit()
    return {
        "created": created,
        "duplicates": duplicates,
        "analysis_queued": created if analyze else 0,
    }


def check_ownership(db, job_id, owner):
    if job_id and owner:
        job = db.scalar(
            select(Job)
            .where(Job.id == job_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if (
            job is None
            or job.owner != owner
            or job.status != "running"
            or job.lease_until < utcnow()
        ):
            raise ApiError(409, "lease_lost", "执行租约已失效，拒绝写入过期结果")


def run_analysis(
    db, settings, task, actor="system", charge=None, job_id=None, owner=None
):
    cur = current_attempt(task)
    if cur is None or not cur.collection:
        raise ApiError(409, "no_raw_answer", "任务尚无原始回答")
    if task.data_origin not in {"official_api", "imported"}:
        raise ApiError(409, "legacy_data", "历史模拟/未知来源数据不可用于真实分析")
    before, attempt_id = task_state(task), cur.id
    raw, citations, asset_name, brand_name, question = (
        cur.collection.raw_answer,
        cur.collection.citation_urls,
        task.asset.name,
        task.asset.brand.name,
        task.intent.question_text,
    )
    task.analysis_status = "analyzing"
    task.version += 1
    db.commit()
    try:
        output = analyzer.live_analyze(
            settings, raw, asset_name, brand_name, question, citations, charge
        )
    except ProviderError as exc:
        check_ownership(db, job_id, owner)
        row = AnalysisResult(
            task_id=task.id,
            attempt_id=attempt_id,
            model_name=settings.llm_model,
            prompt_version=analyzer.PROMPT_VERSION,
            mode="live",
            validation_status="failed",
            validation_errors=[exc.code],
            input_hash=_hash(raw),
        )
        db.add(row)
        task.analysis_status = "analysis_failed"
        task.health_flags = list(set(task.health_flags or []) | {"analysis_failed"})
        task.version += 1
        audit(db, "analysis_failed", "task", task.id, before, task_state(task), actor)
        db.commit()
        raise ApiError(
            502, exc.code, "真实模型分析失败，原文已保留", {"analysis_id": row.id}
        )
    check_ownership(db, job_id, owner)
    if task.current_attempt_id != attempt_id:
        raise ApiError(409, "input_changed", "原始回答已更新，请重新分析")
    errors = analyzer.validate_output(output.raw_output, raw, citations)
    row = AnalysisResult(
        task_id=task.id,
        attempt_id=attempt_id,
        summary=output.summary,
        brand_mentioned=output.brand_mentioned,
        recommended=output.recommended,
        evidence_text=output.evidence_text,
        citation_urls=output.citation_urls,
        risk_flags=output.risk_flags,
        model_name=output.model_name,
        mode="live",
        prompt_version=analyzer.PROMPT_VERSION,
        validation_status="failed" if errors else "passed",
        validation_errors=errors,
        input_hash=_hash(raw),
        raw_output=output.raw_output,
        usage_json=output.usage,
    )
    db.add(row)
    task.analysis_status = "evidence_invalid" if errors else "analyzed"
    task.health_flags = [
        f
        for f in task.health_flags or []
        if f not in {"analysis_failed", "analysis_missing", "evidence_mismatch"}
    ]
    if errors:
        task.health_flags += ["evidence_mismatch"]
    task.version += 1
    audit(db, "analyze", "task", task.id, before, task_state(task), actor)
    db.commit()
    return {
        "analysis_id": row.id,
        "validation_status": row.validation_status,
        "validation_errors": errors,
    }


def run_retry_collect(
    db, settings, task, actor="system", charge=None, job_id=None, owner=None
):
    if task.data_origin != "official_api":
        raise ApiError(
            409,
            "collection_not_applicable",
            "导入记录不能冒充官方 API 补采，请重新导入或重解析",
        )
    ensure_platform(db, settings, task.platform.code)
    if task.execution_status == "collected":
        if job_id and any(
            a.job_id == job_id and a.status == "succeeded" for a in task.attempts
        ):
            return (
                run_analysis(db, settings, task, actor, charge, job_id, owner)
                if not is_valid_done(task)
                else {"task_id": task.id, "valid_done": True}
            )
        raise ApiError(409, "already_collected", "已采集成功，请使用重新分析")
    before = task_state(task)
    for previous in task.attempts:
        if previous.status == "running":
            previous.status, previous.finished_at, previous.failure_reason = (
                "failed",
                utcnow(),
                "interrupted_execution",
            )
    attempt = Attempt(
        task_id=task.id,
        attempt_no=max((a.attempt_no for a in task.attempts), default=0) + 1,
        status="running",
        started_at=utcnow(),
        job_id=job_id,
    )
    db.add(attempt)
    task.execution_status = "running"
    task.version += 1
    code = task.platform.code
    db.commit()
    try:
        collected = get_collector(code, settings).collect(task, charge)
    except ProviderError as exc:
        check_ownership(db, job_id, owner)
        attempt.status, attempt.finished_at, attempt.failure_reason = (
            "failed",
            utcnow(),
            exc.code,
        )
        task.execution_status = "collect_failed"
        task.health_flags = list(set(task.health_flags or []) | {"collect_failed"})
        audit(db, "collect_failed", "task", task.id, before, task_state(task), actor)
        db.commit()
        raise ApiError(502, exc.code, "真实平台采集失败", {"attempt_id": attempt.id})
    check_ownership(db, job_id, owner)
    attempt.status, attempt.finished_at, attempt.content_hash = (
        "succeeded",
        utcnow(),
        _hash(collected.raw_answer),
    )
    db.add(
        CollectionRecord(
            attempt_id=attempt.id,
            raw_answer=collected.raw_answer,
            citation_urls=collected.citation_urls,
            collected_at=attempt.finished_at,
            source_kind="official_api",
            source_label=code,
            provider_model=collected.model,
            provider_response_id=collected.response_id,
            latency_ms=collected.latency_ms,
            usage_json=collected.usage,
            source_snapshot_hash=_hash(collected.raw_answer),
        )
    )
    task.current_attempt_id = attempt.id
    task.execution_status, task.analysis_status = "collected", "not_started"
    task.health_flags = [
        f
        for f in task.health_flags or []
        if f not in {"missing", "collect_failed", "stuck", "overdue"}
    ]
    audit(db, "collect", "task", task.id, before, task_state(task), actor)
    db.commit()
    db.expire(task, ["attempts"])
    return {
        "attempt_id": attempt.id,
        **run_analysis(db, settings, task, actor, charge, job_id, owner),
    }


def evaluate_task(task, as_of, settings):
    if (
        task.marked_invalid
        or task.data_origin not in {"official_api", "imported"}
        or task.scheduled_at
        and task.scheduled_at > as_of
    ):
        return []
    found = []
    cur = current_attempt(task)
    if (
        not task.attempts
        and task.scheduled_at
        and as_of > task.scheduled_at + timedelta(minutes=5)
    ):
        found.append(("missing", {"scheduled_at": task.scheduled_at.isoformat()}))
    if task.execution_status == "collect_failed":
        found.append(
            (
                "collect_failed",
                {
                    "failure_reason": task.attempts[-1].failure_reason
                    if task.attempts
                    else None
                },
            )
        )
    if (
        any(
            a.status in {"running", "stuck"}
            and a.started_at
            and as_of - a.started_at
            > timedelta(minutes=settings.stuck_threshold_minutes)
            for a in task.attempts
        )
        and task.execution_status != "collected"
    ):
        found.append(("stuck", {"threshold_minutes": settings.stuck_threshold_minutes}))
    hashes = [
        a.content_hash
        for a in task.attempts
        if a.status == "succeeded" and not a.ignored and a.content_hash
    ]
    if len(hashes) != len(set(hashes)):
        found.append(("duplicate_attempt", {"reason": "重复成功记录"}))
    analysis = current_analysis(task)
    if (
        cur
        and cur.collection
        and not analysis
        and cur.finished_at
        and as_of - cur.finished_at > timedelta(hours=24)
    ):
        found.append(("analysis_missing", {}))
    if task.analysis_status == "analysis_failed":
        found.append(
            (
                "analysis_failed",
                {"errors": analysis.validation_errors if analysis else []},
            )
        )
    if task.analysis_status == "evidence_invalid":
        found.append(
            (
                "evidence_mismatch",
                {"errors": analysis.validation_errors if analysis else []},
            )
        )
    if task.deadline_at and as_of >= task.deadline_at and not is_valid_done(task):
        found.append(
            (
                "overdue",
                {"deadline": task.deadline_at.isoformat(), "delivery_risk": True},
            )
        )
    return found


def run_inspection(db, settings, actor="system"):
    now, count, by_type, last_id = utcnow(), 0, {}, 0
    while True:
        tasks = list(
            db.scalars(
                task_query()
                .where(Task.id > last_id)
                .options(*task_options(True))
                .order_by(Task.id)
                .limit(200)
            )
        )
        if not tasks:
            break
        for task in tasks:
            found = dict(evaluate_task(task, now, settings))
            task.health_flags = list(found)
            for incident in task.incidents:
                if incident.status == "open" and incident.incident_type not in found:
                    (
                        incident.status,
                        incident.resolved_at,
                        incident.resolution_action,
                    ) = "resolved", now, "auto_verified"
            for typ, detail in found.items():
                current = next(
                    (
                        i
                        for i in task.incidents
                        if i.status == "open" and i.incident_type == typ
                    ),
                    None,
                )
                if current is None:
                    db.add(
                        Incident(
                            task_id=task.id,
                            incident_type=typ,
                            detail_json=detail,
                            detected_at=now,
                        )
                    )
                else:
                    current.detail_json = detail
                by_type[typ] = by_type.get(typ, 0) + 1
            count += 1
        last_id = tasks[-1].id
        db.flush()
    for snapshot in db.scalars(
        select(MetricSnapshot).where(MetricSnapshot.source == "computed")
    ):
        value = overview(
            db,
            platform=snapshot.scope_key.split(":", 1)[1]
            if snapshot.scope_key.startswith("platform:")
            else None,
        ).get(snapshot.metric_name)
        key = f"{snapshot.scope_key}:{snapshot.metric_name}"
        incident = db.scalar(
            select(Incident).where(Incident.scope_key == key, Incident.status == "open")
        )
        if value is not None and abs(float(value) - snapshot.metric_value) > 1e-9:
            if not incident:
                db.add(
                    Incident(
                        incident_type="snapshot_mismatch",
                        scope_key=key,
                        detail_json={
                            "scope_key": snapshot.scope_key,
                            "metric_name": snapshot.metric_name,
                            "snapshot_value": snapshot.metric_value,
                            "computed_value": value,
                        },
                        detected_at=now,
                    )
                )
            by_type["snapshot_mismatch"] = by_type.get("snapshot_mismatch", 0) + 1
        elif incident:
            incident.status, incident.resolved_at, incident.resolution_action = (
                "resolved",
                now,
                "auto_verified",
            )
    audit(
        db,
        "run_inspection",
        "inspection",
        now.isoformat(),
        after={"tasks": count, "by_type": by_type},
        actor=actor,
    )
    db.commit()
    return {"as_of": now.isoformat(), "tasks": count, "by_type": by_type}


def resolve_incident(
    db,
    settings,
    incident_id,
    action,
    actor="system",
    charge=None,
    job_id=None,
    owner=None,
):
    incident = db.get(Incident, incident_id)
    if not incident:
        raise ApiError(404, "incident_not_found", "异常不存在")
    if incident.status != "open":
        raise ApiError(409, "incident_resolved", "异常已关闭")
    task = get_task(db, incident.task_id) if incident.task_id else None
    before = task_state(task) if task else incident.detail_json
    if action == "resync_snapshot" and incident.incident_type == "snapshot_mismatch":
        detail = incident.detail_json
        snapshot = db.scalar(
            select(MetricSnapshot).where(
                MetricSnapshot.scope_key == detail["scope_key"],
                MetricSnapshot.metric_name == detail["metric_name"],
            )
        )
        value = overview(
            db,
            platform=detail["scope_key"].split(":", 1)[1]
            if detail["scope_key"].startswith("platform:")
            else None,
        ).get(detail["metric_name"])
        if snapshot is None or value is None:
            raise ApiError(409, "snapshot_unavailable", "快照或指标不可用")
        snapshot.metric_value, snapshot.computed_at = value, utcnow()
    elif task and action == "mark_invalid":
        if incident.incident_type == "duplicate_attempt":
            seen = set()
            for attempt in task.attempts:
                if attempt.status == "succeeded" and attempt.content_hash:
                    attempt.ignored = attempt.content_hash in seen
                    seen.add(attempt.content_hash)
        else:
            task.marked_invalid = True
    elif task and action == "retry_collect":
        run_retry_collect(db, settings, task, actor, charge, job_id, owner)
    elif task and action == "reparse":
        run_analysis(db, settings, task, actor, charge, job_id, owner)
    else:
        raise ApiError(409, "action_not_applicable", "修复动作不适用于此异常")
    if task:
        findings = dict(evaluate_task(task, utcnow(), settings))
        task.health_flags = list(findings)
        for other in task.incidents:
            if other.status == "open" and other.incident_type not in findings:
                other.status, other.resolved_at, other.resolution_action = (
                    "resolved",
                    utcnow(),
                    action,
                )
    else:
        incident.status, incident.resolved_at, incident.resolution_action = (
            "resolved",
            utcnow(),
            action,
        )
    after = task_state(task) if task else {"metric_value": snapshot.metric_value}
    audit(db, "resolve_incident", "incident", incident.id, before, after, actor)
    db.commit()
    return {
        "incident_id": incident.id,
        "status": incident.status,
        "before": before,
        "after": after,
    }
