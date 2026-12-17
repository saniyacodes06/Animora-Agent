import json
import subprocess
from pathlib import Path

import pytest

from jee_explainer.gates.script_gate import count_words
from jee_explainer.llm.fake import FakeClient
from jee_explainer.runs import execute_render, execute_scene_plan, find_run, plan_question, run_question
from jee_explainer.stages.render import scene_code
from jee_explainer.stages.scene_plan import answer_params, split_beats, split_narration


def _read(path):
    return json.loads(path.read_text())


def fake_manim(fail_ids=()):
    """Stands in for subprocess.run: writes <media>/videos/x/<sid>.mp4, or fails for the given scene ids."""
    calls = []

    def run(cmd, **_kw):
        calls.append(cmd)
        sid = cmd[cmd.index("-o") + 1]
        if sid in fail_ids:
            return subprocess.CompletedProcess(cmd, 1, "", "LaTeX Error: something broke")
        out = Path(cmd[cmd.index("--media_dir") + 1]) / "videos" / "x" / f"{sid}.mp4"
        out.parent.mkdir(parents=True)
        out.write_bytes(b"fake mp4 " + sid.encode())
        return subprocess.CompletedProcess(cmd, 0, "", "")

    run.calls = calls
    return run


# ---- splitting long beats (decision 2026-12-16: split in code, keep the narration word for word) ----

def test_split_keeps_every_word_and_respects_limit():
    text = "One two three four five. Six seven eight. Nine ten eleven twelve thirteen fourteen. Fifteen."
    parts = split_narration(text, 6)
    assert " ".join(parts).split() == text.split()
    assert all(count_words(p) <= 6 for p in parts)
    assert len(parts) == 3  # the fewest parts that fit


def test_short_beat_is_untouched_and_long_beat_gets_letters():
    beats = [{"id": "b01", "narration": "short one.", "word_count": 2},
             {"id": "b02", "narration": "a b c d. e f g h.", "word_count": 8}]
    out = split_beats(beats, 4)
    assert [b["id"] for b in out] == ["b01", "b02a", "b02b"]
    assert out[0] is beats[0]
    assert out[1]["split_from"] == "b02" and out[1]["narration"] == "a b c d."


def test_answer_reveal_content_comes_from_record(phy):
    p = answer_params(phy)
    assert p["correct"] == (phy["answer"]["label"] or str(phy["answer"]["value"]))
    assert len(p["options"]) == len(phy.get("options") or [])


def test_generated_code_cannot_inject():
    scene = {"id": "s01", "template": "text_card", "duration_hint_seconds": 5.0,
             "params": {"title": "x')\nimport os\nos.system('rm -rf ~')#", "body": "\"\"\"; raise"}}
    code = scene_code(scene)
    compile(code, "s01.py", "exec")
    ns: dict = {}
    exec(code.replace("from jee_explainer.templates.scenes import TextCard", "TextCard = object"), ns)
    assert ns["Scene_s01"].params == scene["params"]  # text stays data


# ---- full fake path: script -> plan (G2) -> render ----

@pytest.fixture
def scripted(project, phy):
    summary = run_question(project, phy, fake=True)
    assert summary["status"] == "ok"
    return project.runs_dir / phy["id"] / summary["run_id"]


def test_plan_then_render_with_cache(project, phy, scripted):
    s = plan_question(project, phy, fake=True)
    assert s["status"] == "ok", s["issues"]
    gates = _read(scripted / "gates.json")
    assert gates["G2"]["before"] == [] and gates["G1"]["after"] is None
    plan = _read(scripted / "scene_plan.json")
    assert all(sc["duration_hint_seconds"] > 0 for sc in plan["scenes"])
    assert [r["name"] for r in s["stages"]] == ["script", "scene_plan"]

    settings, decision = project.settings(), project.route(phy)
    manim = fake_manim()
    cache = project.runs_dir / "_cache" / "render"
    s = execute_render(scripted, phy, decision, FakeClient({}), settings, cache, manim)
    assert s["status"] == "ok" and len(s["output"]) == len(plan["scenes"]) == len(manim.calls)
    assert (scripted / "renders" / "s01.mp4").read_bytes() == b"fake mp4 s01"
    assert (scripted / "scenes" / "s01.py").is_file()

    again = fake_manim()
    s = execute_render(scripted, phy, decision, FakeClient({}), settings, cache, again)
    assert again.calls == [] and s["stages"][-1]["cache_hits"] == len(plan["scenes"])
    assert [r["name"] for r in s["stages"]] == ["script", "scene_plan", "render"]  # re-run never double counts


def test_render_repair_once_then_needs_review(project, phy, scripted):
    plan_question(project, phy, fake=True)
    settings, decision = project.settings(), project.route(phy)
    cache = project.runs_dir / "_cache" / "render"
    fixed = {"params": {"title": "Fixed", "body": "ok"}}
    client = FakeClient({"TASK: REPAIR_RENDER": fixed})
    # s01 fails once; the repaired params change the code, so the second render is a new call that succeeds
    manim = fake_manim(fail_ids=())
    first = {"n": 0}

    def flaky(cmd, **kw):
        if cmd[cmd.index("-o") + 1] == "s01" and first["n"] == 0:
            first["n"] += 1
            return subprocess.CompletedProcess(cmd, 1, "", "LaTeX Error")
        return manim(cmd, **kw)

    s = execute_render(scripted, phy, decision, client, settings, cache, flaky)
    renders = _read(scripted / "renders.json")
    assert s["status"] == "ok" and renders["scenes"][0]["repaired"] is True
    assert renders["render_fixes"]["s01"] == fixed["params"]
    assert any(r["name"] == "render_repair" for r in s["stages"])

    # a scene that keeps failing: one repair only, then needs_review with the error kept
    client = FakeClient({"TASK: REPAIR_RENDER": {"params": {"title": "Again", "body": "x"}}})
    s = execute_render(scripted, phy, decision, client, settings, project.runs_dir / "_cache" / "r2",
                       fake_manim(fail_ids=("s02",)))
    assert s["status"] == "needs_review" and [i["target"] for i in s["issues"]] == ["s02"]
    assert len(client.calls) == 1


def test_plan_repair_round(project, phy, scripted):
    beats = split_beats(_read(scripted / "script.json")["beats"], 61)
    good = {"scenes": [{"id": f"s{n:02d}", "beat_ids": [b["id"]], "template": "text_card",
                        "params": {"title": f"T{n}", "body": "B\nC"}} for n, b in enumerate(beats, 1)]}
    broken = json.loads(json.dumps(good))
    broken["scenes"][0]["template"] = "free_code"
    client = FakeClient({"TASK: REPAIR_SCENE_PLAN": {"scenes": [good["scenes"][0]]},
                         "TASK: PLAN_SCENES": broken})
    s = execute_scene_plan(scripted, phy, project.route(phy), client, project.settings())
    gates = _read(scripted / "gates.json")
    assert gates["G2"]["before"] and gates["G2"]["after"] == [] and s["status"] == "ok"
    assert _read(scripted / "scene_plan_repair.json")["scenes"][0]["template"] == "text_card"


def test_plan_refuses_script_that_did_not_pass(project, phy, scripted):
    gates = _read(scripted / "gates.json")
    gates["G1"]["before"] = [{"target": "b01", "problem": "x", "fix_hint": "y"}]
    (scripted / "gates.json").write_text(json.dumps(gates))
    with pytest.raises(FileNotFoundError):
        find_run(project, phy["id"], fake=True)
    with pytest.raises(ValueError):
        execute_scene_plan(scripted, phy, project.route(phy), FakeClient({}), project.settings())


def test_render_refuses_plan_that_did_not_pass(project, phy, scripted):
    with pytest.raises(ValueError):
        execute_render(scripted, phy, project.route(phy), FakeClient({}), project.settings(),
                       project.runs_dir / "_cache" / "render", fake_manim())
