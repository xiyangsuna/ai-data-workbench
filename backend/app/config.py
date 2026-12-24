from __future__ import annotations

import ipaddress
import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo


def secret(name: str) -> str | None:
    value = os.getenv(name)
    file = os.getenv(f"{name}_FILE")
    if value and file:
        raise ValueError(f"configure only one of {name} and {name}_FILE")
    if file:
        value = Path(file).read_text(encoding="utf-8").strip()
    return value or None


def validate_endpoint(url: str) -> None:
    parsed = urlsplit(url)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username
        or parsed.password
    ):
        raise ValueError("model endpoint must be an HTTPS URL without credentials")
    host = parsed.hostname.lower()
    if host == "localhost" or host.endswith((".local", ".internal", ".localhost")):
        raise ValueError("model endpoint must be public")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return
    if not address.is_global:
        raise ValueError("model endpoint must be public")


@dataclass(frozen=True)
class Settings:
    database_url: str = "sqlite:///./workbench.db"
    environment: str = "development"
    llm_base_url: str = "https://api.openai.com/v1"
    llm_api_key: str | None = None
    llm_model: str = "gpt-4o-mini"
    openai_api_key: str | None = None
    openai_model: str = "gpt-4o-mini"
    gemini_api_key: str | None = None
    gemini_model: str = "gemini-2.5-flash"
    perplexity_api_key: str | None = None
    perplexity_model: str = "sonar"
    business_timezone: str = "Asia/Shanghai"
    cookie_secure: bool = False
    session_hours: int = 12
    llm_timeout_seconds: float = 60
    llm_max_retries: int = 2
    stuck_threshold_minutes: int = 30
    worker_poll_seconds: float = 2
    lease_seconds: int = 120
    max_job_attempts: int = 3
    max_batch_tasks: int = 100
    daily_call_limit: int = 200
    platform_concurrency: int = 1
    upload_max_bytes: int = 5 * 1024 * 1024
    import_max_rows: int = 1000
    inspection_minutes: int = 15
    auto_migrate: bool = False

    def __post_init__(self):
        for prefix in ("postgres://", "postgresql://"):
            if self.database_url.startswith(prefix):
                object.__setattr__(
                    self,
                    "database_url",
                    "postgresql+psycopg://" + self.database_url.removeprefix(prefix),
                )
                break
        validate_endpoint(self.llm_base_url)
        ZoneInfo(self.business_timezone)
        if self.environment == "production":
            if not self.database_url.startswith("postgresql+psycopg://"):
                raise ValueError("production requires PostgreSQL")
            password = urlsplit(self.database_url).password
            if not password or "CHANGE_ME" in password:
                raise ValueError(
                    "production requires explicitly configured database credentials"
                )
            if not self.cookie_secure:
                raise ValueError("production requires secure session cookies and HTTPS")
        for name in (
            "session_hours",
            "lease_seconds",
            "max_job_attempts",
            "max_batch_tasks",
            "daily_call_limit",
            "platform_concurrency",
            "upload_max_bytes",
            "import_max_rows",
            "inspection_minutes",
        ):
            if getattr(self, name) <= 0:
                raise ValueError(f"{name} must be positive")
        if self.llm_timeout_seconds <= 0 or self.worker_poll_seconds <= 0:
            raise ValueError("timeouts must be positive")
        if not 0 <= self.llm_max_retries <= 5:
            raise ValueError("LLM_MAX_RETRIES must be between 0 and 5")

    @classmethod
    def from_env(cls) -> "Settings":
        production = os.getenv("APP_ENV", "development") == "production"
        return cls(
            database_url=secret("DATABASE_URL") or cls.database_url,
            environment=os.getenv("APP_ENV", "development"),
            llm_base_url=os.getenv("LLM_BASE_URL", cls.llm_base_url),
            llm_api_key=secret("LLM_API_KEY") or secret("OPENAI_API_KEY"),
            llm_model=os.getenv("LLM_MODEL", os.getenv("OPENAI_MODEL", cls.llm_model)),
            openai_api_key=secret("OPENAI_API_KEY"),
            openai_model=os.getenv("OPENAI_MODEL", cls.openai_model),
            gemini_api_key=secret("GEMINI_API_KEY") or secret("GOOGLE_API_KEY"),
            gemini_model=os.getenv("GEMINI_MODEL", cls.gemini_model),
            perplexity_api_key=secret("PERPLEXITY_API_KEY"),
            perplexity_model=os.getenv("PERPLEXITY_MODEL", cls.perplexity_model),
            business_timezone=os.getenv("BUSINESS_TIMEZONE", cls.business_timezone),
            cookie_secure=os.getenv("COOKIE_SECURE", str(production)).lower()
            in {"1", "true"},
            session_hours=int(os.getenv("SESSION_HOURS", "12")),
            llm_timeout_seconds=float(os.getenv("LLM_TIMEOUT_SECONDS", "60")),
            llm_max_retries=int(os.getenv("LLM_MAX_RETRIES", "2")),
            worker_poll_seconds=float(os.getenv("WORKER_POLL_SECONDS", "2")),
            lease_seconds=int(os.getenv("JOB_LEASE_SECONDS", "120")),
            max_job_attempts=int(os.getenv("MAX_JOB_ATTEMPTS", "3")),
            max_batch_tasks=int(os.getenv("MAX_BATCH_TASKS", "100")),
            daily_call_limit=int(os.getenv("DAILY_CALL_LIMIT", "200")),
            platform_concurrency=int(os.getenv("PLATFORM_CONCURRENCY", "1")),
            upload_max_bytes=int(
                os.getenv("UPLOAD_MAX_BYTES", str(cls.upload_max_bytes))
            ),
            import_max_rows=int(os.getenv("IMPORT_MAX_ROWS", "1000")),
            inspection_minutes=int(os.getenv("INSPECTION_MINUTES", "15")),
            auto_migrate=os.getenv("AUTO_MIGRATE", "0") == "1",
        )

    @property
    def live_configured(self) -> bool:
        return bool(self.llm_api_key and self.llm_model)

    def provider(self, code: str) -> tuple[str | None, str]:
        return {
            "chatgpt": (self.openai_api_key, self.openai_model),
            "gemini": (self.gemini_api_key, self.gemini_model),
            "perplexity": (self.perplexity_api_key, self.perplexity_model),
        }.get(code, (None, ""))
