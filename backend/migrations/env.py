from alembic import context
from sqlalchemy import engine_from_config, pool

from app.config import Settings
from app.models import Base

config = context.config
if config.get_main_option("sqlalchemy.url") == "sqlite:///./workbench.db":
    config.set_main_option(
        "sqlalchemy.url", Settings.from_env().database_url.replace("%", "%%")
    )


def run():
    connectable = engine_from_config(
        config.get_section(config.config_ini_section),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=Base.metadata,
            render_as_batch=connection.dialect.name == "sqlite",
        )
        with context.begin_transaction():
            context.run_migrations()
    connectable.dispose()


if context.is_offline_mode():
    raise RuntimeError(
        "Run migrations against a connected database; legacy schema inspection is required"
    )
else:
    run()
