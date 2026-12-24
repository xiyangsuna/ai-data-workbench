from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

Name = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)
]
Username = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=3, max_length=80, pattern=r"^[\w.@-]+$"
    ),
]
Role = Literal["admin", "operator", "viewer"]
PlatformCode = Literal["chatgpt", "gemini", "perplexity"]


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LoginBody(Body):
    username: Username
    password: str = Field(min_length=1, max_length=256)


class UserBody(Body):
    username: Username
    password: str = Field(min_length=12, max_length=256)
    role: Role


class UserUpdate(Body):
    role: Role
    enabled: bool
    password: str | None = Field(default=None, min_length=12, max_length=256)


class BrandBody(Body):
    name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)
    ]
    enabled: bool = True


class ProductBody(Body):
    name: Name
    brand_id: int = Field(gt=0)
    enabled: bool = True


class AssetBody(ProductBody):
    product_id: int | None = Field(default=None, gt=0)
    asset_type: Literal["brand", "product"]


class IntentBody(Body):
    question_text: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=5000)
    ]
    intent_type: Name = "monitoring"
    enabled: bool = True


class ConnectorBody(Body):
    enabled: bool


class PlanBody(Body):
    name: Name
    asset_ids: list[int] = Field(min_length=1, max_length=100)
    intent_ids: list[int] = Field(min_length=1, max_length=100)
    platform_codes: list[PlatformCode] = Field(min_length=1, max_length=3)
    schedule_time: str = Field(default="09:00", pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")
    enabled: bool = False

    @field_validator("asset_ids", "intent_ids", "platform_codes")
    @classmethod
    def unique(cls, value):
        if len(value) != len(set(value)) or any(
            isinstance(v, int) and v <= 0 for v in value
        ):
            raise ValueError("entries must be unique and IDs positive")
        return value


class ExecuteBody(Body):
    confirm: Literal[True]


class ResolveBody(Body):
    action: Literal["retry_collect", "reparse", "mark_invalid", "resync_snapshot"]


class ImportRow(Body):
    asset_id: int = Field(gt=0)
    intent_id: int = Field(gt=0)
    platform: PlatformCode
    business_date: date
    raw_answer: str = Field(min_length=1, max_length=200000)
    collected_at: datetime
    source_label: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
    ]
    source_url: str | None = Field(default=None, max_length=2048)
    citation_urls: list[str] = Field(default_factory=list, max_length=100)
    provider_model: str = Field(default="", max_length=160)

    @field_validator("collected_at")
    @classmethod
    def timezone_required(cls, value):
        if value.tzinfo is None:
            raise ValueError("collected_at must include a timezone")
        return value

    @field_validator("raw_answer")
    @classmethod
    def nonempty(cls, value):
        if not value.strip():
            raise ValueError("raw_answer cannot be blank")
        return value

    @field_validator("source_url", "citation_urls")
    @classmethod
    def public_url_format(cls, value):
        urls = value if isinstance(value, list) else [value] if value else []
        for url in urls:
            parsed = urlsplit(url)
            if (
                len(url) > 2048
                or parsed.scheme not in {"http", "https"}
                or not parsed.hostname
                or parsed.username
                or parsed.password
            ):
                raise ValueError("source URLs must be HTTP(S) without credentials")
        return value
