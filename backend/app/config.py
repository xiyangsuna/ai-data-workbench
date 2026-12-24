from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    database_url: str = "sqlite:///./workbench.db"
    analyzer_mode: str = "mock"  # mock | live
    llm_base_url: str = "https://api.openai.com/v1"
    llm_api_key: str | None = None
    llm_model: str = "gpt-4o-mini"
    stuck_threshold_minutes: int = 30
    jobs_sync: bool = False
    llm_timeout_seconds: float = 60.0
    llm_max_retries: int = 2  # 仅网络/429/5xx 瞬时失败重试

    def __post_init__(self):
        # 云厂商常给 postgres://，SQLAlchemy+psycopg 需显式驱动
        url = self.database_url
        for prefix in ("postgres://", "postgresql://"):
            if url.startswith(prefix):
                object.__setattr__(
                    self, "database_url",
                    "postgresql+psycopg://" + url.removeprefix(prefix))
                break

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            database_url=os.getenv("DATABASE_URL", cls.database_url),
            analyzer_mode=os.getenv("ANALYZER_MODE", "mock").lower(),
            llm_base_url=os.getenv("LLM_BASE_URL", os.getenv("OPENAI_BASE_URL", cls.llm_base_url)),
            llm_api_key=os.getenv("LLM_API_KEY") or os.getenv("OPENAI_API_KEY") or None,
            llm_model=os.getenv("LLM_MODEL", os.getenv("OPENAI_MODEL", cls.llm_model)),
            stuck_threshold_minutes=int(os.getenv("STUCK_THRESHOLD_MINUTES", "30")),
            jobs_sync=os.getenv("JOBS_SYNC", "").lower() in {"1", "true", "yes"},
            llm_timeout_seconds=float(os.getenv("LLM_TIMEOUT_SECONDS", "60")),
            llm_max_retries=max(0, int(os.getenv("LLM_MAX_RETRIES", "2"))),
        )

    @property
    def live_configured(self) -> bool:
        return bool(self.llm_api_key)
