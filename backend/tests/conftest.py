import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


@pytest.fixture()
def client(tmp_path):
    settings = Settings(database_url=f"sqlite:///{tmp_path}/test.db", jobs_sync=True)
    with TestClient(create_app(settings)) as c:
        yield c


@pytest.fixture()
def imported(client):
    resp = client.post("/api/v1/imports/seed", json={})
    assert resp.status_code == 202, resp.text
    job = client.get(f"/api/v1/jobs/{resp.json()['job_id']}").json()
    assert job["status"] == "succeeded", job
    return client


def find_task(client, health_flag):
    items = client.get("/api/v1/tasks",
                       params={"health_flag": health_flag, "page_size": 50}).json()["items"]
    assert items, f"no task with flag {health_flag}"
    return items[0]
