"""后端补强：错误同形/幂等冲突/导入校验/PG URL/Live 重试/job 恢复/审计。"""
import httpx
import pytest
from fastapi.testclient import TestClient

from app import analyzer
from app.config import Settings
from app.main import create_app
from app.services import ApiError, validate_seed


def test_pg_url_normalized():
    s = Settings(database_url="postgres://u:p@host:5432/db")
    assert s.database_url == "postgresql+psycopg://u:p@host:5432/db"
    s2 = Settings(database_url="postgresql://u:p@host/db")
    assert s2.database_url.startswith("postgresql+psycopg://")
    assert Settings().database_url.startswith("sqlite")


def test_validate_seed_rejects_bad_structure():
    with pytest.raises(ApiError) as e:
        validate_seed({"brands": []})
    assert e.value.status == 422 and e.value.detail["problems"]
    with pytest.raises(ApiError):
        validate_seed("not-a-dict")


def test_import_bad_seed_job_fails_not_500(client):
    r = client.post("/api/v1/imports/seed", json={"seed": {"brands": []}},
                    headers={"Idempotency-Key": "bad-seed-1"})
    assert r.status_code == 202
    job = client.get(f"/api/v1/jobs/{r.json()['job_id']}").json()
    assert job["status"] == "failed" and "校验" in job["error"]


def test_validation_error_same_shape(client):
    r = client.get("/api/v1/tasks", params={"page": 0})
    assert r.status_code == 422
    body = r.json()
    assert body["code"] == "validation_error" and body["detail"]
    assert r.headers.get("x-request-id")


def test_filter_validation(imported):
    assert imported.get("/api/v1/tasks",
                        params={"execution_status": "bogus"}).status_code == 422
    assert imported.get("/api/v1/overview", params={
        "date_from": "2026-01-10", "date_to": "2026-01-01"}).status_code == 422


def test_idempotency_key_payload_conflict(imported):
    h = {"Idempotency-Key": "inspect-conflict"}
    assert imported.post("/api/v1/inspections/run", json={}, headers=h).status_code == 202
    r = imported.post("/api/v1/inspections/run",
                      json={"as_of": "2027-01-01T00:00:00"}, headers=h)
    assert r.status_code == 409
    assert r.json()["code"] == "idempotency_key_conflict"
    # 同 key 同参数正常重放
    assert imported.post("/api/v1/inspections/run", json={}, headers=h).status_code == 202


def test_meta_jobs_audit_endpoints(imported):
    meta = imported.get("/api/v1/meta").json()
    assert len(meta["brands"]) == 3 and len(meta["platforms"]) == 3
    jobs = imported.get("/api/v1/jobs").json()
    assert jobs["total"] >= 1 and jobs["items"][0]["job_type"] == "import"
    audit = imported.get("/api/v1/audit-logs",
                         params={"action": "import_seed"}).json()
    assert audit["total"] == 1 and audit["items"][0]["after"]["tasks"] == 144


def test_stale_job_recovered_on_restart(tmp_path):
    url = f"sqlite:///{tmp_path}/wb.db"
    settings = Settings(database_url=url, jobs_sync=True)
    app = create_app(settings)
    factory = app.state.session_factory
    from app.models import Job
    with factory() as db:
        db.add(Job(id="job_stale", job_type="inspect", payload_json={},
                   status="running", progress=10))
        db.commit()
    create_app(settings)  # 模拟重启
    with factory() as db:
        job = db.get(Job, "job_stale")
        assert job.status == "failed" and job.error == "interrupted_by_restart"


def test_evidence_logic_consistency():
    errors = analyzer.validate_output(
        {"summary": "s", "brand_mentioned": False, "recommended": True,
         "evidence_text": "原文", "citation_urls": [], "risk_flags": []},
        "这是原文内容", [])
    assert "recommended_without_mention" in errors


def test_live_retry_on_500_then_fenced_json(monkeypatch):
    calls = {"n": 0}
    good = {"choices": [{"message": {"content":
            '```json\n{"summary":"s","brand_mentioned":true,"recommended":false,'
            '"evidence_text":"原文","citation_urls":[],"risk_flags":[]}\n```'}}]}

    class FakeClient:
        def __init__(self, **kw):
            assert kw.get("trust_env") is False

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def post(self, url, headers=None, json=None):
            calls["n"] += 1
            if calls["n"] == 1:
                return httpx.Response(500, request=httpx.Request("POST", url))
            return httpx.Response(200, json=good,
                                  request=httpx.Request("POST", url))

    monkeypatch.setattr(analyzer.httpx, "Client", FakeClient)
    monkeypatch.setattr(analyzer.time, "sleep", lambda s: None)
    settings = Settings(llm_api_key="test-key", llm_max_retries=2)
    out = analyzer.live_analyze(settings, "原文内容", "资产", "品牌", "问题", [])
    assert calls["n"] == 2 and out.brand_mentioned is True


def test_resolve_and_retry_invalid_mode_422(imported):
    task = imported.get("/api/v1/tasks", params={"page_size": 1}).json()["items"][0]
    r = imported.post(f"/api/v1/tasks/{task['id']}/retry",
                      json={"analyze_mode": "bogus"})
    assert r.status_code == 422
    r = imported.post("/api/v1/incidents/1/resolve",
                      json={"action": "reparse", "mode": "live"})
    assert r.status_code == 503  # 无密钥诚实标识，不冒充
