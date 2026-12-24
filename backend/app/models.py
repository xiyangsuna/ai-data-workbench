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


class Product(Base):
    __tablename__ = "product"
    id: Mapped[int] = mapped_column(primary_key=True)
    brand_id: Mapped[int] = mapped_column(ForeignKey("brand.id"), index=True)
    name: Mapped[str] = mapped_column(String(160))
    brand: Mapped[Brand] = relationship()


class Asset(Base):
    __tablename__ = "asset"
    id: Mapped[int] = mapped_column(primary_key=True)
    brand_id: Mapped[int] = mapped_column(ForeignKey("brand.id"), index=True)
    product_id: Mapped[int | None] = mapped_column(ForeignKey("product.id"), nullable=True, index=True)
    name: Mapped[str] = mapped_column(String(160))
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
    execution_status: Mapped[str] = mapped_column(String(32), default="pending", index=True)
    analysis_status: Mapped[str] = mapped_column(String(32), default="not_started", index=True)
    health_flags: Mapped[list] = mapped_column(JsonType, default=list)
    current_attempt_id: Mapped[int | None] = mapped_column(
        ForeignKey("attempt.id", use_alter=True), nullable=True
    )
    marked_invalid: Mapped[bool] = mapped_column(Boolean, default=False)
    version: Mapped[int] = mapped_column(Integer, default=1)

    asset: Mapped[Asset] = relationship()
    platform: Mapped[Platform] = relationship()
    intent: Mapped[Intent] = relationship()
    attempts: Mapped[list["Attempt"]] = relationship(
        back_populates="task", foreign_keys="Attempt.task_id", order_by="Attempt.attempt_no"
    )
    analyses: Mapped[list["AnalysisResult"]] = relationship(
        back_populates="task", order_by="AnalysisResult.id"
    )
    incidents: Mapped[list["Incident"]] = relationship(back_populates="task", order_by="Incident.id")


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
    content_hash: Mapped[str | None] = mapped_column(String(80), nullable=True, index=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(200), unique=True, nullable=True)
    ignored: Mapped[bool] = mapped_column(Boolean, default=False)  # 重复投递被人工标记无效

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
    attempt: Mapped[Attempt] = relationship(back_populates="collection")


class AnalysisResult(Base):
    __tablename__ = "analysis_result"
    id: Mapped[int] = mapped_column(primary_key=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("task.id"), index=True)
    attempt_id: Mapped[int | None] = mapped_column(ForeignKey("attempt.id"), nullable=True)
    summary: Mapped[str] = mapped_column(Text, default="")
    brand_mentioned: Mapped[bool] = mapped_column(Boolean, default=False)
    recommended: Mapped[bool] = mapped_column(Boolean, default=False)
    evidence_text: Mapped[str] = mapped_column(Text, default="")
    citation_urls: Mapped[list] = mapped_column(JsonType, default=list)
    risk_flags: Mapped[list] = mapped_column(JsonType, default=list)
    model_name: Mapped[str] = mapped_column(String(160), default="")
    prompt_version: Mapped[str] = mapped_column(String(64), default="")
    mode: Mapped[str] = mapped_column(String(16), default="mock")  # mock|live|seed
    validation_status: Mapped[str] = mapped_column(String(16), default="passed")  # passed|failed
    validation_errors: Mapped[list] = mapped_column(JsonType, default=list)
    input_hash: Mapped[str | None] = mapped_column(String(80), nullable=True)
    raw_output: Mapped[dict | None] = mapped_column(JsonType, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    task: Mapped[Task] = relationship(back_populates="analyses")


class MetricSnapshot(Base):
    __tablename__ = "metric_snapshot"
    __table_args__ = (UniqueConstraint("scope_key", "metric_name"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    scope_key: Mapped[str] = mapped_column(String(120), index=True)  # global | platform:<code>
    metric_name: Mapped[str] = mapped_column(String(80))
    metric_value: Mapped[float] = mapped_column(Float)
    computed_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    source: Mapped[str] = mapped_column(String(80), default="seed")


class Incident(Base):
    __tablename__ = "incident"
    id: Mapped[int] = mapped_column(primary_key=True)
    task_id: Mapped[int | None] = mapped_column(ForeignKey("task.id"), nullable=True, index=True)
    incident_type: Mapped[str] = mapped_column(String(64), index=True)
    scope_key: Mapped[str | None] = mapped_column(String(160), nullable=True)  # 快照类用
    detail_json: Mapped[dict] = mapped_column(JsonType, default=dict)
    status: Mapped[str] = mapped_column(String(16), default="open", index=True)  # open|resolved
    detected_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    resolution_action: Mapped[str | None] = mapped_column(String(64), nullable=True)
    task: Mapped[Task | None] = relationship(back_populates="incidents")


class Job(Base):
    __tablename__ = "job"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    job_type: Mapped[str] = mapped_column(String(32), index=True)  # import|analyze|inspect|retry
    payload_json: Mapped[dict] = mapped_column(JsonType, default=dict)
    status: Mapped[str] = mapped_column(String(16), default="queued", index=True)
    progress: Mapped[int] = mapped_column(Integer, default=0)
    result_json: Mapped[dict | None] = mapped_column(JsonType, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(300), unique=True, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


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


class RecoveryFixture(Base):
    """补采输入：seed 为缺失/失败/卡住任务预置的回放回答。"""

    __tablename__ = "recovery_fixture"
    id: Mapped[int] = mapped_column(primary_key=True)
    task_key: Mapped[str] = mapped_column(String(160), unique=True, index=True)
    raw_answer: Mapped[str] = mapped_column(Text)
    citation_urls: Mapped[list] = mapped_column(JsonType, default=list)
