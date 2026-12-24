from sqlalchemy import select

from app.models import AnalysisResult, Attempt, Task
from tests.conftest import drain, upload


def test_empty_database_is_not_seeded(client):
    overview = client.get("/api/v1/overview").json()
    assert overview["expected"] == 0 and overview["mention_rate"] is None
    assert client.post("/api/v1/imports/seed", json={}).status_code == 404
    assert client.get("/api/v1/settings").json()["analysis"]["configured"] is False


def test_real_import_is_async_and_preserves_source(imported):
    tasks = imported.get("/api/v1/tasks").json()
    assert tasks["total"] == 1
    detail = imported.get(f"/api/v1/tasks/{tasks['items'][0]['id']}").json()
    assert detail["data_origin"] == "imported"
    assert detail["raw_answer"] == "回答仅为测试专用文本。"
    assert detail["current_analysis"] is None and not detail["valid_done"]
    assert detail["attempts"][0]["source_label"] == "test-only"


def test_duplicate_import_does_not_double_count(imported, business):
    assert upload(imported, [business]).status_code == 202
    drain(imported)
    assert imported.get("/api/v1/tasks").json()["total"] == 1


def test_metric_only_uses_current_attempt_and_latest_analysis(imported):
    factory = imported.app.state.session_factory
    with factory() as db:
        task = db.scalar(select(Task))
        db.add(
            AnalysisResult(
                task_id=task.id,
                attempt_id=task.current_attempt_id,
                mode="live",
                validation_status="passed",
                brand_mentioned=True,
                recommended=False,
            )
        )
        task.analysis_status = "analyzed"
        db.commit()
    result = imported.get("/api/v1/overview").json()
    assert result["valid_done"] == 1 and result["mention_rate"] == 1
    with factory() as db:
        task = db.scalar(select(Task))
        new = Attempt(task_id=task.id, attempt_no=2, status="failed")
        db.add(new)
        db.flush()
        task.current_attempt_id = new.id
        db.commit()
    result = imported.get("/api/v1/overview").json()
    assert result["valid_done"] == 0 and result["mention_rate"] is None


def test_legacy_and_invalid_data_are_excluded(imported):
    with imported.app.state.session_factory() as db:
        task = db.scalar(select(Task))
        task.data_origin = "legacy"
        db.commit()
    assert imported.get("/api/v1/overview").json()["expected"] == 0
    assert imported.get("/api/v1/tasks").json()["total"] == 0


def test_filter_validation_and_pagination(imported):
    assert (
        imported.get("/api/v1/tasks", params={"execution_status": "bogus"}).status_code
        == 422
    )
    assert (
        imported.get(
            "/api/v1/overview",
            params={"date_from": "2026-12-24", "date_to": "2026-01-01"},
        ).status_code
        == 422
    )
    page = imported.get("/api/v1/tasks", params={"page": 2, "page_size": 1}).json()
    assert page["total"] == 1 and page["items"] == []
    assert (
        imported.get("/api/v1/overview", params={"platform": "gemini"}).json()[
            "expected"
        ]
        == 0
    )


def test_no_mock_mode_or_collecting_imported_data(imported):
    id = imported.get("/api/v1/tasks").json()["items"][0]["id"]
    assert (
        imported.post(
            f"/api/v1/tasks/{id}/reanalyze", json={"mode": "mock"}
        ).status_code
        == 422
    )
    assert (
        imported.post(f"/api/v1/tasks/{id}/retry", json={"confirm": True}).status_code
        == 409
    )
    assert (
        imported.post(f"/api/v1/tasks/{id}/reanalyze", json={"confirm": True}).json()[
            "code"
        ]
        == "analysis_not_configured"
    )


def test_export_csv_formula_safety(imported):
    with imported.app.state.session_factory() as db:
        task = db.scalar(select(Task))
        task.asset.name = "=1+1"
        db.commit()
    response = imported.get("/api/v1/exports/tasks.csv")
    assert response.status_code == 200 and "'=1+1" in response.text
    assert (
        imported.get("/api/v1/audit-logs").json()["items"][0]["action"]
        == "export_tasks"
    )
