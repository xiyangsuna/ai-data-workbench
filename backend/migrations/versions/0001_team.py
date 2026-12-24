from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0001_team"
down_revision = None
branch_labels = None
depends_on = None

C, T, F = sa.Column, sa.Table, sa.ForeignKey
I, B, D, DT, X = sa.Integer, sa.Boolean, sa.Date, sa.DateTime, sa.Text
J = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")
M = sa.MetaData()

T(
    "brand",
    M,
    C("id", I, primary_key=True),
    C("name", sa.String(120), nullable=False, unique=True),
    C("enabled", B, nullable=False, server_default=sa.true()),
)
T(
    "product",
    M,
    C("id", I, primary_key=True),
    C("brand_id", I, F("brand.id"), nullable=False, index=True),
    C("name", sa.String(160), nullable=False),
    C("enabled", B, nullable=False, server_default=sa.true()),
)
T(
    "asset",
    M,
    C("id", I, primary_key=True),
    C("brand_id", I, F("brand.id"), nullable=False, index=True),
    C("product_id", I, F("product.id"), index=True),
    C("name", sa.String(160), nullable=False),
    C("asset_type", sa.String(32), nullable=False),
    C("enabled", B, nullable=False, server_default=sa.true()),
)
T(
    "platform",
    M,
    C("id", I, primary_key=True),
    C("code", sa.String(64), nullable=False, unique=True),
    C("name", sa.String(120), nullable=False),
)
T(
    "intent",
    M,
    C("id", I, primary_key=True),
    C("question_text", X, nullable=False),
    C("intent_type", sa.String(64), nullable=False),
    C("enabled", B, nullable=False, server_default=sa.true()),
)
T(
    "connector",
    M,
    C("id", I, primary_key=True),
    C("platform_id", I, F("platform.id"), nullable=False, unique=True),
    C("config_json", J, nullable=False),
    C("enabled", B, nullable=False),
)
T(
    "monitor_plan",
    M,
    C("id", I, primary_key=True),
    C("name", sa.String(160), nullable=False),
    C("asset_ids", J, nullable=False),
    C("intent_ids", J, nullable=False),
    C("platform_codes", J, nullable=False),
    C("schedule_time", sa.String(5), nullable=False),
    C("enabled", B, nullable=False),
    C("next_run_at", DT, nullable=False, index=True),
    C("last_error", X),
    C("actor", sa.String(80), nullable=False),
)
T(
    "job",
    M,
    C("id", sa.String(64), primary_key=True),
    C("job_type", sa.String(32), nullable=False, index=True),
    C("payload_json", J, nullable=False),
    C("status", sa.String(16), nullable=False, index=True),
    C("progress", I, nullable=False),
    C("result_json", J),
    C("error", X),
    C("idempotency_key", sa.String(300), unique=True),
    C("created_at", DT, nullable=False),
    C("finished_at", DT),
    C(
        "scheduled_at",
        DT,
        nullable=False,
        server_default="1970-01-01 00:00:00",
        index=True,
    ),
    C("lease_until", DT, index=True),
    C("owner", sa.String(100)),
    C("attempts", I, nullable=False, server_default="0"),
    C("active_key", sa.String(160), unique=True),
    C("actor", sa.String(80), nullable=False, server_default="system"),
)
T(
    "task",
    M,
    C("id", I, primary_key=True),
    C("task_key", sa.String(160), nullable=False, index=True, unique=True),
    C("asset_id", I, F("asset.id"), nullable=False, index=True),
    C("platform_id", I, F("platform.id"), nullable=False, index=True),
    C("intent_id", I, F("intent.id"), nullable=False),
    C("business_date", D, nullable=False, index=True),
    C("execution_status", sa.String(32), nullable=False, index=True),
    C("analysis_status", sa.String(32), nullable=False, index=True),
    C("health_flags", J, nullable=False),
    C(
        "current_attempt_id",
        I,
        F("attempt.id", name="fk_task_current_attempt", use_alter=True),
    ),
    C("marked_invalid", B, nullable=False),
    C("version", I, nullable=False),
    C(
        "data_origin",
        sa.String(24),
        nullable=False,
        server_default="legacy",
        index=True,
    ),
    C("scheduled_at", DT),
    C("deadline_at", DT),
    C("plan_id", I, F("monitor_plan.id", name="fk_task_plan_id")),
)
T(
    "attempt",
    M,
    C("id", I, primary_key=True),
    C("task_id", I, F("task.id"), nullable=False, index=True),
    C("attempt_no", I, nullable=False),
    C("status", sa.String(32), nullable=False),
    C("started_at", DT),
    C("finished_at", DT),
    C("failure_reason", X),
    C("content_hash", sa.String(80), index=True),
    C("idempotency_key", sa.String(200), unique=True),
    C("ignored", B, nullable=False),
    C("job_id", sa.String(64), F("job.id", name="fk_attempt_job_id"), index=True),
    sa.UniqueConstraint("task_id", "attempt_no"),
)
T(
    "collection_record",
    M,
    C("id", I, primary_key=True),
    C("attempt_id", I, F("attempt.id"), nullable=False, unique=True),
    C("raw_answer", X, nullable=False),
    C("citation_urls", J, nullable=False),
    C("collected_at", DT),
    C("source_snapshot_hash", sa.String(80)),
    C("source_kind", sa.String(24), nullable=False, server_default="legacy"),
    C("source_label", sa.String(200), nullable=False, server_default=""),
    C("source_url", X),
    C("provider_model", sa.String(160), nullable=False, server_default=""),
    C("provider_response_id", sa.String(200)),
    C("latency_ms", I),
    C("usage_json", J, nullable=False, server_default="{}"),
)
T(
    "analysis_result",
    M,
    C("id", I, primary_key=True),
    C("task_id", I, F("task.id"), nullable=False, index=True),
    C("attempt_id", I, F("attempt.id"), index=True),
    C("summary", X, nullable=False),
    C("brand_mentioned", B, nullable=False),
    C("recommended", B, nullable=False),
    C("evidence_text", X, nullable=False),
    C("citation_urls", J, nullable=False),
    C("risk_flags", J, nullable=False),
    C("model_name", sa.String(160), nullable=False),
    C("prompt_version", sa.String(64), nullable=False),
    C("mode", sa.String(16), nullable=False),
    C("validation_status", sa.String(16), nullable=False),
    C("validation_errors", J, nullable=False),
    C("input_hash", sa.String(80)),
    C("raw_output", J),
    C("created_at", DT, nullable=False),
    C("usage_json", J, nullable=False, server_default="{}"),
)
T(
    "metric_snapshot",
    M,
    C("id", I, primary_key=True),
    C("scope_key", sa.String(120), nullable=False, index=True),
    C("metric_name", sa.String(80), nullable=False),
    C("metric_value", sa.Float, nullable=False),
    C("computed_at", DT, nullable=False),
    C("source", sa.String(80), nullable=False),
    sa.UniqueConstraint("scope_key", "metric_name"),
)
T(
    "incident",
    M,
    C("id", I, primary_key=True),
    C("task_id", I, F("task.id"), index=True),
    C("incident_type", sa.String(64), nullable=False, index=True),
    C("scope_key", sa.String(160)),
    C("detail_json", J, nullable=False),
    C("status", sa.String(16), nullable=False, index=True),
    C("detected_at", DT, nullable=False),
    C("resolved_at", DT),
    C("resolution_action", sa.String(64)),
)
T(
    "audit_log",
    M,
    C("id", I, primary_key=True),
    C("actor", sa.String(80), nullable=False),
    C("action", sa.String(80), nullable=False, index=True),
    C("target_type", sa.String(64), nullable=False),
    C("target_id", sa.String(120), nullable=False),
    C("before_json", J),
    C("after_json", J),
    C("created_at", DT, nullable=False),
)
T(
    "user_account",
    M,
    C("id", I, primary_key=True),
    C("username", sa.String(80), nullable=False, unique=True),
    C("password_hash", X, nullable=False),
    C("role", sa.String(16), nullable=False),
    C("enabled", B, nullable=False),
    C("created_at", DT, nullable=False),
)
T(
    "user_session",
    M,
    C("token_hash", sa.String(64), primary_key=True),
    C("user_id", I, F("user_account.id"), nullable=False, index=True),
    C("csrf_token", sa.String(64), nullable=False),
    C("expires_at", DT, nullable=False, index=True),
)
T(
    "login_attempt",
    M,
    C("id", I, primary_key=True),
    C("client_key", sa.String(64), nullable=False, index=True),
    C("created_at", DT, nullable=False, index=True),
)
T(
    "worker_heartbeat",
    M,
    C("id", sa.String(100), primary_key=True),
    C("last_seen", DT, nullable=False, index=True),
)
T(
    "call_quota",
    M,
    C("id", I, primary_key=True),
    C("provider", sa.String(64), nullable=False),
    C("business_date", D, nullable=False),
    C("calls", I, nullable=False),
    sa.UniqueConstraint("provider", "business_date"),
)


def upgrade():
    bind = op.get_bind()
    M.create_all(bind, checkfirst=True)
    for table in M.sorted_tables:
        existing = {c["name"] for c in sa.inspect(bind).get_columns(table.name)}
        missing = [c for c in table.columns if c.name not in existing]
        if missing:
            with op.batch_alter_table(
                table.name,
                naming_convention={"fk": "fk_%(table_name)s_%(column_0_name)s"},
            ) as batch:
                for column in missing:
                    foreign = [
                        F(f.target_fullname, name=f.name) for f in column.foreign_keys
                    ]
                    batch.add_column(
                        C(
                            column.name,
                            column.type,
                            *foreign,
                            nullable=column.nullable,
                            server_default=column.server_default,
                        )
                    )
                    if column.unique:
                        batch.create_unique_constraint(
                            f"uq_{table.name}_{column.name}", [column.name]
                        )
        indexes = {i["name"] for i in sa.inspect(bind).get_indexes(table.name)}
        for index in table.indexes:
            if index.name not in indexes:
                index.create(bind)
    if bind.dialect.name == "postgresql":
        constraints = sa.inspect(bind).get_foreign_keys("task")
        if not any(
            c["constrained_columns"] == ["current_attempt_id"] for c in constraints
        ):
            op.create_foreign_key(
                "fk_task_current_attempt",
                "task",
                "attempt",
                ["current_attempt_id"],
                ["id"],
            )
    op.execute(sa.text("UPDATE connector SET enabled = false, config_json = '{}'"))
    op.execute(
        sa.text(
            "UPDATE job SET status='failed', error='legacy_job_not_replayable', active_key=NULL WHERE status IN ('queued','running')"
        )
    )


def downgrade():
    raise RuntimeError(
        "This migration preserves historical data; restore a verified backup into a separate database instead of destructive downgrade"
    )
