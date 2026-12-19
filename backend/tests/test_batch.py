"""Batch pipeline end to end against a fake Anthropic Batches API (httpx.MockTransport, no network)."""

import json
import re
import shutil

import httpx
import pytest
from conftest import GOOD, load, unlock

from jee_explainer.llm.fake import fake_plan_for, fake_script_for
from jee_explainer.runs import Project


def fake_anthropic(answer: dict, sent: list):
    """Answers each batch request by its TASK line, like the real model would (shape only)."""
    phy = load(GOOD / "test_phy_1.json")
    batches: dict[str, list] = {}

    def reply(params: dict) -> dict:
        text = params["messages"][0]["content"][-1]["text"]
        task = text.split("\n", 1)[0]
        if task.startswith("TASK: TAG"):
            return {"topics": ["Laws of Motion", "Newton's second law"], "difficulty": "medium"}
        if task.startswith("TASK: SOLVE"):
            return {"steps": phy["steps"], "formulas": ["F = ma"], "answer": answer}
        if task.startswith("TASK: WRITE_SCRIPT"):
            return fake_script_for(phy, 750)  # 300 s at 2.5 words a second
        if task.startswith("TASK: PLAN_SCENES"):
            beats = json.loads(re.search(r"<beats>\n(.*?)\n</beats>", text, re.S).group(1))
            return fake_plan_for(beats)
        raise AssertionError(f"unexpected request {task}")

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["x-api-key"] == "test-key"
        path = request.url.path
        if request.method == "POST":
            bid = f"msgbatch_{len(batches) + 1}"
            batches[bid] = json.loads(request.content)["requests"]
            sent.append(batches[bid])
            return httpx.Response(200, json={"id": bid, "processing_status": "in_progress"})
        bid = path.split("/")[4]
        if path.endswith("/results"):
            lines = [{"custom_id": r["custom_id"], "result": {"type": "succeeded", "message": {
                "content": [{"type": "text", "text": json.dumps(reply(r["params"]))}], "stop_reason": "end_turn",
                "usage": {"input_tokens": 1000, "output_tokens": 2000}}}} for r in batches[bid]]
            return httpx.Response(200, text="\n".join(json.dumps(x) for x in lines))
        return httpx.Response(200, json={"id": bid, "processing_status": "ended"})

    return httpx.MockTransport(handler)


@pytest.fixture
def inbox_project(project: Project, monkeypatch) -> Project:
    """A new question in data/inbox (no difficulty, topics or steps), questions folder of its own."""
    questions = project.root / "data" / "questions"
    shutil.copytree(GOOD, questions)
    raw = {k: v for k, v in load(GOOD / "test_phy_1.json").items()
           if k not in ("difficulty", "difficulty_source", "steps", "formulas")} | {"id": "new_phy"}
    (project.root / "data" / "inbox").mkdir(parents=True)
    (project.root / "data" / "inbox" / "new_phy.json").write_text(json.dumps(raw), encoding="utf-8")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    return Project.at(project.root, questions)


def test_batch_takes_a_raw_question_to_a_planned_run(inbox_project):
    from jee_explainer.batch.runner import run_job
    from jee_explainer.load import load_question

    unlock(inbox_project)
    sent: list = []
    result = run_job(inbox_project, ["new_phy"], job="j1", transport=fake_anthropic({"label": "B"}, sent),
                     sleep=lambda s: None, say=lambda s: None)
    assert result["rows"][0]["status"] == "ok", result
    # round 1 tag + solve together, then script, then plan: three batches
    assert [len(b) for b in sent] == [2, 1, 1]
    record = load_question(inbox_project.data_dir / "new_phy.json", inbox_project.root)
    assert record["topics"][0] == "Laws of Motion" and record["difficulty_source"] == "tagger"
    assert record["answer"] == {"label": "B", "value": None}  # the official key stays
    assert (inbox_project.root / "data" / "inbox" / "done" / "new_phy.json").is_file()
    run = inbox_project.runs_dir / "new_phy" / result["rows"][0]["run"]
    assert json.loads((run / "run_summary.json").read_text())["status"] == "ok"
    assert (run / "scene_plan.json").is_file()
    assert result["total_inr"] > 0  # batch cost is counted

    # The same job again: every answer is stored, nothing is sent.
    (inbox_project.root / "data" / "inbox" / "done" / "new_phy.json").replace(
        inbox_project.root / "data" / "inbox" / "new_phy.json")
    again = run_job(inbox_project, ["new_phy"], job="j1", transport=fake_anthropic({"label": "B"}, sent),
                    sleep=lambda s: None, say=lambda s: None)
    assert len(sent) == 3 and again["rows"][0]["status"] == "ok"


def test_batch_stops_on_wrong_answer_and_when_locked(inbox_project):
    from jee_explainer.batch.runner import run_job

    locked = run_job(inbox_project, ["new_phy"], job="j2", say=lambda s: None)  # config is locked by default
    assert locked["sent"] is False and locked["pending"] == 2 and "locked" in locked["reason"]

    unlock(inbox_project)
    sent: list = []
    result = run_job(inbox_project, ["new_phy"], job="j3", transport=fake_anthropic({"label": "C"}, sent),
                     sleep=lambda s: None, say=lambda s: None)
    row = result["rows"][0]
    assert row["status"] == "needs_review" and "official key" in row["issues"][0]
    assert [len(b) for b in sent] == [2, 1]  # the solver got one fresh try, then it stopped
    assert not (inbox_project.data_dir / "new_phy.json").exists()
