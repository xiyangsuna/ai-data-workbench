import json
from dataclasses import replace

import httpx
import pytest

from app import analyzer, providers
from app.connectors import get_collector
from app.models import Intent, Task
from app.providers import ProviderError
from tests.conftest import REAL_CLIENT


def output(**changes):
    return {
        "summary": "测试结论",
        "brand_mentioned": False,
        "recommended": False,
        "evidence_text": "测试专用文本",
        "citation_urls": [],
        "risk_flags": [],
        **changes,
    }


def test_evidence_substring_and_citation_rules():
    assert analyzer.validate_output(output(), "回答仅为测试专用文本。", []) == []
    assert "evidence_not_substring" in analyzer.validate_output(
        output(evidence_text="不在原文"), "原文", []
    )
    assert "citation_not_in_source" in analyzer.validate_output(
        output(citation_urls=["https://untrusted.invalid"]), "测试专用文本", []
    )
    assert "recommended_without_mention" in analyzer.validate_output(
        output(recommended=True), "测试专用文本", []
    )


def test_analyzer_rejects_missing_configuration(settings):
    with pytest.raises(ProviderError, match="analysis_not_configured"):
        analyzer.live_analyze(settings, "原文", "资产", "品牌", "问题", [])


def test_real_protocol_analysis_appends_and_validates(imported, monkeypatch):
    settings = replace(imported.app.state.settings, llm_api_key="test-only-key")
    imported.app.state.settings = settings

    def handler(request):
        body = json.loads(request.content)
        assert body["messages"][0]["role"] == "system"
        return httpx.Response(
            200,
            json={
                "model": "test-provider-model",
                "choices": [
                    {"message": {"content": json.dumps(output(), ensure_ascii=False)}}
                ],
            },
        )

    monkeypatch.setattr(
        providers.httpx,
        "Client",
        lambda **kw: REAL_CLIENT(transport=httpx.MockTransport(handler), **kw),
    )
    from app.services import get_task, run_analysis

    with imported.app.state.session_factory() as db:
        id = imported.get("/api/v1/tasks").json()["items"][0]["id"]
        run_analysis(db, settings, get_task(db, id), "test-admin")
        run_analysis(db, settings, get_task(db, id), "test-admin")
    detail = imported.get(f"/api/v1/tasks/{id}").json()
    assert len(detail["analyses"]) == 2 and detail["valid_done"]
    assert detail["current_analysis"]["model_name"] == "test-provider-model"


def test_provider_errors_do_not_leak_response_body(settings, monkeypatch):
    monkeypatch.setattr(
        providers.httpx,
        "Client",
        lambda **kw: REAL_CLIENT(
            transport=httpx.MockTransport(
                lambda _: httpx.Response(401, text="private-provider-secret")
            ),
            **kw,
        ),
    )
    with pytest.raises(ProviderError) as error:
        providers.request_json(settings, "https://api.openai.com/v1/responses", {}, {})
    assert str(error.value) == "provider_credentials_rejected"


def test_retry_after_is_not_bypassed(settings, monkeypatch):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(429, headers={"Retry-After": "120"})

    monkeypatch.setattr(
        providers.httpx,
        "Client",
        lambda **kw: REAL_CLIENT(transport=httpx.MockTransport(handler), **kw),
    )
    with pytest.raises(ProviderError, match="provider_rate_limited"):
        providers.request_json(settings, "https://api.openai.com/v1/responses", {}, {})
    assert len(calls) == 1


@pytest.mark.parametrize(
    "code,payload",
    [
        (
            "chatgpt",
            {
                "id": "test-response",
                "model": "test-model",
                "output": [
                    {
                        "content": [
                            {
                                "type": "output_text",
                                "text": "测试回答",
                                "annotations": [],
                            }
                        ]
                    }
                ],
            },
        ),
        (
            "gemini",
            {
                "candidates": [{"content": {"parts": [{"text": "测试回答"}]}}],
                "modelVersion": "test-model",
            },
        ),
        (
            "perplexity",
            {
                "id": "test-response",
                "model": "test-model",
                "choices": [{"message": {"content": "测试回答"}}],
                "citations": [],
            },
        ),
    ],
)
def test_official_protocol_collectors_do_not_invent_citations(
    settings, monkeypatch, code, payload
):
    settings = replace(
        settings,
        openai_api_key="test-key",
        gemini_api_key="test-key",
        perplexity_api_key="test-key",
    )

    def handler(request):
        assert "测试问题" in request.content.decode()
        return httpx.Response(200, json=payload)

    monkeypatch.setattr(
        providers.httpx,
        "Client",
        lambda **kw: REAL_CLIENT(transport=httpx.MockTransport(handler), **kw),
    )
    task = Task()
    task.intent = Intent(question_text="测试问题", intent_type="test")
    result = get_collector(code, settings).collect(task)
    assert (
        result.raw_answer == "测试回答"
        and result.citation_urls == []
        and result.source == "official_api"
    )


def test_unknown_collector_never_falls_back(settings):
    with pytest.raises(ProviderError, match="unsupported_platform"):
        get_collector("unknown", settings)
