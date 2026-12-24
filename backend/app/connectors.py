from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol
from urllib.parse import urlsplit

from .config import Settings
from .models import Task
from .providers import ProviderError, request_json


@dataclass
class CollectedAnswer:
    raw_answer: str
    citation_urls: list[str]
    source: str
    model: str = ""
    response_id: str | None = None
    latency_ms: int | None = None
    usage: dict = field(default_factory=dict)


class Collector(Protocol):
    code: str

    def collect(
        self, task: Task, charge: Callable[[], None] | None = None
    ) -> CollectedAnswer: ...


def citation_urls(values: list) -> list[str]:
    return list(
        dict.fromkeys(
            v
            for v in values
            if isinstance(v, str)
            and urlsplit(v).scheme in ("https", "http")
            and urlsplit(v).hostname
        )
    )


class OfficialCollector:
    def __init__(self, code: str, settings: Settings):
        self.code, self.settings = code, settings

    def collect(
        self, task: Task, charge: Callable[[], None] | None = None
    ) -> CollectedAnswer:
        key, model = self.settings.provider(self.code)
        if not key or not model:
            raise ProviderError("platform_not_configured")
        start = time.monotonic()
        question = task.intent.question_text
        citations: list = []
        try:
            if self.code == "gemini":
                from urllib.parse import quote

                data = request_json(
                    self.settings,
                    f"https://generativelanguage.googleapis.com/v1beta/models/{quote(model, safe='')}:generateContent",
                    {"x-goog-api-key": key},
                    {"contents": [{"role": "user", "parts": [{"text": question}]}]},
                    charge,
                )
                candidate = data["candidates"][0]
                answer = "\n".join(
                    p["text"]
                    for p in candidate["content"]["parts"]
                    if isinstance(p.get("text"), str)
                )
                citations = [
                    c.get("web", {}).get("uri")
                    for c in candidate.get("groundingMetadata", {}).get(
                        "groundingChunks", []
                    )
                ]
                actual_model, response_id, usage = (
                    data.get("modelVersion", model),
                    data.get("responseId"),
                    data.get("usageMetadata", {}),
                )
            elif self.code == "chatgpt":
                data = request_json(
                    self.settings,
                    "https://api.openai.com/v1/responses",
                    {"Authorization": f"Bearer {key}"},
                    {"model": model, "input": question},
                    charge,
                )
                texts = []
                for item in data.get("output", []):
                    for part in item.get("content", []):
                        if part.get("type") == "output_text":
                            texts.append(part["text"])
                            citations.extend(
                                a.get("url")
                                for a in part.get("annotations", [])
                                if a.get("type") == "url_citation"
                            )
                answer = "\n".join(texts)
                actual_model, response_id, usage = (
                    data.get("model", model),
                    data.get("id"),
                    data.get("usage", {}),
                )
            elif self.code == "perplexity":
                data = request_json(
                    self.settings,
                    "https://api.perplexity.ai/chat/completions",
                    {"Authorization": f"Bearer {key}"},
                    {
                        "model": model,
                        "messages": [{"role": "user", "content": question}],
                    },
                    charge,
                )
                answer = data["choices"][0]["message"]["content"]
                citations = data.get("citations", [])
                actual_model, response_id, usage = (
                    data.get("model", model),
                    data.get("id"),
                    data.get("usage", {}),
                )
            else:
                raise ProviderError("unsupported_platform")
            if not isinstance(answer, str) or not answer.strip():
                raise ProviderError("provider_empty_answer")
            if len(answer) > 200_000 or not isinstance(usage, dict):
                raise ProviderError("provider_invalid_response")
            return CollectedAnswer(
                answer,
                citation_urls(citations),
                "official_api",
                str(actual_model),
                str(response_id) if response_id else None,
                round((time.monotonic() - start) * 1000),
                usage,
            )
        except (KeyError, IndexError, TypeError, AttributeError, ValueError):
            raise ProviderError("provider_invalid_response")


def get_collector(platform_code: str, settings: Settings) -> Collector:
    if platform_code not in ("chatgpt", "gemini", "perplexity"):
        raise ProviderError("unsupported_platform")
    return OfficialCollector(platform_code, settings)
