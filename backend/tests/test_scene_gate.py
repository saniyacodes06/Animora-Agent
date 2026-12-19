from jee_explainer.gates.scene_gate import TEMPLATES, check_plan, check_scene

LIMITS = {"target_seconds": 20, "scene_seconds": (2, 25), "sum_tolerance": 0.08}


def card(sid, beats, seconds, **params):
    return {"id": sid, "beat_ids": beats, "template": "text_card",
            "params": {"title": f"T {sid}", "body": "B\nC", **params}, "duration_hint_seconds": seconds}


def test_catalogue_matches_script_visuals():
    from jee_explainer.gates.script_gate import VISUALS
    assert set(TEMPLATES) == set(VISUALS)


def test_good_plan_passes():
    plan = {"scenes": [card("s01", ["b01"], 10), card("s02", ["b02", "b03"], 10)]}
    assert check_plan(plan, ["b01", "b02", "b03"], **LIMITS) == []


def test_schema_error_is_plan_issue():
    issues = check_plan({"scenes": "nope"}, ["b01"], **LIMITS)
    assert issues and issues[0].target == "plan"


def test_beats_missing_twice_and_order():
    plan = {"scenes": [card("s01", ["b02"], 10), card("s02", ["b02"], 10)]}
    problems = " ".join(i.problem for i in check_plan(plan, ["b01", "b02"], **LIMITS))
    assert "missing beats ['b01']" in problems and "more than one scene ['b02']" in problems
    plan = {"scenes": [card("s01", ["b02"], 10), card("s02", ["b01"], 10)]}
    assert any("out of order" in i.problem for i in check_plan(plan, ["b01", "b02"], **LIMITS))


def test_duration_limits_and_sum():
    plan = {"scenes": [card("s01", ["b01"], 1.0), card("s02", ["b02"], 30.0)]}
    issues = check_plan(plan, ["b01", "b02"], **LIMITS)
    assert {i.target for i in issues} == {"s01", "s02", "plan"}  # plan: sum 31 s vs 20 s
    assert any("sum to 31.0" in i.problem for i in issues)


def test_scene_ids_in_order():
    plan = {"scenes": [card("s02", ["b01"], 10), card("s01", ["b02"], 10)]}
    assert any("not s01, s02" in i.problem for i in check_plan(plan, ["b01", "b02"], **LIMITS))


def test_unknown_template_and_extra_param():
    assert "unknown template" in check_scene({"id": "s01", "template": "free_code", "params": {}})[0].problem
    assert check_scene(card("s01", ["b01"], 5, colour="red"))  # params outside the schema are rejected


def test_text_too_long_for_frame():
    issues = check_scene(card("s01", ["b01"], 5, body="word " * 200))
    assert issues and "text too long" in issues[0].problem and "line(s)" in issues[0].fix_hint


def test_semantic_checks():
    graph = {"id": "s01", "template": "graph_line", "params": {
        "x_range": [0, 5], "y_range": [0, 5], "x_label": "t", "y_label": "v",
        "curves": [{"label": "v", "points": [[0, 0], [9, 1]]}]}}
    assert any("outside" in i.problem for i in check_scene(graph))
    eq = {"id": "s01", "template": "equation_build", "params": {"lines": ["\\frac{a}{b"]}}
    assert any("unbalanced" in i.problem for i in check_scene(eq))
    ans = {"id": "s01", "template": "answer_reveal",
           "params": {"options": [{"label": "A", "text": "1"}], "correct": "B"}}
    assert any("not one of the option labels" in i.problem for i in check_scene(ans))


def test_text_card_echo_of_narration():
    from jee_explainer.gates.scene_gate import echoes
    said = "Most students get this question wrong, and not because the maths is hard."
    assert echoes("Most students get this one wrong.\nNot because the maths is hard.", said)
    assert not echoes("One detail.\nOne trap.", said)
    assert not echoes("a < b", "It says a is less than b.")


def test_repeated_title_and_long_still_card():
    plan = {"scenes": [card("s01", ["b01"], 10, title="Same"), card("s02", ["b02"], 10, title="Same")]}
    assert any("same title" in i.problem and i.target == "s02" for i in check_plan(plan, ["b01", "b02"], **LIMITS))
    still = {"scenes": [card("s01", ["b01"], 18, body="a < b"), card("s02", ["b02"], 2)]}
    assert any("one-line text card" in i.problem for i in check_plan(still, ["b01", "b02"], **LIMITS))


def test_duplicate_title_fails_and_merged_build_passes():
    eq = lambda sid, beats, s, lines: {"id": sid, "beat_ids": beats, "template": "equation_build",
                                       "params": {"title": "Equation (1)", "lines": lines}, "duration_hint_seconds": s}
    split = {"scenes": [eq("s01", ["b01"], 10, ["x=4"]), eq("s02", ["b02"], 10, ["x^2=16"])]}
    assert any("same title" in i.problem for i in check_plan(split, ["b01", "b02"], **LIMITS))
    merged = {"scenes": [eq("s01", ["b01", "b02"], 20, ["x=4", "x^2=16"])]}
    assert check_plan(merged, ["b01", "b02"], **LIMITS) == []


def test_one_options_scene_only():
    reveal = lambda sid, beats: {"id": sid, "beat_ids": beats, "template": "answer_reveal",
                                 "params": {"title": f"T{sid}", "options": [{"label": "A", "text": "1"}],
                                            "correct": "A"}, "duration_hint_seconds": 10}
    two = {"scenes": [reveal("s01", ["b01"]), reveal("s02", ["b02"])]}
    assert any("second answer_reveal" in i.problem for i in check_plan(two, ["b01", "b02"], **LIMITS))
    one = {"scenes": [{**reveal("s01", ["b01", "b02"]), "duration_hint_seconds": 20}]}
    assert check_plan(one, ["b01", "b02"], **LIMITS) == []


def geo(*items):
    return {"id": "s01", "template": "geometry", "params": {"title": "Fig", "items": list(items)}}


def test_geometry_needs_fields_and_known_targets():
    ok = geo({"kind": "circle", "id": "c", "center": [0, 1], "radius": 1},
             {"kind": "rotate", "targets": ["c"], "about": [0, 0], "degrees": -30})
    assert check_scene(ok) == []
    problems = [i.problem for i in check_scene(geo({"kind": "circle", "center": [0, 1]},
                                                   {"kind": "move", "targets": ["x"], "by": [1, 0]}))]
    assert any("needs radius" in p for p in problems) and any("no earlier shape" in p for p in problems)


def test_geometry_fits_where_motions_end():
    from jee_explainer.templates.scenes import geometry_layout
    items = [{"kind": "circle", "id": "c", "center": [-2, 1], "radius": 1},
             {"kind": "move", "targets": ["c"], "by": [10, 0]}]
    k, (cx, _) = geometry_layout(items, w=12, h=6)
    assert cx == 3 and k == 1  # x from -3 (start) to 9 (after the move): 12 wide into 12


def test_long_option_text_may_wrap_to_two_lines():
    def reveal(text):
        return {"id": "s01", "template": "answer_reveal",
                "params": {"options": [{"label": "D", "text": text}], "correct": "D"}}
    assert not check_scene(reveal("The function f has NEITHER a point of local maximum NOR a point of local minimum "
                                  "in the interval (0, ∞)"))
    assert any("text too long" in i.problem for i in check_scene(reveal("word " * 40)))
