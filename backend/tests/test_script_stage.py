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
    assert [{k: p[k] for k in ("name", "version")} for p in summary["prompts"]] == [{"name": "script", "version": "v2"}]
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


def test_billed_unusable_output_is_logged_and_costed(project, phy):
    from jee_explainer.llm.base import LLMError, LLMResult

    class CutOff(FakeClient):
        def complete_json(self, *a, **k):
            raise LLMError("output cut off", LLMResult({}, "", "h", 100, 6000, 0.002))

    decision = project.route(phy)
    run_dir = create_run(project, phy, decision, SETTINGS, fake=True)
    summary = execute_run(run_dir, phy, decision, CutOff({}), SETTINGS, fake=True)
    assert summary["status"] == "failed" and "output cut off" in summary["issues"][0]["problem"]
    assert summary["total_calls"] == 1 and summary["total_cost_usd"] == 0.002
    assert [p.name for p in (run_dir / "logs" / "llm").iterdir()] == ["01_script_failed.json"]


def test_repair_fills_a_beat_with_no_id_by_position(project, phy, good_script):
    # Sonnet, physics_Adv7, 2026-12-15: draft ended with a stray {"id": null}; repair sent "b05" for it.
    broken = copy.deepcopy(good_script)
    last = broken["beats"].pop()
    broken["beats"] += [{**last, "id": "b04"}, {"id": None}]
    broken["beats"][3]["narration"] = "That gives the result."  # keep word count in range with the extra beat
    fixed = {**last, "id": "b05", "kind": "recap", "visual": "text_card", "step_ref": None,
             "narration": "Recap: smooth floor, so a equals F over m."}
    run_dir, summary, _ = _run(project, phy, {"TASK: REPAIR_SCRIPT": {"beats": [fixed]}, "TASK: WRITE_SCRIPT": broken})
    beats = _read(run_dir / "script_repair.json")["beats"]
    assert [b["id"] for b in beats] == ["b01", "b02", "b03", "b04", "b05"]
    assert not any("beats/4" in i["problem"] for i in summary["issues"])


def test_v3_sends_system_prompt_and_step_settings(project, phy, good_script):
    settings = Settings(target_seconds=25, prompts="v3",
                        steps={"script": {"temperature": 0.6, "max_tokens": 16000, "reasoning": {"effort": "medium"}}})
    decision = project.route(phy)
    run_dir = create_run(project, phy, decision, settings, fake=True)
    client = FakeClient({"TASK: WRITE_SCRIPT": good_script})
    summary = execute_run(run_dir, phy, decision, client, settings, fake=True)
    call = client.calls[0]
    assert "<rules>" in call["system"] and "<question_record>" in call["prompt"]
    assert "{{" not in call["system"] + call["prompt"]  # every placeholder filled
    # models.yaml config A sets step_reasoning.script (Haiku reasoned away all 16000 tokens at medium): it wins
    want = decision.step_reasoning.get("script", {"effort": "medium"})
    assert (call["temperature"], call["max_tokens"], call["reasoning"]) == (0.6, 16000, want)
    assert summary["prompts"][0]["version"] == "v3"
    log = json.loads(next((run_dir / "logs" / "llm").glob("*.json")).read_text(encoding="utf-8"))
    assert log["request"]["system"] == call["system"] and log["request"]["temperature"] == 0.6


def test_repair_gets_only_failing_beats(good_script):
    from jee_explainer.gates.script_gate import Issue
    from jee_explainer.stages.script import failing_beats
    beats = good_script["beats"]
    assert [b["id"] for b in failing_beats(good_script, [Issue("b02", "x", "y")])] == ["b02"]
    assert failing_beats(good_script, [Issue("script", "too short", "y")]) == beats  # whole-script issue
    assert failing_beats(good_script, [Issue("final_answer", "x", "y")]) == []
