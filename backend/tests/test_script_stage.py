import copy
import json

from jee_explainer.llm.fake import FakeClient
from jee_explainer.runs import create_run, execute_run
from jee_explainer.stages.script import Settings

SETTINGS = Settings(target_seconds=25)


def _run(project, question, responses):
    decision = project.route(question)
    run_dir = create_run(project, question, decision, SETTINGS, fake=True)
    client = FakeClient(responses)
    summary = execute_run(run_dir, question, decision, client, SETTINGS, fake=True)
    return run_dir, summary, client


def _read(path):
    return json.loads(path.read_text())


def test_pass_first_time(project, phy, good_script):
    run_dir, summary, client = _run(project, phy, {"TASK: WRITE_SCRIPT": good_script})
    assert summary["status"] == "ok" and summary["issues"] == []
    assert len(client.calls) == 1
    assert not (run_dir / "script_repair.json").exists()
    script = _read(run_dir / "script.json")
    assert script["final_answer"]["label"] == "B" and script["question_id"] == "test_phy_1"
    gates = _read(run_dir / "gates.json")
    assert gates["G1"]["before"] == [] and gates["G1"]["after"] is None
    assert summary["prompts"] == [{"name": "script", "version": "v1"}]
    assert len(list((run_dir / "logs" / "llm").glob("*.json"))) == 1


def test_fail_then_pass_after_repair(project, phy, good_script):
    broken = copy.deepcopy(good_script)
    broken["final_answer"]["label"] = "D"
    broken["beats"][0]["kind"] = "intro"
    repair = {"final_answer": {"label": "B", "value": None}, "beats": [good_script["beats"][0]]}
    run_dir, summary, client = _run(project, phy, {"TASK: REPAIR_SCRIPT": repair, "TASK: WRITE_SCRIPT": broken})
    assert summary["status"] == "ok", summary["issues"]
    assert len(client.calls) == 2
    gates = _read(run_dir / "gates.json")
    assert gates["G1"]["before"] and gates["G1"]["after"] == []
    assert _read(run_dir / "script.json")["final_answer"]["label"] == "D"  # first draft kept
    assert _read(run_dir / "script_repair.json")["final_answer"]["label"] == "B"
    assert {p["name"] for p in summary["prompts"]} == {"script", "script_repair"}


def test_repair_only_replaces_flagged_beats(project, phy, good_script):
    broken = copy.deepcopy(good_script)
    broken["beats"][0]["kind"] = "intro"
    rogue = copy.deepcopy(good_script["beats"][2])
    rogue["narration"] = "changed but not flagged"
    repair = {"beats": [good_script["beats"][0], rogue]}
    run_dir, summary, _ = _run(project, phy, {"TASK: REPAIR_SCRIPT": repair, "TASK: WRITE_SCRIPT": broken})
    assert summary["status"] == "ok"
    assert _read(run_dir / "script_repair.json")["beats"][2]["narration"] == good_script["beats"][2]["narration"]


def test_fail_twice_needs_review(project, phy, good_script):
    broken = copy.deepcopy(good_script)
    broken["final_answer"]["label"] = "D"
    run_dir, summary, client = _run(project, phy, {"TASK: REPAIR_SCRIPT": {"beats": []}, "TASK: WRITE_SCRIPT": broken})
    assert summary["status"] == "needs_review"
    assert len(client.calls) == 2  # one repair round only
    assert any(i["target"] == "final_answer" for i in summary["issues"])


def test_bad_json_from_model_is_failed_run(project, phy):
    run_dir, summary, _ = _run(project, phy, {"TASK: WRITE_SCRIPT": "this is not json"})
    assert summary["status"] == "failed"
    assert (run_dir / "run_summary.json").exists()


def test_runs_never_overwrite(project, phy, good_script):
    a, _, _ = _run(project, phy, {"TASK: WRITE_SCRIPT": good_script})
    b, _, _ = _run(project, phy, {"TASK: WRITE_SCRIPT": good_script})
    assert a != b and a.exists() and b.exists()
