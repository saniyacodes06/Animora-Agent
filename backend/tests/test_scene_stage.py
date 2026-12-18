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
        ext = ".png" if "-s" in cmd else ".mp4"  # -s: last frame only
        out = Path(cmd[cmd.index("--media_dir") + 1]) / "videos" / "x" / f"{sid}{ext}"
        out.parent.mkdir(parents=True)
        out.write_bytes(b"fake mp4 " + sid.encode())
        return subprocess.CompletedProcess(cmd, 0, "", "")

    run.calls = calls
    return run


# ---- splitting long beats (decision 2026-12-16: split in code, keep the narration word for word) ----

def test_split_cuts_only_at_sentence_ends():
    text = "One two three four five. Six seven eight. Nine ten eleven twelve thirteen fourteen."
    assert split_narration(text, 6) == ["One two three four five.", "Six seven eight.",
                                        "Nine ten eleven twelve thirteen fourteen."]


def test_split_joins_a_tiny_last_part():
    text = "One two three four five. Six seven eight. Nine ten eleven twelve thirteen fourteen. Fifteen."
    parts = split_narration(text, 6)
    assert " ".join(parts).split() == text.split()
    assert all(2 <= count_words(p) <= 6 for p in parts)  # no one-word scene
    assert parts[:2] == ["One two three four five.", "Six seven eight."]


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
    client = FakeClient({"TASK: REPAIR_SCENE_PLAN": good,  # v3: the repair returns the whole plan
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



def test_v3_repair_takes_the_whole_plan():
    from jee_explainer.gates.script_gate import Issue
    from jee_explainer.stages.scene_plan import merge_plan_repair
    plan = {"scenes": [{"id": "s01"}, {"id": "s02"}]}
    split = {"scenes": [{"id": "s01"}, {"id": "s02"}, {"id": "s03"}]}  # s02 split in two
    assert merge_plan_repair(plan, split, [Issue("s02", "too long", "x")], whole=True) == split
    assert merge_plan_repair(plan, split, [Issue("s02", "too long", "x")]) == plan | {"scenes": [{"id": "s01"}, {"id": "s02"}]}


def test_parallel_render_matches_serial_and_shares_the_formula_cache(project, phy, scripted):
    from dataclasses import replace
    plan_question(project, phy, fake=True)
    settings, decision = project.settings(), project.route(phy)
    out = {}
    for workers in (1, 4):
        manim = fake_manim()
        cache = project.runs_dir / f"_cache_{workers}" / "render"
        s = execute_render(scripted, phy, decision, FakeClient({}), replace(settings, render_workers=workers), cache,
                           manim)
        assert s["status"] == "ok"
        out[workers] = {p.name: p.read_bytes() for p in (scripted / "renders").glob("s*.mp4")}
        cfgs = {Path(c[c.index("--config_file") + 1]) for c in manim.calls}
        assert all(c.parent.parent.name == "manim" and c.is_file() and cache.parent.name in str(c) for c in cfgs), cfgs
        assert len(cfgs) <= workers
        assert "tex_dir" in next(iter(cfgs)).read_text()
    assert out[1] == out[4] and out[1]


def test_stills_render_last_frames_and_cache(project, phy, scripted):
    from jee_explainer.runs import execute_stills
    plan_question(project, phy, fake=True)
    manim = fake_manim()
    cache = project.runs_dir / "_cache" / "render"
    results = execute_stills(scripted, project.settings(), cache, manim)
    assert results and all(r.ok for r in results) and all("-s" in c for c in manim.calls)
    assert all((scripted / "qc" / f"{r.scene_id}_final.png").is_file() for r in results)
    again = fake_manim()
    assert all(r.cache_hit for r in execute_stills(scripted, project.settings(), cache, again)) and not again.calls


def test_subtitles_split_sentences_inside_their_beat():
    from jee_explainer.runs import subtitles
    timeline = {"scenes": [{"start": 10.0, "end": 20.6, "beat_starts": [0, 5], "audio": ["audio/b01.wav", "audio/b02.wav"]}]}
    beats = [{"id": "b01", "narration": "One two. Three four five six."}, {"id": "b02", "narration": "Seven."}]
    srt = subtitles(timeline, beats)
    assert "00:00:10,000 --> 00:00:11,466\nOne two." in srt  # 2 of 6 words in a 4.4 s beat
    assert "3\n00:00:15,000 --> 00:00:20,000\nSeven." in srt
