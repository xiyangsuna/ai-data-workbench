from alembic import op
import sqlalchemy as sa

revision = "0002_analysis_index"
down_revision = "0001_team"
branch_labels = None
depends_on = None


def upgrade():
    if not any(
        i["name"] == "ix_analysis_result_attempt_id"
        for i in sa.inspect(op.get_bind()).get_indexes("analysis_result")
    ):
        op.create_index(
            "ix_analysis_result_attempt_id", "analysis_result", ["attempt_id"]
        )


def downgrade():
    op.drop_index("ix_analysis_result_attempt_id", table_name="analysis_result")
