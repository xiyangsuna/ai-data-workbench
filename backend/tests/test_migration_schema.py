from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import inspect

from app.database import make_engine, migrate
from app.models import Base


def test_migrations_match_models_and_are_repeatable(settings):
    migrate(settings)
    migrate(settings)
    engine = make_engine(settings)
    with engine.connect() as connection:
        context = MigrationContext.configure(connection)
        assert compare_metadata(context, Base.metadata) == []
        assert any(
            index["name"] == "ix_analysis_result_attempt_id"
            for index in inspect(connection).get_indexes("analysis_result")
        )
    engine.dispose()
