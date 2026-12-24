from __future__ import annotations

import csv
import io
import logging
import os
import re
import time
import uuid
from contextlib import asynccontextmanager
from datetime import date, timedelta

from fastapi import (
    Depends,
    FastAPI,
    File,
    Form,
    Header,
    Query,
    Request,
    UploadFile,
)
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from sqlalchemy import delete, func, inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from . import auth, jobs, services
from .config import Settings
from .database import PLATFORMS, initialize_platforms, make_engine, migrate
from .imports import parse_import
from .models import (
    Asset,
    AuditLog,
    Brand,
    CallQuota,
    Connector,
    Incident,
    Intent,
    Job,
    MonitorPlan,
    Platform,
    Product,
    Task,
    User,
    UserSession,
    WorkerHeartbeat,
    utcnow,
)
from .schemas import (
    AssetBody,
    BrandBody,
    ConnectorBody,
    ExecuteBody,
    IntentBody,
    LoginBody,
    PlanBody,
    ProductBody,
    ResolveBody,
    UserBody,
    UserUpdate,
)

LOG = logging.getLogger("workbench.api")


def create_app(settings: Settings | None = None):
    settings = settings or Settings.from_env()
    engine = make_engine(settings)
    factory = sessionmaker(bind=engine, expire_on_commit=False)

    @asynccontextmanager
    async def lifespan(app):
        if settings.auto_migrate:
            migrate(settings)
        if not inspect(engine).has_table("user_account"):
            raise RuntimeError(
                "Database is not migrated. Run python -m app.cli migrate first"
            )
        initialize_platforms(engine)
        yield
        engine.dispose()

    app = FastAPI(
        title="AI 数据工作台",
        version="2.0.0",
        lifespan=lifespan,
        docs_url=None if settings.environment == "production" else "/docs",
        redoc_url=None,
    )
    app.state.settings, app.state.engine, app.state.session_factory = (
        settings,
        engine,
        factory,
    )

    def db_session():
        with factory() as db:
            yield db

    def viewer(request: Request):
        return auth.require_role(request, "admin", "operator", "viewer")

    def operator(request: Request):
        return auth.require_role(request, "admin", "operator")

    def admin(request: Request):
        return auth.require_role(request, "admin")

    @app.exception_handler(services.ApiError)
    @app.exception_handler(auth.AuthError)
    async def known_error(_, exc):
        return JSONResponse(
            status_code=exc.status,
            content={
                "code": exc.code,
                "message": exc.message,
                "detail": getattr(exc, "detail", None),
            },
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error(_, exc):
        return JSONResponse(
            status_code=422,
            content={
                "code": "validation_error",
                "message": "请求参数校验失败",
                "detail": [
                    {"loc": list(e["loc"]), "msg": e["msg"]} for e in exc.errors()
                ],
            },
        )

    @app.exception_handler(IntegrityError)
    async def conflict(_, exc):
        return JSONResponse(
            status_code=409,
            content={
                "code": "record_conflict",
                "message": "记录已存在或正在被其他操作更新，请刷新后重试",
                "detail": None,
            },
        )

    @app.exception_handler(Exception)
    async def unexpected(_, exc):
        LOG.error("unhandled_exception type=%s", type(exc).__name__)
        return JSONResponse(
            status_code=500,
            content={
                "code": "internal_error",
                "message": "服务内部错误",
                "detail": None,
            },
        )

    @app.middleware("http")
    async def request_id(request, call_next):
        rid = request.headers.get("x-request-id", "")
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", rid):
            rid = uuid.uuid4().hex
        start = time.monotonic()
        response = await call_next(request)
        response.headers["x-request-id"] = rid
        response.headers["x-content-type-options"] = "nosniff"
        response.headers["cache-control"] = "no-store"
        LOG.info(
            "request id=%s method=%s status=%s latency_ms=%s",
            rid,
            request.method,
            response.status_code,
            round((time.monotonic() - start) * 1000),
        )
        return response

    @app.get("/api/v1/health")
    def health(db=Depends(db_session)):
        db.execute(select(1))
        last_seen = db.scalar(select(func.max(WorkerHeartbeat.last_seen)))
        return {
            "status": "ok",
            "db": "ok",
            "worker": bool(
                last_seen
                and last_seen > utcnow() - timedelta(seconds=settings.lease_seconds)
            ),
            "version": "2.0.0",
        }

    @app.post("/api/v1/auth/login")
    def login(body: LoginBody, request: Request):
        data, token = auth.login(request, body.username, body.password)
        response = JSONResponse(data)
        response.set_cookie(
            auth.COOKIE_NAME,
            token,
            httponly=True,
            secure=settings.cookie_secure,
            samesite="strict",
            max_age=settings.session_hours * 3600,
            path="/",
        )
        return response

    @app.get("/api/v1/auth/me")
    def me(request: Request):
        return auth.current_session(request)

    @app.post("/api/v1/auth/logout")
    def logout(request: Request, user=Depends(viewer), db=Depends(db_session)):
        db.execute(
            delete(UserSession).where(
                UserSession.token_hash == auth.digest(request.cookies[auth.COOKIE_NAME])
            )
        )
        db.commit()
        response = JSONResponse({"ok": True})
        response.delete_cookie(
            auth.COOKIE_NAME,
            path="/",
            secure=settings.cookie_secure,
            httponly=True,
            samesite="strict",
        )
        return response

    @app.get("/api/v1/users")
    def users(user=Depends(admin), db=Depends(db_session)):
        return [auth.user_dict(u) for u in db.scalars(select(User).order_by(User.id))]

    @app.post("/api/v1/users", status_code=201)
    def create_user(body: UserBody, user=Depends(admin), db=Depends(db_session)):
        row = User(
            username=body.username,
            password_hash=auth.PASSWORDS.hash(body.password),
            role=body.role,
        )
        db.add(row)
        db.flush()
        services.audit(
            db,
            "create_user",
            "user",
            row.id,
            after=auth.user_dict(row),
            actor=user["username"],
        )
        db.commit()
        return auth.user_dict(row)

    @app.put("/api/v1/users/{id}")
    def update_user(
        id: int, body: UserUpdate, user=Depends(admin), db=Depends(db_session)
    ):
        admins = list(
            db.scalars(
                select(User)
                .where(User.role == "admin", User.enabled.is_(True))
                .with_for_update()
            )
        )
        row = db.get(User, id)
        if row is None:
            raise services.ApiError(404, "user_not_found", "账号不存在")
        if (
            row in admins
            and len(admins) == 1
            and (not body.enabled or body.role != "admin")
        ):
            raise services.ApiError(409, "last_admin", "不能禁用或降级最后一名管理员")
        before = auth.user_dict(row)
        row.role, row.enabled = body.role, body.enabled
        if body.password:
            row.password_hash = auth.PASSWORDS.hash(body.password)
        db.execute(delete(UserSession).where(UserSession.user_id == id))
        services.audit(
            db, "update_user", "user", id, before, auth.user_dict(row), user["username"]
        )
        db.commit()
        return auth.user_dict(row)

    @app.get("/api/v1/settings")
    def configuration(user=Depends(viewer), db=Depends(db_session)):
        connectors = {c.platform_id: c for c in db.scalars(select(Connector))}
        platforms = [
            {
                "id": p.id,
                "code": p.code,
                "name": p.name,
                "configured": bool(settings.provider(p.code)[0]),
                "model": settings.provider(p.code)[1],
                "enabled": bool(connectors.get(p.id) and connectors[p.id].enabled),
            }
            for p in db.scalars(select(Platform).order_by(Platform.id))
        ]
        return {
            "platforms": platforms,
            "analysis": {
                "configured": settings.live_configured,
                "model": settings.llm_model,
            },
            "business_timezone": settings.business_timezone,
            "max_batch_tasks": settings.max_batch_tasks,
            "daily_call_limit": settings.daily_call_limit,
            "platform_concurrency": settings.platform_concurrency,
            "quotas": [
                {
                    "provider": q.provider,
                    "business_date": q.business_date,
                    "calls": q.calls,
                }
                for q in db.scalars(
                    select(CallQuota).order_by(CallQuota.business_date.desc()).limit(30)
                )
            ],
        }

    @app.put("/api/v1/connectors/{code}")
    def update_connector(
        code: str, body: ConnectorBody, user=Depends(admin), db=Depends(db_session)
    ):
        platform = db.scalar(select(Platform).where(Platform.code == code))
        if platform is None:
            raise services.ApiError(404, "platform_not_found", "平台不存在")
        if body.enabled and not settings.provider(code)[0]:
            raise services.ApiError(
                409, "platform_not_configured", "请先在服务器配置该平台 API 密钥"
            )
        row = db.scalar(select(Connector).where(Connector.platform_id == platform.id))
        if row is None:
            row = Connector(platform_id=platform.id, config_json={})
            db.add(row)
        row.enabled = body.enabled
        services.audit(
            db,
            "configure_connector",
            "platform",
            platform.id,
            after={"enabled": row.enabled},
            actor=user["username"],
        )
        db.commit()
        return {"code": code, "enabled": row.enabled}

    @app.get("/api/v1/meta")
    def meta(user=Depends(viewer), db=Depends(db_session)):
        return {
            "brands": [
                {"id": r.id, "name": r.name, "enabled": r.enabled}
                for r in db.scalars(select(Brand).order_by(Brand.id))
            ],
            "products": [
                {
                    "id": r.id,
                    "name": r.name,
                    "brand_id": r.brand_id,
                    "enabled": r.enabled,
                }
                for r in db.scalars(select(Product).order_by(Product.id))
            ],
            "assets": [
                {
                    "id": r.id,
                    "name": r.name,
                    "brand_id": r.brand_id,
                    "product_id": r.product_id,
                    "asset_type": r.asset_type,
                    "enabled": r.enabled,
                }
                for r in db.scalars(select(Asset).order_by(Asset.id))
            ],
            "intents": [
                {
                    "id": r.id,
                    "question_text": r.question_text,
                    "intent_type": r.intent_type,
                    "enabled": r.enabled,
                }
                for r in db.scalars(select(Intent).order_by(Intent.id))
            ],
            "platforms": [
                {"id": r.id, "name": r.name, "code": r.code}
                for r in db.scalars(select(Platform).order_by(Platform.id))
            ],
        }

    def save_entity(db, cls, body, id, actor):
        row = db.get(cls, id) if id is not None else cls()
        if row is None:
            raise services.ApiError(404, "record_not_found", "记录不存在")
        data = body.model_dump()
        if cls in {Product, Asset}:
            brand = db.get(Brand, data["brand_id"])
            if not brand or not brand.enabled:
                raise services.ApiError(422, "invalid_brand", "品牌不存在或已禁用")
        if cls == Asset:
            product = (
                db.get(Product, data["product_id"]) if data["product_id"] else None
            )
            if data["asset_type"] == "product" and (
                not product
                or not product.enabled
                or product.brand_id != data["brand_id"]
            ):
                raise services.ApiError(
                    422, "invalid_product", "产品资产必须关联同品牌的有效产品"
                )
            if data["asset_type"] == "brand" and data["product_id"] is not None:
                raise services.ApiError(422, "invalid_product", "品牌资产不应关联产品")
        if id is not None and db.scalar(
            select(Task.id)
            .where(
                Task.asset_id == id
                if cls == Asset
                else Task.intent_id == id
                if cls == Intent
                else False
            )
            .limit(1)
        ):
            changed = set(data) - {"enabled"}
            if any(getattr(row, field) != data[field] for field in changed):
                raise services.ApiError(
                    409,
                    "historical_reference",
                    "已有监测历史的资产/问题仅允许归档，请创建新记录",
                )
        before = {key: getattr(row, key, None) for key in data}
        for key, value in data.items():
            setattr(row, key, value)
        db.add(row)
        db.flush()
        services.audit(
            db,
            "update" if id else "create",
            cls.__tablename__,
            row.id,
            before,
            data,
            actor,
        )
        db.commit()
        return {"id": row.id, **data}

    @app.post("/api/v1/brands", status_code=201)
    def create_brand(body: BrandBody, user=Depends(operator), db=Depends(db_session)):
        return save_entity(db, Brand, body, None, user["username"])

    @app.put("/api/v1/brands/{id}")
    def edit_brand(
        id: int, body: BrandBody, user=Depends(operator), db=Depends(db_session)
    ):
        return save_entity(db, Brand, body, id, user["username"])

    @app.post("/api/v1/products", status_code=201)
    def create_product(
        body: ProductBody, user=Depends(operator), db=Depends(db_session)
    ):
        return save_entity(db, Product, body, None, user["username"])

    @app.put("/api/v1/products/{id}")
    def edit_product(
        id: int, body: ProductBody, user=Depends(operator), db=Depends(db_session)
    ):
        return save_entity(db, Product, body, id, user["username"])

    @app.post("/api/v1/assets", status_code=201)
    def create_asset(body: AssetBody, user=Depends(operator), db=Depends(db_session)):
        return save_entity(db, Asset, body, None, user["username"])

    @app.put("/api/v1/assets/{id}")
    def edit_asset(
        id: int, body: AssetBody, user=Depends(operator), db=Depends(db_session)
    ):
        return save_entity(db, Asset, body, id, user["username"])

    @app.post("/api/v1/intents", status_code=201)
    def create_intent(body: IntentBody, user=Depends(operator), db=Depends(db_session)):
        return save_entity(db, Intent, body, None, user["username"])

    @app.put("/api/v1/intents/{id}")
    def edit_intent(
        id: int, body: IntentBody, user=Depends(operator), db=Depends(db_session)
    ):
        return save_entity(db, Intent, body, id, user["username"])

    @app.get("/api/v1/plans")
    def plans(user=Depends(viewer), db=Depends(db_session)):
        return [
            {
                "id": p.id,
                "name": p.name,
                "asset_ids": p.asset_ids,
                "intent_ids": p.intent_ids,
                "platform_codes": p.platform_codes,
                "enabled": p.enabled,
                "schedule_time": p.schedule_time,
                "next_run_at": p.next_run_at,
                "last_error": p.last_error,
            }
            for p in db.scalars(select(MonitorPlan).order_by(MonitorPlan.id.desc()))
        ]

    @app.post("/api/v1/plans", status_code=201)
    def create_plan(body: PlanBody, user=Depends(operator), db=Depends(db_session)):
        services.validate_plan(db, settings, body)
        row = MonitorPlan(
            **body.model_dump(),
            next_run_at=services.next_schedule(settings, body.schedule_time),
            actor=user["username"],
        )
        db.add(row)
        db.flush()
        services.audit(
            db,
            "create_plan",
            "plan",
            row.id,
            after=body.model_dump(),
            actor=user["username"],
        )
        db.commit()
        return {"id": row.id}

    @app.put("/api/v1/plans/{id}")
    def edit_plan(
        id: int, body: PlanBody, user=Depends(operator), db=Depends(db_session)
    ):
        row = db.scalar(
            select(MonitorPlan).where(MonitorPlan.id == id).with_for_update()
        )
        if not row:
            raise services.ApiError(404, "plan_not_found", "计划不存在")
        if body.enabled:
            services.validate_plan(db, settings, body)
        for key, value in body.model_dump().items():
            setattr(row, key, value)
        row.next_run_at, row.actor = (
            services.next_schedule(settings, body.schedule_time),
            user["username"],
        )
        services.audit(
            db,
            "update_plan",
            "plan",
            id,
            after=body.model_dump(),
            actor=user["username"],
        )
        db.commit()
        return {"id": id, "enabled": row.enabled}

    @app.post("/api/v1/plans/{id}/execute")
    def execute_plan(
        id: int, body: ExecuteBody, user=Depends(operator), db=Depends(db_session)
    ):
        row = db.scalar(
            select(MonitorPlan).where(MonitorPlan.id == id).with_for_update()
        )
        if not row:
            raise services.ApiError(404, "plan_not_found", "计划不存在")
        row.actor = user["username"]
        result = services.generate_plan(db, settings, row)
        db.commit()
        return result

    @app.post("/api/v1/imports/preview")
    async def preview(
        file: UploadFile = File(), user=Depends(operator), db=Depends(db_session)
    ):
        result = parse_import(
            await file.read(settings.upload_max_bytes + 1),
            file.filename or "",
            settings,
            db,
        )
        return {key: value for key, value in result.items() if key != "rows"}

    @app.post("/api/v1/imports", status_code=202)
    async def import_file(
        file: UploadFile = File(),
        confirm: bool = Form(False),
        analyze: bool = Form(False),
        idempotency_key: str | None = Header(default=None),
        user=Depends(operator),
        db=Depends(db_session),
    ):
        if not confirm:
            raise services.ApiError(
                422, "confirmation_required", "导入必须明确确认来源声明和调用费用"
            )
        result = parse_import(
            await file.read(settings.upload_max_bytes + 1),
            file.filename or "",
            settings,
            db,
        )
        if result["errors"]:
            raise services.ApiError(
                422,
                "import_validation_failed",
                "导入校验失败，没有写入数据",
                result["errors"],
            )
        if analyze and not settings.live_configured:
            raise services.ApiError(
                409, "analysis_not_configured", "真实分析接口尚未配置，可先仅导入原文"
            )
        job = jobs.enqueue(
            db,
            "import",
            {"rows": result["rows"], "analyze": analyze},
            idempotency_key,
            user["username"],
            active_key="import",
        )
        db.commit()
        return jobs.job_dict(job)

    def filters(
        brand_id: int | None = None,
        product_id: int | None = None,
        platform: str | None = None,
        date_from: date | None = None,
        date_to: date | None = None,
    ):
        if date_from and date_to and date_from > date_to:
            raise services.ApiError(
                422, "invalid_date_range", "起始日期不能晚于结束日期"
            )
        if platform and platform not in PLATFORMS:
            raise services.ApiError(422, "invalid_platform", "未知平台")
        return {
            "brand_id": brand_id,
            "product_id": product_id,
            "platform": platform,
            "date_from": date_from,
            "date_to": date_to,
        }

    @app.get("/api/v1/overview")
    def overview(f=Depends(filters), user=Depends(viewer), db=Depends(db_session)):
        return services.overview(db, **f)

    @app.get("/api/v1/tasks")
    def tasks(
        f=Depends(filters),
        execution_status: str | None = None,
        analysis_status: str | None = None,
        health_flag: str | None = None,
        page: int = Query(1, ge=1),
        page_size: int = Query(20, ge=1, le=200),
        user=Depends(viewer),
        db=Depends(db_session),
    ):
        if execution_status and execution_status not in {
            "pending",
            "running",
            "collected",
            "collect_failed",
            "stuck",
        }:
            raise services.ApiError(422, "invalid_execution_status", "未知执行状态")
        if analysis_status and analysis_status not in {
            "not_started",
            "analyzing",
            "analyzed",
            "analysis_failed",
            "evidence_invalid",
        }:
            raise services.ApiError(422, "invalid_analysis_status", "未知分析状态")
        return services.paged_tasks(
            db,
            page,
            page_size,
            **f,
            execution_status=execution_status,
            analysis_status=analysis_status,
            health_flag=health_flag,
        )

    @app.get("/api/v1/tasks/{id}")
    def detail(id: int, user=Depends(viewer), db=Depends(db_session)):
        return services.task_dict(services.get_task(db, id), True)

    def task_job(id, kind, user, db, key):
        task = services.get_task(db, id)
        if task.marked_invalid:
            raise services.ApiError(409, "marked_invalid", "任务已标记无效")
        if kind == "collect":
            services.ensure_platform(db, settings, task.platform.code)
            if (
                task.data_origin != "official_api"
                or task.execution_status == "collected"
            ):
                raise services.ApiError(
                    409, "collection_not_applicable", "仅未成功的官方 API 任务可补采"
                )
        else:
            if (
                not services.current_attempt(task)
                or not services.current_attempt(task).collection
            ):
                raise services.ApiError(409, "no_raw_answer", "尚无可分析原文")
        if not settings.live_configured:
            raise services.ApiError(
                409, "analysis_not_configured", "真实分析接口尚未配置"
            )
        job = jobs.enqueue(
            db,
            kind,
            {
                "task_id": id,
                "platform": task.platform.code if kind == "collect" else "analysis",
            },
            key,
            user["username"],
            active_key=f"task:{id}",
        )
        db.commit()
        return jobs.job_dict(job)

    @app.post("/api/v1/tasks/{id}/reanalyze", status_code=202)
    def reanalyze(
        id: int,
        body: ExecuteBody,
        idempotency_key: str | None = Header(default=None),
        user=Depends(operator),
        db=Depends(db_session),
    ):
        return task_job(id, "analyze", user, db, idempotency_key)

    @app.post("/api/v1/tasks/{id}/retry", status_code=202)
    def retry(
        id: int,
        body: ExecuteBody,
        idempotency_key: str | None = Header(default=None),
        user=Depends(operator),
        db=Depends(db_session),
    ):
        return task_job(id, "collect", user, db, idempotency_key)

    @app.post("/api/v1/inspections/run", status_code=202)
    def inspection(
        user=Depends(operator),
        db=Depends(db_session),
        idempotency_key: str | None = Header(default=None),
    ):
        job = jobs.enqueue(
            db,
            "inspect",
            {},
            idempotency_key,
            user["username"],
            active_key="inspection",
        )
        db.commit()
        return jobs.job_dict(job)

    def page_query(db, query, page, size, serializer):
        total = db.scalar(select(func.count()).select_from(query.subquery()))
        return {
            "items": [
                serializer(r)
                for r in db.scalars(query.offset((page - 1) * size).limit(size))
            ],
            "total": total,
            "page": page,
            "page_size": size,
        }

    @app.get("/api/v1/incidents")
    def incidents(
        status: str | None = None,
        type: str | None = None,
        page: int = Query(1, ge=1),
        page_size: int = Query(20, ge=1, le=200),
        user=Depends(viewer),
        db=Depends(db_session),
    ):
        query = (
            select(Incident)
            .where(
                Incident.task_id.is_(None)
                | Incident.task_id.in_(services.task_query().with_only_columns(Task.id))
            )
            .order_by(Incident.id.desc())
        )
        if status:
            query = query.where(Incident.status == status)
        if type:
            query = query.where(Incident.incident_type == type)
        return page_query(db, query, page, page_size, services.incident_dict)

    @app.post("/api/v1/incidents/{id}/resolve", status_code=202)
    def resolve(
        id: int,
        body: ResolveBody,
        user=Depends(operator),
        db=Depends(db_session),
        idempotency_key: str | None = Header(default=None),
    ):
        incident = db.get(Incident, id)
        if not incident or incident.status != "open":
            raise services.ApiError(409, "incident_unavailable", "异常不存在或已关闭")
        platform = (
            "analysis"
            if body.action == "reparse"
            else services.get_task(db, incident.task_id).platform.code
            if incident.task_id
            else None
        )
        job = jobs.enqueue(
            db,
            "resolve",
            {"incident_id": id, "action": body.action, "platform": platform},
            idempotency_key,
            user["username"],
            active_key=f"task:{incident.task_id}"
            if incident.task_id
            else f"incident:{id}",
        )
        db.commit()
        return jobs.job_dict(job)

    @app.get("/api/v1/jobs")
    def list_jobs(
        status: str | None = None,
        page: int = Query(1, ge=1),
        page_size: int = Query(20, ge=1, le=200),
        user=Depends(viewer),
        db=Depends(db_session),
    ):
        query = select(Job).order_by(Job.created_at.desc())
        if status:
            query = query.where(Job.status == status)
        return page_query(db, query, page, page_size, jobs.job_dict)

    @app.get("/api/v1/jobs/{id}")
    def job(id: str, user=Depends(viewer), db=Depends(db_session)):
        row = db.get(Job, id)
        if not row:
            raise services.ApiError(404, "job_not_found", "执行记录不存在")
        return jobs.job_dict(row)

    @app.post("/api/v1/jobs/{id}/retry", status_code=202)
    def retry_job(
        id: str,
        body: ExecuteBody,
        user=Depends(operator),
        db=Depends(db_session),
        idempotency_key: str | None = Header(default=None),
    ):
        row = db.get(Job, id)
        if not row or row.status != "failed":
            raise services.ApiError(409, "job_not_retryable", "仅失败执行可重试")
        if row.error == "legacy_job_not_replayable":
            raise services.ApiError(
                409, "legacy_job", "旧演示任务不可重放，请创建真实业务任务"
            )
        payload = row.payload_json
        if "task_id" in payload:
            active = f"task:{payload['task_id']}"
        elif row.job_type == "resolve":
            incident = db.get(Incident, payload["incident_id"])
            if not incident or incident.status != "open":
                raise services.ApiError(
                    409, "incident_unavailable", "异常不存在或已关闭"
                )
            active = (
                f"task:{incident.task_id}"
                if incident.task_id
                else f"incident:{incident.id}"
            )
        elif row.job_type == "import":
            active = "import"
        else:
            active = "inspection"
        new = jobs.enqueue(
            db,
            row.job_type,
            row.payload_json,
            idempotency_key,
            user["username"],
            active_key=active,
        )
        db.commit()
        return jobs.job_dict(new)

    @app.get("/api/v1/audit-logs")
    def audits(
        action: str | None = None,
        page: int = Query(1, ge=1),
        page_size: int = Query(20, ge=1, le=200),
        user=Depends(viewer),
        db=Depends(db_session),
    ):
        query = select(AuditLog).order_by(AuditLog.id.desc())
        if action:
            query = query.where(AuditLog.action == action)
        return page_query(
            db,
            query,
            page,
            page_size,
            lambda r: {
                "id": r.id,
                "actor": r.actor,
                "action": r.action,
                "target_type": r.target_type,
                "target_id": r.target_id,
                "before": r.before_json,
                "after": r.after_json,
                "created_at": r.created_at,
            },
        )

    @app.get("/api/v1/exports/tasks.csv")
    def export_tasks(f=Depends(filters), user=Depends(viewer), db=Depends(db_session)):
        rows = list(
            db.scalars(
                services.task_query(**f)
                .options(*services.task_options(True))
                .order_by(Task.id)
                .limit(5001)
            )
        )
        if len(rows) > 5000:
            raise services.ApiError(
                422, "export_too_large", "请收窄筛选，每次最多导出 5000 条"
            )
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(
            [
                "task_id",
                "asset",
                "platform",
                "business_date",
                "source",
                "raw_answer",
                "analysis",
                "valid_done",
            ]
        )
        for task in rows:
            d = services.task_dict(task, True)
            values = [
                d["id"],
                d["asset_name"],
                d["platform_name"],
                d["business_date"],
                d["data_origin"],
                d["raw_answer"] or "",
                d["current_analysis"]["summary"] if d["current_analysis"] else "",
                d["valid_done"],
            ]
            writer.writerow(
                [
                    "'" + str(v)
                    if str(v).lstrip().startswith(("=", "+", "-", "@", "\t", "\r"))
                    else str(v)
                    for v in values
                ]
            )
        services.audit(
            db,
            "export_tasks",
            "export",
            "tasks.csv",
            after={"count": len(rows)},
            actor=user["username"],
        )
        db.commit()
        return Response(
            "\ufeff" + output.getvalue(),
            media_type="text/csv; charset=utf-8",
            headers={"content-disposition": 'attachment; filename="tasks.csv"'},
        )

    return app


app = create_app() if os.getenv("WORKBENCH_NO_AUTO_APP") != "1" else None
