"""FastAPI 入口：/api/v1 前缀、异步 job（后台线程）、Idempotency-Key 幂等。"""
from __future__ import annotations

import json
import os
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from pathlib import Path

from fastapi import Body, FastAPI, Header, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session, sessionmaker

from . import services
from .config import Settings
from .models import AuditLog, Base, Brand, Incident, Job, Platform, Product, Task, utcnow
from .seed import generate_seed, seed_hash
from .services import ApiError

SEED_FILE = Path(__file__).resolve().parent.parent / "seed_all.json"


class ReanalyzeBody(BaseModel):
    mode: str | None = None  # mock | live，默认 ANALYZER_MODE


class InspectionBody(BaseModel):
    as_of: str | None = None  # ISO datetime，模拟巡检时钟；默认最大业务日+2


class ResolveBody(BaseModel):
    action: str  # retry_collect | reparse | mark_invalid | resync_snapshot
    mode: str = "mock"


class RetryBody(BaseModel):
    analyze_mode: str = "mock"
    reason: str | None = None


def _engine(settings: Settings):
    url = settings.database_url
    if url.startswith("sqlite:///") and ":memory:" not in url:
        path = Path(url.removeprefix("sqlite:///"))
        if path.parent and str(path.parent) != ".":
            path.parent.mkdir(parents=True, exist_ok=True)
    connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
    return create_engine(url, connect_args=connect_args, pool_pre_ping=True)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    engine = _engine(settings)
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
    executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="job")
    lock = threading.Lock()

    app = FastAPI(title="AI 数据采集与分析工作台", version="1.0.0")
    app.state.settings = settings
    app.state.session_factory = SessionLocal
    app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"],
                       allow_headers=["*"])

    @app.exception_handler(ApiError)
    async def api_error_handler(_: Request, exc: ApiError):
        return JSONResponse(status_code=exc.status, content={
            "code": exc.code, "message": exc.message, "detail": exc.detail})

    @app.exception_handler(RequestValidationError)
    async def validation_handler(_: Request, exc: RequestValidationError):
        # 与 ApiError 同形：前端只处理一种错误结构
        return JSONResponse(status_code=422, content={
            "code": "validation_error", "message": "请求参数校验失败",
            "detail": [{"loc": list(e["loc"]), "msg": e["msg"]}
                       for e in exc.errors()]})

    @app.exception_handler(Exception)
    async def unhandled_handler(_: Request, exc: Exception):
        # 不把内部异常原文（含连接串等）泄给前端；细节看服务端日志
        import logging
        logging.getLogger("workbench").exception("unhandled error")
        return JSONResponse(status_code=500, content={
            "code": "internal_error", "message": "服务内部错误，请稍后重试",
            "detail": None})

    @app.middleware("http")
    async def request_id_middleware(request: Request, call_next):
        rid = request.headers.get("x-request-id") or uuid.uuid4().hex[:12]
        response = await call_next(request)
        response.headers["x-request-id"] = rid
        return response

    # 故障恢复：进程重启后 queued/running job 无执行体，标记失败可追查，
    # 不假装还在跑；调用方用新 Idempotency-Key 重提。
    with SessionLocal() as db:
        stale = list(db.scalars(select(Job).where(
            Job.status.in_(["queued", "running"]))))
        for job in stale:
            job.status, job.error = "failed", "interrupted_by_restart"
            job.finished_at = utcnow()
        if stale:
            db.commit()

    # ---------------------------------------------------------- job 机制
    def job_dict(job: Job, replay: bool = False) -> dict:
        return {"job_id": job.id, "id": job.id, "type": job.job_type,
                "job_type": job.job_type, "status": job.status,
                "progress": job.progress, "result": job.result_json,
                "error": job.error, "idempotency_key": job.idempotency_key,
                "idempotent_replay": replay,
                "created_at": job.created_at.isoformat() if job.created_at else None,
                "finished_at": job.finished_at.isoformat() if job.finished_at else None}

    def run_job(job_id: str, fn) -> None:
        with SessionLocal() as db:
            job = db.get(Job, job_id)
            if job is None or job.status in ("succeeded", "failed"):
                return
            job.status, job.progress = "running", 10
            db.commit()
        try:
            with SessionLocal() as db:
                result = fn(db)
            with SessionLocal() as db:
                job = db.get(Job, job_id)
                job.status, job.progress = "succeeded", 100
                job.result_json, job.finished_at = result, utcnow()
                db.commit()
        except ApiError as exc:
            with SessionLocal() as db:
                job = db.get(Job, job_id)
                job.status, job.error, job.finished_at = "failed", exc.message, utcnow()
                job.result_json = {"code": exc.code, "detail": exc.detail}
                db.commit()
        except Exception as exc:  # 失败原因落库可追查
            with SessionLocal() as db:
                job = db.get(Job, job_id)
                job.status, job.error, job.finished_at = "failed", str(exc), utcnow()
                db.commit()

    def submit_job(job_type: str, payload: dict, idempotency_key: str | None, fn):
        """幂等：同 key 返回同一 job，不重复执行（防重复点击）。"""
        with lock:
            with SessionLocal() as db:
                if idempotency_key:
                    existing = db.scalar(select(Job).where(
                        Job.idempotency_key == idempotency_key))
                    if existing:
                        if existing.job_type != job_type or (
                                existing.payload_json or {}) != payload:
                            raise ApiError(409, "idempotency_key_conflict",
                                           "Idempotency-Key 已用于其他操作或不同参数")
                        return JSONResponse(status_code=202,
                                            content=job_dict(existing, replay=True))
                job = Job(id=f"job_{uuid.uuid4().hex[:16]}", job_type=job_type,
                          payload_json=payload, status="queued", progress=0,
                          idempotency_key=idempotency_key)
                db.add(job)
                db.commit()
                job_id = job.id
                snapshot = job_dict(job)
        if settings.jobs_sync:
            run_job(job_id, fn)
            with SessionLocal() as db:
                snapshot = job_dict(db.get(Job, job_id))
        else:
            executor.submit(run_job, job_id, fn)
        return JSONResponse(status_code=202, content=snapshot)

    EXECUTION = {"pending", "running", "collected", "collect_failed", "stuck"}
    ANALYSIS = {"not_started", "analyzing", "analyzed", "analysis_failed",
                "evidence_invalid"}

    def check_filters(date_from=None, date_to=None, execution_status=None,
                      analysis_status=None):
        if date_from and date_to and date_from > date_to:
            raise ApiError(422, "invalid_date_range", "date_from 不能晚于 date_to")
        if execution_status and execution_status not in EXECUTION:
            raise ApiError(422, "invalid_execution_status",
                           f"execution_status 必须是 {sorted(EXECUTION)} 之一")
        if analysis_status and analysis_status not in ANALYSIS:
            raise ApiError(422, "invalid_analysis_status",
                           f"analysis_status 必须是 {sorted(ANALYSIS)} 之一")

    # ---------------------------------------------------------- 路由
    @app.get("/api/v1/health")
    def health():
        with SessionLocal() as db:
            db.execute(text("SELECT 1"))
            task_count = len(list(db.scalars(select(Task.id))))
        return {"status": "ok", "db": "ok", "tasks": task_count,
                "analyzer_mode": settings.analyzer_mode,
                "live_configured": settings.live_configured,
                "database": "postgresql" if "postgres" in settings.database_url else "sqlite",
                "version": "1.0.0"}

    @app.post("/api/v1/imports/seed")
    def import_seed(body: dict | None = Body(default=None),
                    idempotency_key: str | None = Header(default=None)):
        seed = None
        if body and isinstance(body.get("seed"), dict):
            seed = body["seed"]
        elif body and "expected_tasks" in body:
            seed = body
        elif SEED_FILE.exists():
            seed = json.loads(SEED_FILE.read_text(encoding="utf-8"))
        else:
            seed = generate_seed()
        # 默认以 seed 内容 hash 为幂等键：重复导入返回已有 job
        key = idempotency_key or f"import:{seed_hash(seed)}"
        return submit_job("import", {"seed_hash": seed_hash(seed)}, key,
                          lambda db: services.import_seed(db, seed))

    @app.get("/api/v1/jobs/{job_id}")
    def get_job(job_id: str):
        with SessionLocal() as db:
            job = db.get(Job, job_id)
            if job is None:
                raise ApiError(404, "job_not_found", f"job {job_id} 不存在")
            return job_dict(job)

    @app.get("/api/v1/overview")
    def get_overview(brand_id: int | None = None, product_id: int | None = None,
                     platform: str | None = None,
                     date_from: date | None = None, date_to: date | None = None):
        check_filters(date_from, date_to)
        with SessionLocal() as db:
            return services.overview(db, brand_id=brand_id, product_id=product_id,
                                     platform=platform, date_from=date_from,
                                     date_to=date_to)

    @app.get("/api/v1/tasks")
    def list_tasks(brand_id: int | None = None, product_id: int | None = None,
                   platform: str | None = None,
                   date_from: date | None = None, date_to: date | None = None,
                   execution_status: str | None = None,
                   analysis_status: str | None = None,
                   health_flag: str | None = None,
                   page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=200)):
        check_filters(date_from, date_to, execution_status, analysis_status)
        with SessionLocal() as db:
            tasks = services.filter_tasks(
                services.load_tasks(db), brand_id=brand_id, product_id=product_id,
                platform=platform, date_from=date_from, date_to=date_to,
                execution_status=execution_status, analysis_status=analysis_status,
                health_flag=health_flag)
            total = len(tasks)
            start = (page - 1) * page_size
            return {"items": [services.task_dict(t) for t in tasks[start:start + page_size]],
                    "total": total, "page": page, "page_size": page_size}

    @app.get("/api/v1/tasks/{task_id}")
    def get_task_detail(task_id: int):
        with SessionLocal() as db:
            return services.task_dict(services.get_task(db, task_id), detail=True)

    @app.post("/api/v1/tasks/{task_id}/reanalyze")
    def reanalyze(task_id: int, body: ReanalyzeBody | None = Body(default=None),
                  idempotency_key: str | None = Header(default=None)):
        mode = (body.mode if body and body.mode else settings.analyzer_mode).lower()
        if mode not in ("mock", "live"):
            raise ApiError(422, "invalid_mode", "mode 必须是 mock 或 live")
        if mode == "live" and not settings.live_configured:
            raise ApiError(503, "live_not_configured",
                           "Live 未配置：请设置 LLM_API_KEY/OPENAI_API_KEY，或用 mode=mock")
        with SessionLocal() as db:
            task = services.get_task(db, task_id)
            cur = services.current_attempt(task)
            if cur is None or not cur.collection:
                raise ApiError(409, "no_raw_answer", "任务尚无原始回答，不能解析；请先补采")
            input_hash = services._hash(cur.collection.raw_answer)
            if not idempotency_key:
                # 同 task 同 mode 同输入的进行中 job 直接复用（设计 §8）
                for job in db.scalars(select(Job).where(
                        Job.job_type == "analyze",
                        Job.status.in_(["queued", "running"]))):
                    p = job.payload_json or {}
                    if (p.get("task_id") == task_id and p.get("mode") == mode
                            and p.get("input_hash") == input_hash):
                        return JSONResponse(status_code=202, content={
                            "job_id": job.id, "id": job.id, "status": job.status,
                            "type": "analyze", "idempotent_replay": True})
        return submit_job(
            "analyze", {"task_id": task_id, "mode": mode, "input_hash": input_hash},
            idempotency_key,
            lambda db: services.run_analysis(db, settings,
                                             services.get_task(db, task_id), mode))

    @app.post("/api/v1/tasks/{task_id}/retry")
    def retry_task(task_id: int, body: RetryBody | None = Body(default=None),
                   idempotency_key: str | None = Header(default=None)):
        analyze_mode = (body.analyze_mode if body else "mock").lower()
        if analyze_mode not in ("mock", "live"):
            raise ApiError(422, "invalid_mode", "analyze_mode 必须是 mock 或 live")
        if analyze_mode == "live" and not settings.live_configured:
            raise ApiError(503, "live_not_configured",
                           "Live 未配置：请设置 LLM_API_KEY/OPENAI_API_KEY，或用 mock")
        with SessionLocal() as db:
            task = services.get_task(db, task_id)
            if task.execution_status == "collected" and not idempotency_key:
                raise ApiError(409, "already_collected",
                               "任务已采集成功，不能重复补采；如需更新结论请重新解析")
        key = idempotency_key or f"retry:{task_id}:{uuid.uuid4().hex[:8]}"
        return submit_job(
            "retry", {"task_id": task_id, "analyze_mode": analyze_mode}, key,
            lambda db: services.run_retry_collect(
                db, settings, services.get_task(db, task_id),
                idempotency_key=f"attempt:{key}", analyze_mode=analyze_mode))

    @app.post("/api/v1/inspections/run")
    def run_inspection(body: InspectionBody | None = Body(default=None),
                       idempotency_key: str | None = Header(default=None)):
        as_of = None
        if body and body.as_of:
            try:
                as_of = datetime.fromisoformat(body.as_of)
            except ValueError:
                raise ApiError(422, "invalid_as_of", "as_of 必须是 ISO datetime")
        return submit_job("inspect", {"as_of": body.as_of if body else None},
                          idempotency_key,
                          lambda db: services.run_inspection(db, settings, as_of))

    @app.get("/api/v1/incidents")
    def list_incidents(type: str | None = None, incident_type: str | None = None,
                       status: str | None = None,
                       page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=200)):
        wanted = incident_type or type
        with SessionLocal() as db:
            q = select(Incident).order_by(Incident.id)
            if wanted:
                q = q.where(Incident.incident_type == wanted)
            if status:
                q = q.where(Incident.status == status)
            rows = list(db.scalars(q))
            for r in rows:  # 预加载 task_key
                _ = r.task.task_key if r.task else None
            total = len(rows)
            start = (page - 1) * page_size
            return {"items": [services.incident_dict(r)
                              for r in rows[start:start + page_size]],
                    "total": total, "page": page, "page_size": page_size}

    @app.post("/api/v1/incidents/{incident_id}/resolve")
    def resolve(incident_id: int, body: ResolveBody):
        if body.mode.lower() not in ("mock", "live"):
            raise ApiError(422, "invalid_mode", "mode 必须是 mock 或 live")
        if body.mode.lower() == "live" and not settings.live_configured:
            raise ApiError(503, "live_not_configured",
                           "Live 未配置：请设置 LLM_API_KEY/OPENAI_API_KEY，或用 mock")
        with SessionLocal() as db:
            return services.resolve_incident(db, settings, incident_id,
                                             body.action, body.mode.lower())

    @app.get("/api/v1/meta")
    def meta():
        """筛选维度字典：前端下拉不再硬编码品牌/产品/平台。"""
        with SessionLocal() as db:
            return {
                "brands": [{"id": b.id, "name": b.name}
                           for b in db.scalars(select(Brand).order_by(Brand.id))],
                "products": [{"id": p.id, "brand_id": p.brand_id, "name": p.name}
                             for p in db.scalars(select(Product).order_by(Product.id))],
                "platforms": [{"id": p.id, "code": p.code, "name": p.name}
                              for p in db.scalars(select(Platform).order_by(Platform.id))],
                "execution_statuses": sorted(EXECUTION),
                "analysis_statuses": sorted(ANALYSIS),
            }

    @app.get("/api/v1/jobs")
    def list_jobs(status: str | None = None, job_type: str | None = None,
                  page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=200)):
        with SessionLocal() as db:
            q = select(Job).order_by(Job.created_at.desc(), Job.id.desc())
            if status:
                q = q.where(Job.status == status)
            if job_type:
                q = q.where(Job.job_type == job_type)
            rows = list(db.scalars(q))
            start = (page - 1) * page_size
            return {"items": [job_dict(j) for j in rows[start:start + page_size]],
                    "total": len(rows), "page": page, "page_size": page_size}

    @app.get("/api/v1/audit-logs")
    def list_audit_logs(target_type: str | None = None, target_id: str | None = None,
                        action: str | None = None,
                        page: int = Query(1, ge=1),
                        page_size: int = Query(50, ge=1, le=200)):
        """证据追溯：谁在何时把什么从什么状态改成什么状态。"""
        with SessionLocal() as db:
            q = select(AuditLog).order_by(AuditLog.id.desc())
            if target_type:
                q = q.where(AuditLog.target_type == target_type)
            if target_id:
                q = q.where(AuditLog.target_id == target_id)
            if action:
                q = q.where(AuditLog.action == action)
            rows = list(db.scalars(q))
            start = (page - 1) * page_size
            return {"items": [{
                        "id": r.id, "actor": r.actor, "action": r.action,
                        "target_type": r.target_type, "target_id": r.target_id,
                        "before": r.before_json, "after": r.after_json,
                        "created_at": r.created_at.isoformat() if r.created_at else None,
                    } for r in rows[start:start + page_size]],
                    "total": len(rows), "page": page, "page_size": page_size}

    @app.get("/")
    def root():
        return {"service": "ai-workbench-exam backend", "docs": "/docs",
                "health": "/api/v1/health"}

    return app


app = create_app() if os.getenv("WORKBENCH_NO_AUTO_APP") != "1" else None
