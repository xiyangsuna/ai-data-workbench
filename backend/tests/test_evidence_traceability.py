"""重点二：证据追溯——子串校验、引用子集、重解析留痕、Mock/Live 标识。"""
from app.analyzer import mock_analyze, validate_output
from tests.conftest import find_task

RAW = "综合来看，星澜云盘（星澜科技）表现突出，值得推荐。售后也不错。"
SOURCES = ["https://example.com/a"]


def _out(**kw):
    base = {"summary": "s", "brand_mentioned": True, "recommended": True,
            "evidence_text": "星澜云盘（星澜科技）表现突出，值得推荐。",
            "citation_urls": SOURCES, "risk_flags": []}
    return {**base, **kw}


def test_evidence_substring_validation():
    assert validate_output(_out(), RAW, SOURCES) == []
    errors = validate_output(_out(evidence_text="原文里没有这句话。"), RAW, SOURCES)
    assert "evidence_not_substring" in errors
    # 空白差异归一化后仍算子串
    assert validate_output(_out(evidence_text="星澜云盘（星澜科技） 表现突出，值得推荐。"),
                           RAW, SOURCES) == []


def test_citation_must_be_subset_of_source():
    errors = validate_output(_out(citation_urls=["https://evil.example.com/x"]), RAW, SOURCES)
    assert "citation_not_in_source" in errors


def test_mock_analyzer_deterministic_and_traceable():
    a = mock_analyze(RAW, "星澜云盘", "星澜科技", "哪款云存储好？", SOURCES)
    b = mock_analyze(RAW, "星澜云盘", "星澜科技", "哪款云存储好？", SOURCES)
    assert a == b and a.mode == "mock" and a.brand_mentioned and a.recommended
    assert a.evidence_text in RAW


def test_reanalyze_mock_appends_analysis_with_evidence(imported):
    task = find_task(imported, "evidence_mismatch")
    before = imported.get(f"/api/v1/tasks/{task['id']}").json()
    assert before["analysis_status"] == "evidence_invalid"
    assert before["current_analysis"]["validation_status"] == "failed"

    resp = imported.post(f"/api/v1/tasks/{task['id']}/reanalyze", json={"mode": "mock"},
                         headers={"Idempotency-Key": "reanalyze-1"})
    assert resp.status_code == 202
    job = imported.get(f"/api/v1/jobs/{resp.json()['job_id']}").json()
    assert job["status"] == "succeeded"
    assert job["result"]["validation_status"] == "passed"
    assert job["result"]["mode"] == "mock"

    after = imported.get(f"/api/v1/tasks/{task['id']}").json()
    assert after["analysis_status"] == "analyzed" and after["valid_done"] is True
    assert len(after["analyses"]) == len(before["analyses"]) + 1  # 新增一行，不覆盖旧结果
    current = after["current_analysis"]
    assert current["evidence_text"] in after["raw_answer"]
    assert set(current["citation_urls"]).issubset(set(after["citation_urls"]))
    assert current["input_hash"] and current["model_name"] == "mock-rules-v1"


def test_reanalyze_idempotency_key_reuses_job(imported):
    task = find_task(imported, "analysis_missing")
    headers = {"Idempotency-Key": "reanalyze-dup"}
    first = imported.post(f"/api/v1/tasks/{task['id']}/reanalyze",
                          json={"mode": "mock"}, headers=headers)
    second = imported.post(f"/api/v1/tasks/{task['id']}/reanalyze",
                           json={"mode": "mock"}, headers=headers)
    assert first.json()["job_id"] == second.json()["job_id"]
    detail = imported.get(f"/api/v1/tasks/{task['id']}").json()
    assert len(detail["analyses"]) == 1  # 只解析一次


def test_live_without_key_is_honest_503(imported):
    task = find_task(imported, "analysis_missing")
    resp = imported.post(f"/api/v1/tasks/{task['id']}/reanalyze", json={"mode": "live"})
    assert resp.status_code == 503
    assert resp.json()["code"] == "live_not_configured"
    health = imported.get("/api/v1/health").json()
    assert health["live_configured"] is False and health["analyzer_mode"] == "mock"
