import json
from datetime import datetime, timezone

import httpx
import pytest
from fastapi.testclient import TestClient

from app import providers
from app.auth import PASSWORDS
from app.config import Settings
from app.database import migrate
from app.main import create_app
from app.models import User
from app.worker import run_once

REAL_CLIENT = httpx.Client


@pytest.fixture(autouse=True)
def no_external_calls(monkeypatch):
    def forbidden(request):
        raise AssertionError("Tests must not call external APIs")

    monkeypatch.setattr(
        providers.httpx,
        "Client",
        lambda **kwargs: REAL_CLIENT(
            transport=httpx.MockTransport(forbidden), **kwargs
        ),
    )
    monkeypatch.setattr(providers.time, "sleep", lambda _: None)


@pytest.fixture
def settings(tmp_path):
    return Settings(database_url=f"sqlite:///{tmp_path}/test.db")


@pytest.fixture
def client(settings):
    migrate(settings)
    app = create_app(settings)
    with TestClient(app) as client:
        with app.state.session_factory() as db:
            db.add(
                User(
                    username="test-admin",
                    password_hash=PASSWORDS.hash("test-password-only-2026"),
                    role="admin",
                )
            )
            db.commit()
        result = client.post(
            "/api/v1/auth/login",
            json={"username": "test-admin", "password": "test-password-only-2026"},
        )
        assert result.status_code == 200
        client.headers["x-csrf-token"] = result.json()["csrf_token"]
        yield client


@pytest.fixture
def business(client):
    brand = client.post("/api/v1/brands", json={"name": "测试品牌"}).json()
    asset = client.post(
        "/api/v1/assets",
        json={"name": "测试品牌", "brand_id": brand["id"], "asset_type": "brand"},
    ).json()
    intent = client.post(
        "/api/v1/intents", json={"question_text": "请比较文件协作工具"}
    ).json()
    return {
        "asset_id": asset["id"],
        "intent_id": intent["id"],
        "platform": "chatgpt",
        "business_date": "2026-12-24",
        "raw_answer": "回答仅为测试专用文本。",
        "collected_at": datetime.now(timezone.utc).isoformat(),
        "source_label": "test-only",
    }


def upload(client, rows, analyze=False):
    return client.post(
        "/api/v1/imports",
        files={
            "file": (
                "answers.json",
                json.dumps(rows, ensure_ascii=False).encode(),
                "application/json",
            )
        },
        data={"confirm": "true", "analyze": str(analyze).lower()},
    )


def drain(client):
    for _ in range(20):
        if not run_once(
            client.app.state.engine, client.app.state.settings, scheduling=False
        ):
            break


@pytest.fixture
def imported(client, business):
    result = upload(client, [business])
    assert result.status_code == 202, result.text
    drain(client)
    assert (
        client.get(f"/api/v1/jobs/{result.json()['id']}").json()["status"]
        == "succeeded"
    )
    return client
