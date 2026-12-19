"""Generate video button: the API job end to end with the demo client; rendering is stubbed, nothing is sent."""

import json
import time

import pytest
from conftest import GOOD, load, unlock
from fastapi.testclient import TestClient

import jee_explainer.webjobs as webjobs
from jee_explainer.api import create_app
from jee_explainer.llm.base import LLMError
from jee_explainer.runs import Project

PRESS = {"X-Requested-With": "jee-paper"}


@pytest.fixture
def site(project, monkeypatch):
    """A repo with one bare question in the inbox, and a render stub that writes a video file."""
    raw = {k: v for k, v in load(GOOD / "test_phy_1.json").items() if k not in ("steps", "formulas")}
    raw |= {"id": "new_phy", "topics": ["Laws of Motion", "Friction"], "difficulty": "easy"}
    inbox = project.root / "data" / "inbox"
    inbox.mkdir(parents=True)
    (inbox / "new_phy.json").write_text(json.dumps(raw), encoding="utf-8")
    rendered = []

    def render(proj, question, run_id, fake=False):
        rendered.append((question, run_id, proj))
        out = proj.root / "outputs" / question["id"] / run_id
        out.mkdir(parents=True)
        (out / "video.mp4").write_bytes(b"video")
        (out / "video.srt").write_text("1\n00:00:00,000 --> 00:00:01,500\nHi\n", encoding="utf-8")
        return out, {"status": "ok", "issues": []}

    monkeypatch.setattr(webjobs, "render_and_archive", render)
    monkeypatch.setattr(webjobs.DemoClient.__init__, "__defaults__", (0,))
    return Project.at(project.root), rendered


def _wait(client, qid="new_phy"):
    for _ in range(400):
        s = client.get(f"/api/videos/{qid}").json()
        if s["status"] not in ("queued", "running"):
            return s
        time.sleep(0.05)
    raise AssertionError("job did not finish")


def test_demo_button_makes_a_video_and_leaves_real_data_alone(site):
    project, rendered = site
    client = TestClient(create_app(project.root, demo=True))
    assert client.get("/api/videos/new_phy").json()["status"] == "none"
    assert client.post("/api/videos/new_phy", headers=PRESS).status_code == 200
    s = _wait(client)
    assert s["status"] == "done" and s["demo"] and s["cost_inr"] == 0, s
    question, _, where = rendered[0]
    assert len(question["steps"]) == 3 and question["topics"] == ["Laws of Motion", "Friction"]
    assert where.root == project.root / "runs" / "_demo"
    assert client.get(s["video"]).content == b"video"
    assert "00:00:01.500" in client.get(s["captions"]).text
    assert (project.root / "data" / "inbox" / "new_phy.json").is_file()
    assert not (project.root / "outputs").exists() and not project.data_dir.exists()
    client.post("/api/videos/new_phy", headers=PRESS)
    assert len(rendered) == 1  # a finished video is not made twice


def test_locked_and_cross_site_presses_start_nothing(site):
    project, rendered = site
    client = TestClient(create_app(project.root))
    r = client.post("/api/videos/new_phy", headers=PRESS)
    assert r.status_code == 423 and "locked" in r.json()["detail"]
    assert client.post("/api/videos/new_phy").status_code == 403  # no header: some other page
    assert client.post("/api/videos/nope", headers=PRESS).status_code == 404
    assert client.get("/api/videos/new_phy/video.mp4").status_code == 404
    assert not rendered and not (project.runs_dir / "_web").exists()


def test_live_job_resumes_without_paying_twice_and_retries_fresh(site, monkeypatch):
    """Unlocked, with OpenRouter replaced by the demo client: first the solver is wrong, then the render fails."""
    project, rendered = site
    unlock(project)
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    calls, answer = [], {"label": "C"}

    class Router:
        def __init__(self, *_a, **_k):
            self.demo = webjobs.DemoClient({**load(GOOD / "test_phy_1.json")}, project)

        def complete_json(self, model, prompt, schema, **k):
            task = prompt.split("\n", 1)[0].split()[1]
            calls.append(task)
            self.demo.raw["answer"] = dict(answer)
            got = self.demo.complete_json(model, prompt, schema)
            got.cost_usd = 0.01
            return got

    monkeypatch.setattr("jee_explainer.batch.runner.OpenRouterClient", Router)
    client = TestClient(create_app(project.root))
    client.post("/api/videos/new_phy", headers=PRESS)
    s = _wait(client)
    assert s["status"] == "failed" and "official key" in s["error"] and calls == ["SOLVE"] * 2

    answer["label"] = "B"
    good = webjobs.render_and_archive
    monkeypatch.setattr(webjobs, "render_and_archive", lambda *a, **k: (None, {"issues": [{"problem": "manim"}]}))
    client.post("/api/videos/new_phy", headers=PRESS)
    s = _wait(client)
    assert s["status"] == "failed" and "manim" in s["error"]
    assert calls[2:] == ["SOLVE", "WRITE_SCRIPT", "PLAN_SCENES"]  # one fresh solve, not the stored wrong ones

    monkeypatch.setattr(webjobs, "render_and_archive", good)
    client.post("/api/videos/new_phy", headers=PRESS)
    s = _wait(client)
    assert s["status"] == "done" and len(calls) == 5, s  # only the render ran again
    assert abs(s["cost_inr"] - 0.05 * 95) < 0.01
    assert (project.data_dir / "new_phy.json").is_file()  # the solved record joined the question set


def test_a_numeric_question_passes_in_demo_and_a_dead_service_is_explained(site, monkeypatch):
    project, rendered = site
    path = project.root / "data" / "inbox" / "new_phy.json"
    raw = load(path) | {"options": [], "answer": {"label": None, "value": 41, "tolerance": 0.01}}
    path.write_text(json.dumps(raw), encoding="utf-8")
    client = TestClient(create_app(project.root, demo=True))
    client.post("/api/videos/new_phy", headers=PRESS)
    assert _wait(client)["status"] == "done" and len(rendered) == 1

    def down(*_a, **_k):
        raise LLMError("HTTP 503: upstream is down")

    monkeypatch.setattr(webjobs.DemoClient, "complete_json", down)
    client = TestClient(create_app(project.root, demo=True))
    client.post("/api/videos/new_phy", headers=PRESS)
    assert "HTTP 503" in _wait(client)["error"]


def test_job_left_running_by_a_dead_server_can_be_restarted(site):
    project, _ = site
    app = create_app(project.root)
    (project.runs_dir / "_web").mkdir(parents=True)
    (project.runs_dir / "_web" / "new_phy.json").write_text('{"status": "running", "stage": "script"}')
    s = TestClient(app).get("/api/videos/new_phy").json()
    assert s["status"] == "failed" and "half way" in s["error"]
