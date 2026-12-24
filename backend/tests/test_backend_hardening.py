import json

import pytest

from app.auth import PASSWORDS
from app.config import Settings
from app.models import User
from tests.conftest import upload


def test_production_configuration_fails_closed():
    with pytest.raises(ValueError):
        Settings(environment="production")
    with pytest.raises(ValueError):
        Settings(llm_base_url="http://127.0.0.1:8000")
    assert Settings(
        database_url="postgres://user:password@db/workbench"
    ).database_url.startswith("postgresql+psycopg://")


def test_unauthenticated_and_csrf_are_rejected(client):
    client.cookies.clear()
    assert client.get("/api/v1/meta").status_code == 401
    result = client.post(
        "/api/v1/auth/login",
        json={"username": "test-admin", "password": "test-password-only-2026"},
    )
    assert result.status_code == 200
    client.headers.pop("x-csrf-token")
    assert (
        client.post("/api/v1/brands", json={"name": "not-created"}).status_code == 403
    )
    assert client.get("/api/v1/meta").json()["brands"] == []


def test_origin_rejected_and_password_not_in_errors(client):
    response = client.post(
        "/api/v1/auth/login",
        json={"username": "test-admin", "password": "secret"},
        headers={"origin": "https://untrusted.invalid"},
    )
    assert response.status_code == 403 and "secret" not in response.text
    response = client.post(
        "/api/v1/auth/login", json={"username": "x", "password": "do-not-leak"}
    )
    assert response.status_code == 422 and "do-not-leak" not in response.text


def test_viewer_cannot_mutate(client):
    with client.app.state.session_factory() as db:
        db.add(
            User(
                username="test-viewer",
                password_hash=PASSWORDS.hash("test-viewer-password"),
                role="viewer",
            )
        )
        db.commit()
    response = client.post(
        "/api/v1/auth/login",
        json={"username": "test-viewer", "password": "test-viewer-password"},
    )
    client.headers["x-csrf-token"] = response.json()["csrf_token"]
    assert client.get("/api/v1/meta").status_code == 200
    assert client.post("/api/v1/brands", json={"name": "forbidden"}).status_code == 403
    assert client.get("/api/v1/users").status_code == 403
    assert (
        client.put("/api/v1/connectors/chatgpt", json={"enabled": True}).status_code
        == 403
    )


def test_last_administrator_cannot_be_removed(client):
    id = client.get("/api/v1/auth/me").json()["user"]["id"]
    assert (
        client.put(
            f"/api/v1/users/{id}", json={"enabled": False, "role": "viewer"}
        ).status_code
        == 409
    )


def test_session_is_revoked_on_account_changes(client):
    id = client.get("/api/v1/auth/me").json()["user"]["id"]
    assert (
        client.put(
            f"/api/v1/users/{id}", json={"enabled": True, "role": "admin"}
        ).status_code
        == 200
    )
    assert client.get("/api/v1/auth/me").status_code == 401


def test_login_rate_limit(client):
    for _ in range(5):
        assert (
            client.post(
                "/api/v1/auth/login",
                json={"username": "unknown-user", "password": "wrong"},
            ).status_code
            == 401
        )
    assert (
        client.post(
            "/api/v1/auth/login", json={"username": "unknown-user", "password": "wrong"}
        ).status_code
        == 429
    )


def test_import_preflight_is_readonly_and_errors_are_atomic(client, business):
    bad = {**business, "asset_id": 9999}
    response = client.post(
        "/api/v1/imports/preview",
        files={
            "file": ("answers.json", json.dumps([business, bad]), "application/json")
        },
    )
    assert response.json()["errors"][0]["row"] == 2
    response = upload(client, [business, bad])
    assert response.status_code == 422
    assert client.get("/api/v1/tasks").json()["total"] == 0


def test_import_does_not_accept_precomputed_analysis(client, business):
    result = upload(
        client, [{**business, "valid_done": True, "analysis": {"recommended": True}}]
    )
    assert result.status_code == 422
    assert client.get("/api/v1/overview").json()["expected"] == 0


def test_missing_secret_cannot_enable_connector(client):
    assert (
        client.put("/api/v1/connectors/chatgpt", json={"enabled": True}).status_code
        == 409
    )
    configuration = client.get("/api/v1/settings").json()
    assert not any(p["configured"] for p in configuration["platforms"])
    assert "api_key" not in str(configuration)


def test_idempotency_replays_same_inspection(client):
    headers = {"Idempotency-Key": "inspection-key"}
    first = client.post("/api/v1/inspections/run", headers=headers)
    second = client.post("/api/v1/inspections/run", headers=headers)
    assert first.json()["id"] == second.json()["id"]


def test_data_relation_validation(client):
    assert (
        client.post(
            "/api/v1/products", json={"name": "product", "brand_id": 999}
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/v1/assets",
            json={"name": "asset", "brand_id": 999, "asset_type": "product"},
        ).status_code
        == 422
    )
