from __future__ import annotations

from pathlib import Path

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from .config import Settings
from .models import Platform

PLATFORMS = {
    "chatgpt": "OpenAI API",
    "gemini": "Gemini API",
    "perplexity": "Perplexity API",
}


def make_engine(settings: Settings):
    if settings.database_url.startswith("sqlite:///"):
        path = settings.database_url.removeprefix("sqlite:///")
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
    return create_engine(
        settings.database_url,
        pool_pre_ping=True,
        connect_args={"check_same_thread": False, "timeout": 30}
        if settings.database_url.startswith("sqlite")
        else {},
    )


def migrate(settings: Settings) -> None:
    from alembic import command
    from alembic.config import Config

    root = Path(__file__).resolve().parent.parent
    config = Config(str(root / "alembic.ini"))
    config.set_main_option("script_location", str(root / "migrations"))
    config.set_main_option("sqlalchemy.url", settings.database_url.replace("%", "%%"))
    command.upgrade(config, "head")


def initialize_platforms(engine) -> None:
    with sessionmaker(bind=engine)() as db:
        for code, name in PLATFORMS.items():
            row = db.scalar(select(Platform).where(Platform.code == code))
            if row is None:
                db.add(Platform(code=code, name=name))
            else:
                row.name = name
        db.commit()
