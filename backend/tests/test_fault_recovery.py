"""重点三：故障恢复——巡检 9 规则识别、修复闭环、巡检幂等、持久化。"""
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


def run_inspection(client, as_of=None):
    resp = client.post("/api/v1/inspections/run", json={"as_of": as_of} if as_of else {})
    assert resp.status_code == 202, resp.text
    job = client.get(f"/api/v1/jobs/{resp.json()['job_id']}").json()
    assert job["status"] == "succeeded", job
    return job["result"]


def open_incidents(client, incident_type=None):
    params = {"status": "open", "page_size": 200}
    if incident_type:
        params["type"] = incident_type
    return client.get("/api/v1/incidents", params=params).json()["items"]


def test_inspection_detects_all_nine_rules(imported):
    result = run_inspection(imported)  # 默认 as_of = 最大业务日+2
    by_type = result["by_type"]
    assert by_type["missing"] == 2
    assert by_type["collect_failed"] == 2
    assert by_type["stuck"] == 2
    assert by_type["duplicate_attempt"] == 2
    assert by_type["analysis_missing"] == 2
    assert by_type["analysis_failed"] == 1
    assert by_type["evidence_mismatch"] == 2
    assert by_type["snapshot_mismatch"] == 2  # valid_done + mention_rate
    assert by_type["overdue"] == 11  # 非有效完成且已到 T+2
    snap = open_incidents(imported, "snapshot_mismatch")
    assert all(i["task_id"] is None for i in snap)
    detail = {i["detail"]["metric_name"]: i["detail"] for i in snap}
    assert detail["valid_done"]["snapshot_value"] == detail["valid_done"]["computed_value"] + 5


def test_inspection_idempotent_no_duplicate_incidents(imported):
    first = run_inspection(imported)
    second = run_inspection(imported)
    assert second["created"] == 0
    assert second["open_incidents"] == first["open_incidents"]


def test_resolve_retry_collect_closes_loop(imported):
    run_inspection(imported)
    incident = open_incidents(imported, "missing")[0]
    valid_before = imported.get("/api/v1/overview").json()["valid_done"]
    resp = imported.post(f"/api/v1/incidents/{incident['id']}/resolve",
                         json={"action": "retry_collect"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "resolved" and body["resolution_action"] == "retry_collect"
    assert body["before"]["execution_status"] == "pending"
    assert body["after"]["execution_status"] == "collected"
    assert body["task"]["valid_done"] is True
    assert imported.get("/api/v1/overview").json()["valid_done"] == valid_before + 1
    # 重复修复已关闭异常 → 409
    again = imported.post(f"/api/v1/incidents/{incident['id']}/resolve",
                          json={"action": "retry_collect"})
    assert again.status_code == 409


def test_resolve_reparse_fixes_evidence_mismatch(imported):
    run_inspection(imported)
    incident = open_incidents(imported, "evidence_mismatch")[0]
    resp = imported.post(f"/api/v1/incidents/{incident['id']}/resolve",
                         json={"action": "reparse", "mode": "mock"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["task"]["valid_done"] is True
    assert resp.json()["task"]["current_analysis"]["validation_status"] == "passed"


def test_resolve_resync_snapshot_and_mark_invalid_duplicate(imported):
    run_inspection(imported)
    snap = open_incidents(imported, "snapshot_mismatch")[0]
    resp = imported.post(f"/api/v1/incidents/{snap['id']}/resolve",
                         json={"action": "resync_snapshot"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["result"]["snapshot_after"] == snap["detail"]["computed_value"]
    # 不适用动作 → 409
    snap2 = open_incidents(imported, "snapshot_mismatch")[0]
    bad = imported.post(f"/api/v1/incidents/{snap2['id']}/resolve",
                        json={"action": "retry_collect"})
    assert bad.status_code == 409

    dup = open_incidents(imported, "duplicate_attempt")[0]
    resp = imported.post(f"/api/v1/incidents/{dup['id']}/resolve",
                         json={"action": "mark_invalid"})
    assert resp.status_code == 200, resp.text
    task = resp.json()["task"]
    assert task["valid_done"] is True  # 标记重复记录无效，任务仍有效
    assert "duplicate_attempt" not in task["health_flags"]
    assert any(a["ignored"] for a in task["attempts"])


def test_resolve_mark_invalid_excludes_from_abnormal(imported):
    run_inspection(imported)
    incident = open_incidents(imported, "stuck")[0]
    abnormal_before = imported.get("/api/v1/overview").json()["abnormal"]
    resp = imported.post(f"/api/v1/incidents/{incident['id']}/resolve",
                         json={"action": "mark_invalid"})
    assert resp.status_code == 200, resp.text
    ov = imported.get("/api/v1/overview").json()
    assert ov["abnormal"] == abnormal_before - 1
    assert ov["expected"] == 144  # 完成率分母不变


def test_persistence_across_restart(tmp_path):
    url = f"sqlite:///{tmp_path}/persist.db"
    with TestClient(create_app(Settings(database_url=url, jobs_sync=True))) as c:
        c.post("/api/v1/imports/seed", json={})
        before = c.get("/api/v1/overview").json()
    with TestClient(create_app(Settings(database_url=url, jobs_sync=True))) as c:
        after = c.get("/api/v1/overview").json()
    assert before["valid_done"] == after["valid_done"] == 133
    assert after["expected"] == 144
