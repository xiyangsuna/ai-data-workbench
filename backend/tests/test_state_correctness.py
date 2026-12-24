"""重点一：状态正确——口径、状态机非法迁移、幂等不污染计数。"""
from tests.conftest import find_task


def test_health_and_seed_import_counts(client):
    assert client.get("/api/v1/health").json()["status"] == "ok"
    resp = client.post("/api/v1/imports/seed", json={})
    assert resp.status_code == 202
    job = client.get(f"/api/v1/jobs/{resp.json()['job_id']}").json()
    assert job["status"] == "succeeded"
    result = job["result"]
    assert (result["brands"], result["products"], result["assets"],
            result["intents"], result["platforms"], result["tasks"]) == (3, 9, 12, 12, 3, 144)


def test_overview_metric_denominators(imported):
    ov = imported.get("/api/v1/overview").json()
    assert ov["expected"] == 144
    # 133 有效完成：144 - missing2 - collect_failed2 - stuck2 - 无分析2 - 证据无效2 - 分析失败1
    assert ov["valid_done"] == 133
    assert ov["abnormal"] == 13  # 含 duplicate 2（有效完成但带健康标记）
    assert ov["completion_rate"] == round(133 / 144, 4)
    # 提及率分母 = 有效完成，不是应有任务
    assert ov["mention_rate"] == round(ov["mentioned_count"] / 133, 4)
    assert ov["mention_rate"] != round(ov["mentioned_count"] / 144, 4)
    assert {p["platform"] for p in ov["by_platform"]} == {"chatgpt", "gemini", "perplexity"}
    assert sum(p["expected"] for p in ov["by_platform"]) == 144


def test_overview_filters_and_null_mention_rate(imported):
    ov = imported.get("/api/v1/overview", params={"platform": "gemini"}).json()
    assert ov["expected"] == 48
    ov = imported.get("/api/v1/overview", params={"brand_id": 1}).json()
    assert ov["expected"] == 48  # 3 产品资产 + 1 品牌资产 × 3 平台 × 4 日期
    ov = imported.get("/api/v1/overview",
                      params={"date_from": "2026-12-18", "date_to": "2026-12-18"}).json()
    assert ov["expected"] == 36
    empty = imported.get("/api/v1/overview", params={"brand_id": 999}).json()
    assert empty["expected"] == 0 and empty["mention_rate"] is None


def test_import_idempotent_no_double_count(imported):
    again = imported.post("/api/v1/imports/seed", json={})
    assert again.json()["idempotent_replay"] is True
    ov = imported.get("/api/v1/overview").json()
    assert ov["expected"] == 144 and ov["valid_done"] == 133
    total_attempts = sum(
        t["attempt_count"] for t in
        imported.get("/api/v1/tasks", params={"page_size": 200}).json()["items"])
    assert total_attempts == 144


def test_illegal_transition_retry_collected_409(imported):
    valid = next(t for t in imported.get(
        "/api/v1/tasks", params={"page_size": 200}).json()["items"] if t["valid_done"])
    resp = imported.post(f"/api/v1/tasks/{valid['id']}/retry", json={})
    assert resp.status_code == 409
    assert resp.json()["code"] == "already_collected"


def test_illegal_transition_reanalyze_without_answer_409(imported):
    missing = find_task(imported, "missing")
    resp = imported.post(f"/api/v1/tasks/{missing['id']}/reanalyze", json={"mode": "mock"})
    assert resp.status_code == 409
    assert resp.json()["code"] == "no_raw_answer"


def test_retry_idempotency_key_single_attempt(imported):
    failed = find_task(imported, "collect_failed")
    headers = {"Idempotency-Key": "retry-test-1"}
    first = imported.post(f"/api/v1/tasks/{failed['id']}/retry", json={}, headers=headers)
    second = imported.post(f"/api/v1/tasks/{failed['id']}/retry", json={}, headers=headers)
    assert first.json()["job_id"] == second.json()["job_id"]
    assert second.json()["idempotent_replay"] is True
    detail = imported.get(f"/api/v1/tasks/{failed['id']}").json()
    assert detail["attempt_count"] == 2  # 原失败 attempt + 1 次补采，历史保留
    assert detail["attempts"][0]["status"] == "failed"
    assert detail["valid_done"] is True
    assert imported.get("/api/v1/overview").json()["valid_done"] == 134


def test_task_list_pagination_and_detail(imported):
    page = imported.get("/api/v1/tasks", params={"page": 2, "page_size": 10}).json()
    assert page["total"] == 144 and len(page["items"]) == 10
    detail = imported.get(f"/api/v1/tasks/{page['items'][0]['id']}").json()
    for key in ("task_key", "question_text", "raw_answer", "current_analysis",
                "attempts", "incidents", "health_flags"):
        assert key in detail
    assert imported.get("/api/v1/tasks/99999").status_code == 404
