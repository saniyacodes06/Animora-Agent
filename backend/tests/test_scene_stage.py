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
    beats = split_beats(_read(scripted / "script.json")["beats"], int(25 * project.settings().mid_wps))
    good = {"scenes": [{"id": f"s{n:02d}", "beat_ids": [b["id"]], "template": "text_card",
                        "params": {"title": f"T{n}", "body": "B\nC"}} for n, b in enumerate(beats, 1)]}
    broken = json.loads(json.dumps(good))
    broken["scenes"][0]["template"] = "free_code"
    client = FakeClient({"TASK: REPAIR_SCENE_PLAN": good,  # v3: the repair returns the whole plan
                         "TASK: PLAN_SCENES": broken})
    s = execute_scene_plan(scripted, phy, project.route(phy), client, project.settings(phy))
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


def test_subtitles_use_word_timings_when_given():
    from jee_explainer.runs import subtitles
    words = [["So", 0.1, 0.3, " "], ["v", 0.3, 0.6, ""], [".", 0.6, 0.8, " "], ["Done", 1.0, 1.5, ""],
             ["!", 1.5, 1.6, ""]]
    srt = subtitles({"scenes": [{"start": 2.0, "end": 4.0, "beat_starts": [0], "audio": ["audio/b01.wav"],
                                 "words": words}]}, [])
    assert "1\n00:00:02,100 --> 00:00:02,800\nSo v." in srt and "2\n00:00:03,000 --> 00:00:03,600\nDone!" in srt
    # "R." comes as one token; a long sentence also breaks at a comma
    words = [["g", 0.0, 0.1, " "], ["R.", 0.1, 0.3, " "], ["Mass", 0.5, 0.8, " "]] \
        + [[f"w{i}", 1.0 + i, 1.5 + i, " "] for i in range(7)] + [[",", 7.5, 7.6, " "], ["end", 8.0, 8.5, ""]]
    srt = subtitles({"scenes": [{"start": 0.0, "end": 9.0, "beat_starts": [0], "audio": ["audio/b01.wav"],
                                 "words": words}]}, [])
    assert [c.split("\n")[2] for c in srt.strip().split("\n\n")] == ["g R.", "Mass w0 w1 w2 w3 w4 w5 w6 ,", "end"]


def test_word_times_follow_the_narration():
    from jee_explainer.templates.scenes import label_said, latex_keys, text_keys, word_times
    words = [["So", 0.0, 0.2, " "], ["cos", 1.0, 1.2, " "], ["theta", 1.2, 1.5, " "], ["is", 1.5, 1.6, " "],
             ["5", 4.0, 4.2, " "], ["over", 4.2, 4.4, " "], ["7", 4.4, 4.6, ""], [".", 4.6, 4.7, " "],
             ["A", 6.0, 6.1, " "], ["trap", 6.1, 6.5, ""], ["B", 7.0, 7.1, ""], [",", 7.1, 7.2, " "]]
    assert latex_keys(r"\cos\theta = \frac{5}{7}") == {"cos", "theta", "5", "7"}
    assert text_keys("Not zero: 5/7") == {"zero", "5", "7"}
    times = word_times(words, [latex_keys(r"\cos\theta = x"), latex_keys(r"\frac{5}{7}"), {"never"}], [0.0, 2.0, 3.0])
    assert times == [0.8, 3.8, 4.2]  # said at 1.0 and 4.0 (minus 0.2); no match keeps order, 0.4 s later
    assert label_said(words, "A", 0) is None and label_said(words, "B", 0) == 7.0  # "A trap" is not option A
    assert label_said([], "B", 0) is None  # stills have no word timings
    assert latex_keys(r"x^2 + 4y^2 = 8") == {"squared", "4", "8"}  # an exponent is said "squared", not "2"
    # "5" said at 4.0 would leave no time for the two lines after it (1 s each, scene ends at 4.5): moved earlier
    assert word_times(words, [{"cos"}, {"5"}, {"never"}, {"never"}], [0.0, 1.0, 2.0, 3.0], end=4.5, step=1.0) \
        == [0.5, 1.5, 2.0, 3.0]


@pytest.mark.skipif(subprocess.run(["ffmpeg", "-version"], capture_output=True).returncode != 0, reason="no ffmpeg")
def test_finish_normalises_loudness_and_adds_subtitle_track(tmp_path):
    from jee_explainer.runs import finish
    video, srt = tmp_path / "v.mp4", tmp_path / "v.srt"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=black:s=320x180:d=4",
                    "-f", "lavfi", "-i", "sine=f=440:d=4", "-af", "volume=-30dB", "-c:v", "libx264", "-c:a", "aac",
                    "-shortest", str(video)], check=True)
    srt.write_text("1\n00:00:00,000 --> 00:00:02,000\nHello\n", encoding="utf-8")
    finish(video, srt)
    kinds = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type", "-of", "csv=p=0",
                            str(video)], capture_output=True, text=True).stdout.split()
    assert kinds == ["video", "audio", "subtitle"]
    out = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(video), "-af", "ebur128", "-f", "null", "-"],
                         capture_output=True, text=True).stderr
    loud = float(out[out.rindex("I:"):].split()[1])
    assert -15.5 < loud < -12.5


def test_layout_problems_finds_overlaps_and_clipping(tmp_path):
    from manim import tempconfig
    with tempconfig({"media_dir": str(tmp_path)}):  # Text/MathTex write svg files there
        _layout_checks()


def _layout_checks():
    from manim import Circle, Line, MathTex, Text

    from jee_explainer.templates.scenes import layout_problems
    a, b = Text("Hello"), Text("World").shift([0.3, 0.1, 0])
    assert layout_problems([a, b], 14.2, 8) == ["text 'Hello' overlaps text 'World'"]
    eq = MathTex("x^2").shift([0, 2, 0])
    assert layout_problems([a, eq], 14.2, 8) == []  # apart
    assert layout_problems([a, Line([-3, 0, 0], [3, 0, 0])], 14.2, 8) == ["Line crosses text 'Hello'"]
    assert layout_problems([a, Circle(radius=2)], 14.2, 8) == []  # label inside a circle, clear of its stroke
    far = Text("edge").move_to([7, 0, 0])
    assert layout_problems([far], 14.2, 8) == ["'edge' goes past the frame edge"]


def test_scene_length_matches_narration_even_when_lines_are_said_late(tmp_path):
    from manim import tempconfig

    from jee_explainer.templates.scenes import EquationBuild

    class Late(EquationBuild):  # four lines all said in the last second of a 6 s scene
        params = {"title": "T", "lines": ["x = 1", "y = 2", "z = 3", "w = 4"]}
        seconds = 6.0
        words = [["x", 5.0, 5.1, " "], ["2", 5.2, 5.3, " "], ["3", 5.4, 5.5, " "], ["4", 5.6, 5.7, ""]]

    with tempconfig({"media_dir": str(tmp_path), "dry_run": True, "frame_rate": 60}):
        scene = Late()
        scene.render()
    assert abs(scene.time - 6.0) < 0.2  # not shorter (waits kept); late reveals sped up, a few frames over


def test_notebook_keeps_named_results_of_earlier_steps():
    from jee_explainer.stages.render import with_context
    eq = lambda i, *lines: {"id": f"s{i}", "beat_ids": [f"b{i}"], "template": "equation_build",  # noqa: E731
                            "params": {"lines": list(lines)}}
    scenes = [eq(1, "y = x^2", "P = (2, 4)"), eq(2, "x = y"), eq(3, "2x^2 = 2", "Q = (1, 1)"),
              eq(4, "r^2 = 1", "r = 1"), eq(5, "r = 2"), {**eq(6, "z"), "template": "text_card"}]
    beats = [{"id": f"b{i}", "step_ref": 1} for i in range(1, 7)]
    ctx = [s["context"] for s in with_context(scenes, beats)]
    assert [c["note_out"] for c in ctx] == ["P = (2, 4)", None, "Q = (1, 1)", "r = 1", "r = 2", None]  # x = y is working
    assert ctx[3]["notes"] == ["P = (2, 4)", "Q = (1, 1)"] and ctx[3]["carry_in"] is None  # Q shown in the panel
    assert ctx[2]["carry_in"] == "x = y"  # a working line still carries on in the middle
    assert ctx[5]["notes"] == ["P = (2, 4)", "Q = (1, 1)", "r = 2"]  # r = 2 took r = 1's place


def test_prepare_question_uses_saved_script_then_reuses_the_run(project, phy):
    from jee_explainer.llm.fake import fake_script_for
    from jee_explainer.runs import prepare_question
    assert prepare_question(project, phy) == (None, "LLM calls are locked and data/scripts has no saved script "
                                                    "for this question")
    saved = project.root / "data" / "scripts" / phy["id"]
    saved.mkdir(parents=True)
    settings = project.settings(phy)  # a saved script of the right length for this question
    script = fake_script_for(phy, round(settings.target_seconds * settings.mid_wps))
    (saved / "script.json").write_text(json.dumps(script), encoding="utf-8")
    run_dir, how = prepare_question(project, phy)
    assert how == "written" and (run_dir / "scene_plan.json").is_file()
    assert prepare_question(project, phy) == (run_dir, "reused")  # nothing is made twice
    script["beats"][0]["on_screen"] = "Edited"  # a changed saved script must not reuse the old run
    (saved / "script.json").write_text(json.dumps(script), encoding="utf-8")
    new_dir, how = prepare_question(project, phy)
    assert how == "written" and new_dir != run_dir


def test_free_body_and_geometry_render(tmp_path):
    from manim import tempconfig

    from jee_explainer.templates.scenes import FreeBody, GeometryScene

    class Body(FreeBody):
        params = {"title": "Forces", "body_label": "m", "forces": [{"label": "mg", "angle_deg": -90},
                                                                    {"label": "F_{net}", "angle_deg": 30}]}
        seconds = 4.0

    class Shape(GeometryScene):
        params = {"title": "Plates", "items": [{"kind": "line", "id": "a", "from": [-2, 0], "to": [2, 0], "label": "E_A"},
                                               {"kind": "arrow", "id": "b", "from": [0, 0], "to": [0, 2], "label": "d/2"}]}
        seconds = 4.0

    for cls in (Body, Shape):
        with tempconfig({"media_dir": str(tmp_path), "dry_run": True}):
            cls().render()
