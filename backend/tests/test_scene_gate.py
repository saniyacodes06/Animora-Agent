from jee_explainer.gates.scene_gate import TEMPLATES, check_plan, check_scene

LIMITS = {"target_seconds": 20, "scene_seconds": (2, 25), "sum_tolerance": 0.08}


def card(sid, beats, seconds, **params):
    return {"id": sid, "beat_ids": beats, "template": "text_card",
            "params": {"title": "T", "body": "B", **params}, "duration_hint_seconds": seconds}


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
    assert issues and "lines" in issues[0].problem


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
