from __future__ import annotations

import time
from collections.abc import Callable

import httpx

from .config import Settings


class ProviderError(Exception):
    def __init__(self, code: str, retryable: bool = False):
        self.code, self.retryable = code, retryable
        super().__init__(code)


def request_json(
    settings: Settings,
    url: str,
    headers: dict,
    body: dict,
    charge: Callable[[], None] | None = None,
) -> dict:
    for attempt in range(settings.llm_max_retries + 1):
        delay = min(2**attempt, 8)
        try:
            if charge:
                charge()
            with httpx.Client(
                timeout=settings.llm_timeout_seconds,
                trust_env=False,
                follow_redirects=False,
            ) as client:
                response = client.post(url, headers=headers, json=body)
            if response.status_code in (401, 403):
                raise ProviderError("provider_credentials_rejected")
            if response.status_code == 429 or response.status_code >= 500:
                if response.status_code == 429:
                    try:
                        delay = max(
                            delay, float(response.headers.get("Retry-After", delay))
                        )
                    except ValueError:
                        raise ProviderError("provider_rate_limited", True)
                error = ProviderError(
                    "provider_rate_limited"
                    if response.status_code == 429
                    else "provider_unavailable",
                    True,
                )
                if attempt == settings.llm_max_retries or delay > 60:
                    raise error
            elif not 200 <= response.status_code < 300:
                raise ProviderError(f"provider_http_{response.status_code}")
            else:
                if len(response.content) > 2 * 1024 * 1024:
                    raise ProviderError("provider_response_too_large")
                try:
                    data = response.json()
                except ValueError:
                    raise ProviderError("provider_invalid_json")
                if not isinstance(data, dict):
                    raise ProviderError("provider_invalid_response")
                return data
        except (httpx.TimeoutException, httpx.TransportError):
            if attempt == settings.llm_max_retries:
                raise ProviderError("provider_network_failure", True)
        if attempt < settings.llm_max_retries:
            time.sleep(delay)
    raise ProviderError("provider_unavailable", True)
