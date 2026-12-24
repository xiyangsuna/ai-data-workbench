import json
from dataclasses import replace

import httpx
from fastapi.testclient import TestClient

from app import providers
from app.main import create_app
from tests.conftest import REAL_CLIENT, drain


def configured(client):
    settings = replace(
        client.app.state.settings,
        openai_api_key="test-only-key",
        llm_api_key="test-only-key",
    )
    app = create_app(settings)
    context = TestClient(app)
    context.__enter__()
    result = context.post(
        "/api/v1/auth/login",
        json={"username": "test-admin", "password": "test-password-only-2026"},
    )
    context.headers["x-csrf-token"] = result.json()["csrf_token"]
    assert (
        context.put("/api/v1/connectors/chatgpt", json={"enabled": True}).status_code
        == 200
    )
    return context


def create_plan(client, business):
    body = {
        "name": "test-plan",
        "asset_ids": [business["asset_id"]],
        "intent_ids": [business["intent_id"]],
        "platform_codes": ["chatgpt"],
        "schedule_time": "09:00",
        "enabled": False,
    }
    result = client.post("/api/v1/plans", json=body)
    assert result.status_code == 201, result.text
    return result.json()["id"], body


def test_plan_execution_deduplicates_business_keys(client, business):
    c = configured(client)
    try:
        id, body = create_plan(c, business)
        first = c.post(f"/api/v1/plans/{id}/execute", json={"confirm": True})
        second = c.post(f"/api/v1/plans/{id}/execute", json={"confirm": True})
        assert first.json()["created"] == 1 and second.json()["created"] == 0
        assert c.get("/api/v1/tasks").json()["total"] == 1
        assert c.get("/api/v1/jobs").json()["total"] == 1
        assert c.post(f"/api/v1/plans/{id}/execute", json={}).status_code == 422
    finally:
        c.__exit__(None, None, None)


def test_worker_collects_then_analyzes_actual_protocol(client, business, monkeypatch):
    c = configured(client)
    try:

        def handler(request):
            if request.url.path.endswith("/responses"):
                return httpx.Response(
                    200,
                    json={
                        "id": "test-response",
                        "model": "test-collection-model",
                        "output": [
                            {
                                "content": [
                                    {
                                        "type": "output_text",
                                        "text": "测试品牌提供文件协作功能。",
                                        "annotations": [],
                                    }
                                ]
                            }
                        ],
                    },
                )
            return httpx.Response(
                200,
                json={
                    "model": "test-analysis-model",
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    {
                                        "summary": "测试结论",
                                        "brand_mentioned": True,
                                        "recommended": False,
                                        "evidence_text": "测试品牌提供文件协作功能。",
                                        "citation_urls": [],
                                        "risk_flags": [],
                                    },
                                    ensure_ascii=False,
                                )
                            }
                        }
                    ],
                },
            )

        monkeypatch.setattr(
            providers.httpx,
            "Client",
            lambda **kw: REAL_CLIENT(transport=httpx.MockTransport(handler), **kw),
        )
        id, _ = create_plan(c, business)
        assert (
            c.post(f"/api/v1/plans/{id}/execute", json={"confirm": True}).status_code
            == 200
        )
        drain(c)
        task = c.get("/api/v1/tasks").json()["items"][0]
        detail = c.get(f"/api/v1/tasks/{task['id']}").json()
        assert (
            detail["valid_done"]
            and detail["attempts"][0]["provider_response_id"] == "test-response"
        )
        assert detail["current_analysis"]["model_name"] == "test-analysis-model"
        assert c.get("/api/v1/overview").json()["mention_rate"] == 1
    finally:
        c.__exit__(None, None, None)


def test_worker_failure_preserves_attempt_and_failed_job(client, business, monkeypatch):
    c = configured(client)
    try:
        monkeypatch.setattr(
            providers.httpx,
            "Client",
            lambda **kw: REAL_CLIENT(
                transport=httpx.MockTransport(
                    lambda _: httpx.Response(401, text="must-not-leak")
                ),
                **kw,
            ),
        )
        id, _ = create_plan(c, business)
        c.post(f"/api/v1/plans/{id}/execute", json={"confirm": True})
        drain(c)
        task = c.get("/api/v1/tasks").json()["items"][0]
        assert (
            task["execution_status"] == "collect_failed" and task["attempt_count"] == 1
        )
        job = c.get("/api/v1/jobs").json()["items"][0]
        assert (
            job["status"] == "failed"
            and job["error"] == "provider_credentials_rejected"
        )
        assert "must-not-leak" not in str(job)
    finally:
        c.__exit__(None, None, None)


def test_disabled_platform_and_batch_limit_reject_plan(client, business):
    body = {
        "name": "test",
        "asset_ids": [business["asset_id"]],
        "intent_ids": [business["intent_id"]],
        "platform_codes": ["chatgpt"],
    }
    assert client.post("/api/v1/plans", json=body).status_code == 409


def test_mutating_historical_asset_is_rejected(imported):
    meta = imported.get("/api/v1/meta").json()
    asset = meta["assets"][0]
    assert (
        imported.put(
            f"/api/v1/assets/{asset['id']}",
            json={
                "name": "changed",
                "brand_id": asset["brand_id"],
                "asset_type": "brand",
            },
        ).status_code
        == 409
    )
    assert (
        imported.put(
            f"/api/v1/assets/{asset['id']}",
            json={
                "name": asset["name"],
                "brand_id": asset["brand_id"],
                "asset_type": "brand",
                "enabled": False,
            },
        ).status_code
        == 200
    )
