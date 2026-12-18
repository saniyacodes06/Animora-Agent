import time

import pytest
from fastapi.testclient import TestClient

from jee_explainer.api import create_app


@pytest.fixture
def client(project):
    return TestClient(create_app(project.root, project.data_dir))


def _wait(client, qid, run_id, timeout=10.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        run = next(r for r in client.get("/api/runs").json() if r["run_id"] == run_id)
        if run["status"] != "running":
            return client.get(f"/api/runs/{qid}/{run_id}").json()
        time.sleep(0.05)
    raise AssertionError("run did not finish")


def test_health(client):
    assert client.get("/api/health").json() == {"status": "ok"}


def test_list_and_get_questions(client):
    qs = client.get("/api/questions").json()
    assert {q["id"]: q["config"] for q in qs} == {"test_phy_1": "A", "test_mat_1": "A", "test_chem_1": "B"}
    assert client.get("/api/questions/test_phy_1").json()["answer"]["label"] == "B"


def test_unknown_question_404(client):
    assert client.get("/api/questions/nope").status_code == 404
    r = client.post("/api/runs", json={"question_id": "nope", "fake": True})
    assert r.status_code == 404 and "nope" in r.json()["detail"]


def test_start_run_and_poll(client):
    r = client.post("/api/runs", json={"question_id": "test_phy_1", "fake": True})
    assert r.status_code == 200 and r.json()["status"] == "running"
    detail = _wait(client, "test_phy_1", r.json()["run_id"])
    assert detail["summary"]["status"] == "ok"
    assert detail["script"]["final_answer"]["label"] == "B"
    assert detail["gates"]["G1"]["before"] == []
    assert client.get("/api/questions").json()[0]["last_run_status"] in ("ok", None)


def test_duplicate_start_409(client, monkeypatch):
    import threading

    gate = threading.Event()
    import jee_explainer.api as api

    real = api.execute_run

    def slow(*a, **k):
        gate.wait(5)
        return real(*a, **k)

    monkeypatch.setattr(api, "execute_run", slow)
    first = client.post("/api/runs", json={"question_id": "test_phy_1", "fake": True})
    assert first.status_code == 200
    second = client.post("/api/runs", json={"question_id": "test_phy_1", "fake": True})
    assert second.status_code == 409
    gate.set()
    _wait(client, "test_phy_1", first.json()["run_id"])


def test_real_run_without_key_400(client, project):
    from conftest import unlock
    unlock(project)
    r = client.post("/api/runs", json={"question_id": "test_phy_1", "fake": False})
    assert r.status_code == 400 and "OPENROUTER_API_KEY" in r.json()["detail"]


def test_unknown_run_404(client):
    assert client.get("/api/runs/test_phy_1/nope").status_code == 404
    assert client.get("/api/runs/..%2F..%2Fetc/x").status_code == 404
