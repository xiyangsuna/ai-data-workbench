from __future__ import annotations

from datetime import date, datetime, timezone

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    true,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

# SQLite 用 JSON，PostgreSQL 用 JSONB，同一份模型两边可跑。
JsonType = JSON().with_variant(JSONB(), "postgresql")


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Base(DeclarativeBase):
    pass


class Brand(Base):
    __tablename__ = "brand"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())


class Product(Base):
    __tablename__ = "product"
    id: Mapped[int] = mapped_column(primary_key=True)
    brand_id: Mapped[int] = mapped_column(ForeignKey("brand.id"), index=True)
    name: Mapped[str] = mapped_column(String(160))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    brand: Mapped[Brand] = relationship()


class Asset(Base):
    __tablename__ = "asset"
    id: Mapped[int] = mapped_column(primary_key=True)
    brand_id: Mapped[int] = mapped_column(ForeignKey("brand.id"), index=True)
    product_id: Mapped[int | None] = mapped_column(
        ForeignKey("product.id"), nullable=True, index=True
    )
    name: Mapped[str] = mapped_column(String(160))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    asset_type: Mapped[str] = mapped_column(String(32))  # brand | product
    brand: Mapped[Brand] = relationship()
    product: Mapped[Product | None] = relationship()


class Platform(Base):
    __tablename__ = "platform"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(120))


class Intent(Base):
    __tablename__ = "intent"
    id: Mapped[int] = mapped_column(primary_key=True)
    question_text: Mapped[str] = mapped_column(Text)
    intent_type: Mapped[str] = mapped_column(String(64))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())


class Connector(Base):
    __tablename__ = "connector"
    id: Mapped[int] = mapped_column(primary_key=True)
    platform_id: Mapped[int] = mapped_column(ForeignKey("platform.id"), unique=True)
    config_json: Mapped[dict] = mapped_column(JsonType, default=dict)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)


class Task(Base):
    __tablename__ = "task"
    id: Mapped[int] = mapped_column(primary_key=True)
    task_key: Mapped[str] = mapped_column(String(160), unique=True, index=True)
    asset_id: Mapped[int] = mapped_column(ForeignKey("asset.id"), index=True)
    platform_id: Mapped[int] = mapped_column(ForeignKey("platform.id"), index=True)
    intent_id: Mapped[int] = mapped_column(ForeignKey("intent.id"))
    business_date: Mapped[date] = mapped_column(Date, index=True)
    execution_status: Mapped[str] = mapped_column(
        String(32), default="pending", index=True
    )
    analysis_status: Mapped[str] = mapped_column(
        String(32), default="not_started", index=True
    )
    health_flags: Mapped[list] = mapped_column(JsonType, default=list)
    current_attempt_id: Mapped[int | None] = mapped_column(
        ForeignKey("attempt.id", use_alter=True), nullable=True
    )
    marked_invalid: Mapped[bool] = mapped_column(Boolean, default=False)
    version: Mapped[int] = mapped_column(Integer, default=1)
    data_origin: Mapped[str] = mapped_column(
        String(24), default="official_api", server_default="legacy", index=True
    )
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    deadline_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    plan_id: Mapped[int | None] = mapped_column(
        ForeignKey("monitor_plan.id"), nullable=True
    )

    asset: Mapped[Asset] = relationship()
    platform: Mapped[Platform] = relationship()
    intent: Mapped[Intent] = relationship()
    attempts: Mapped[list["Attempt"]] = relationship(
        back_populates="task",
        foreign_keys="Attempt.task_id",
        order_by="Attempt.attempt_no",
    )
    analyses: Mapped[list["AnalysisResult"]] = relationship(
        back_populates="task", order_by="AnalysisResult.id"
    )
    incidents: Mapped[list["Incident"]] = relationship(
        back_populates="task", order_by="Incident.id"
    )


class Attempt(Base):
    __tablename__ = "attempt"
    __table_args__ = (UniqueConstraint("task_id", "attempt_no"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("task.id"), index=True)
    attempt_no: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(32))  # running|succeeded|failed|stuck
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    content_hash: Mapped[str | None] = mapped_column(
        String(80), nullable=True, index=True
    )
    idempotency_key: Mapped[str | None] = mapped_column(
        String(200), unique=True, nullable=True
    )
    ignored: Mapped[bool] = mapped_column(Boolean, default=False)
    job_id: Mapped[str | None] = mapped_column(
        ForeignKey("job.id"), nullable=True, index=True
    )

    task: Mapped[Task] = relationship(back_populates="attempts", foreign_keys=[task_id])
    collection: Mapped["CollectionRecord | None"] = relationship(
        back_populates="attempt", uselist=False
    )


class CollectionRecord(Base):
    __tablename__ = "collection_record"
    id: Mapped[int] = mapped_column(primary_key=True)
    attempt_id: Mapped[int] = mapped_column(ForeignKey("attempt.id"), unique=True)
    raw_answer: Mapped[str] = mapped_column(Text)
    citation_urls: Mapped[list] = mapped_column(JsonType, default=list)
    collected_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    source_snapshot_hash: Mapped[str | None] = mapped_column(String(80), nullable=True)
    source_kind: Mapped[str] = mapped_column(
        String(24), default="official_api", server_default="legacy"
    )
    source_label: Mapped[str] = mapped_column(
        String(200), default="", server_default=""
    )
    source_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    provider_model: Mapped[str] = mapped_column(
        String(160), default="", server_default=""
    )
    provider_response_id: Mapped[str | None] = mapped_column(String(200), nullable=True)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    usage_json: Mapped[dict] = mapped_column(
        JsonType, default=dict, server_default="{}"
    )
    attempt: Mapped[Attempt] = relationship(back_populates="collection")


class AnalysisResult(Base):
    __tablename__ = "analysis_result"
    id: Mapped[int] = mapped_column(primary_key=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("task.id"), index=True)
    attempt_id: Mapped[int | None] = mapped_column(
        ForeignKey("attempt.id"), nullable=True, index=True
    )
    summary: Mapped[str] = mapped_column(Text, default="")
    brand_mentioned: Mapped[bool] = mapped_column(Boolean, default=False)
    recommended: Mapped[bool] = mapped_column(Boolean, default=False)
    evidence_text: Mapped[str] = mapped_column(Text, default="")
    citation_urls: Mapped[list] = mapped_column(JsonType, default=list)
    risk_flags: Mapped[list] = mapped_column(JsonType, default=list)
    model_name: Mapped[str] = mapped_column(String(160), default="")
    prompt_version: Mapped[str] = mapped_column(String(64), default="")
    mode: Mapped[str] = mapped_column(String(16), default="live")
    usage_json: Mapped[dict] = mapped_column(
        JsonType, default=dict, server_default="{}"
    )
    validation_status: Mapped[str] = mapped_column(
        String(16), default="passed"
    )  # passed|failed
    validation_errors: Mapped[list] = mapped_column(JsonType, default=list)
    input_hash: Mapped[str | None] = mapped_column(String(80), nullable=True)
    raw_output: Mapped[dict | None] = mapped_column(JsonType, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    task: Mapped[Task] = relationship(back_populates="analyses")


class MetricSnapshot(Base):
    __tablename__ = "metric_snapshot"
    __table_args__ = (UniqueConstraint("scope_key", "metric_name"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    scope_key: Mapped[str] = mapped_column(
        String(120), index=True
    )  # global | platform:<code>
    metric_name: Mapped[str] = mapped_column(String(80))
    metric_value: Mapped[float] = mapped_column(Float)
    computed_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    source: Mapped[str] = mapped_column(String(80), default="computed")


class Incident(Base):
    __tablename__ = "incident"
    id: Mapped[int] = mapped_column(primary_key=True)
    task_id: Mapped[int | None] = mapped_column(
        ForeignKey("task.id"), nullable=True, index=True
    )
    incident_type: Mapped[str] = mapped_column(String(64), index=True)
    scope_key: Mapped[str | None] = mapped_column(
        String(160), nullable=True
    )  # 快照类用
    detail_json: Mapped[dict] = mapped_column(JsonType, default=dict)
    status: Mapped[str] = mapped_column(
        String(16), default="open", index=True
    )  # open|resolved
    detected_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    resolution_action: Mapped[str | None] = mapped_column(String(64), nullable=True)
    task: Mapped[Task | None] = relationship(back_populates="incidents")


class Job(Base):
    __tablename__ = "job"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    job_type: Mapped[str] = mapped_column(
        String(32), index=True
    )  # import|analyze|inspect|retry
    payload_json: Mapped[dict] = mapped_column(JsonType, default=dict)
    status: Mapped[str] = mapped_column(String(16), default="queued", index=True)
    progress: Mapped[int] = mapped_column(Integer, default=0)
    result_json: Mapped[dict | None] = mapped_column(JsonType, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(
        String(300), unique=True, nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    scheduled_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, server_default="1970-01-01 00:00:00", index=True
    )
    lease_until: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True, index=True
    )
    owner: Mapped[str | None] = mapped_column(String(100), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    active_key: Mapped[str | None] = mapped_column(
        String(160), nullable=True, unique=True
    )
    actor: Mapped[str] = mapped_column(
        String(80), default="system", server_default="system"
    )


class AuditLog(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(primary_key=True)
    actor: Mapped[str] = mapped_column(String(80), default="system")
    action: Mapped[str] = mapped_column(String(80), index=True)
    target_type: Mapped[str] = mapped_column(String(64))
    target_id: Mapped[str] = mapped_column(String(120))
    before_json: Mapped[dict | None] = mapped_column(JsonType, nullable=True)
    after_json: Mapped[dict | None] = mapped_column(JsonType, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class User(Base):
    __tablename__ = "user_account"
    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(80), unique=True)
    password_hash: Mapped[str] = mapped_column(Text)
    role: Mapped[str] = mapped_column(String(16))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class UserSession(Base):
    __tablename__ = "user_session"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("user_account.id"), index=True)
    csrf_token: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    user: Mapped[User] = relationship()


class LoginAttempt(Base):
    __tablename__ = "login_attempt"
    id: Mapped[int] = mapped_column(primary_key=True)
    client_key: Mapped[str] = mapped_column(String(64), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class MonitorPlan(Base):
    __tablename__ = "monitor_plan"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(160))
    asset_ids: Mapped[list] = mapped_column(JsonType)
    intent_ids: Mapped[list] = mapped_column(JsonType)
    platform_codes: Mapped[list] = mapped_column(JsonType)
    schedule_time: Mapped[str] = mapped_column(String(5), default="09:00")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    next_run_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    actor: Mapped[str] = mapped_column(String(80))


class WorkerHeartbeat(Base):
    __tablename__ = "worker_heartbeat"
    id: Mapped[str] = mapped_column(String(100), primary_key=True)
    last_seen: Mapped[datetime] = mapped_column(DateTime, index=True)


class CallQuota(Base):
    __tablename__ = "call_quota"
    __table_args__ = (UniqueConstraint("provider", "business_date"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    provider: Mapped[str] = mapped_column(String(64))
    business_date: Mapped[date] = mapped_column(Date)
    calls: Mapped[int] = mapped_column(Integer, default=0)
