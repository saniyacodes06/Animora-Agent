import copy

import pytest

from jee_explainer.gates.script_gate import check_script


def problems(script, question):
    return [(i.target, i.problem) for i in check_script(script, question)]


def test_good_script_passes(good_script, phy):
    assert check_script(good_script, phy) == []


def _set(path, value):
    def mutate(s):
        obj = s
        for key in path[:-1]:
            obj = obj[key]
        obj[path[-1]] = value
    return mutate


@pytest.mark.parametrize(
    "mutate, target, needle",
    [
        # 1. answer
        (_set(["final_answer", "label"], "C"), "final_answer", "final_answer.label is 'C'"),
        (_set(["final_answer"], {}), "final_answer", "final_answer.label is None"),
        # 2. step coverage and order
        (_set(["beats", 3, "step_ref"], None), "script", "step 3 is not covered"),
        (_set(["beats", 2, "step_ref"], 1), "script", "step 2 is not covered"),
        (_set(["beats", 1, "step_ref"], 3), "b03", "step_ref 2 comes after step 3"),
        (_set(["beats", 3, "step_ref"], 9), "b04", "step_ref 9 is not a step"),
        # 3. formula coverage
        (lambda s: [b.update(formula_refs=[], narration=b["narration"].replace("F = ma", "the law"),
                             on_screen="x") for b in s["beats"]], "script", "formula 'F = ma'"),
        # 4. word count
        (_set(["target_seconds"], 180), "script", "narration has 65 words"),
        # 5. enums
        (_set(["beats", 0, "kind"], "intro"), "b01", "kind 'intro' is not allowed"),
        (_set(["beats", 0, "visual"], "hologram"), "b01", "visual 'hologram' is not allowed"),
        # 6. forbidden content
        (_set(["beats", 0, "on_screen"], "see www.example.org"), "b01", "contains"),
        (_set(["beats", 0, "on_screen"], "mail me@x.org"), "b01", "contains"),
        (_set(["beats", 0, "on_screen"], "call 9876543210"), "b01", "contains"),
        (_set(["beats", 0, "on_screen"], "about <topic>"), "b01", "contains"),
        (_set(["beats", 0, "on_screen"], "As an AI model I think"), "b01", "contains"),
        # 6b. on-screen text: short, and not the narration
        (_set(["beats", 0, "on_screen"], "one two three four five six seven"), "b01", "on_screen has 7 words"),
        (_set(["beats", 0, "on_screen"], "on a smooth floor. How fast"), "b01", "on_screen repeats the narration"),
        # 7. unsupported numbers
        (_set(["beats", 3, "narration"], "That gives 7 metres per second squared, so 42 is wrong, option B."),
         "b04", "nor one operation on them: 42"),
        # 8. beat ids
        (_set(["beats", 1, "id"], "b01"), "script", "beat ids are"),
        (_set(["beats", 1, "id"], "b05"), "script", "beat ids are"),
    ],
)
def test_each_check_fails(good_script, phy, mutate, target, needle):
    script = copy.deepcopy(good_script)
    mutate(script)
    found = problems(script, phy)
    assert any(t == target and needle in p for t, p in found), found


def test_list_index_numbers_allowed(good_script, phy):
    script = copy.deepcopy(good_script)
    script["beats"][0]["narration"] = "Step 1 then step 4 and step 6. How fast does it speed up?"
    assert problems(script, phy) == []


def test_numeric_answer_tolerance():
    q = {"text": "x", "options": [], "answer": {"value": 100.0, "tolerance": 0.01}, "steps": ["s"],
         "formulas": []}
    base = {"target_seconds": 1, "beats": [
        {"id": "b01", "kind": "answer", "narration": "one", "on_screen": "", "visual": "answer_reveal",
         "step_ref": 1, "formula_refs": []}]}
    ok = {**base, "final_answer": {"label": None, "value": 100.9}}
    bad = {**base, "final_answer": {"label": None, "value": 101.5}}
    assert not [i for i in check_script(ok, q) if i.target == "final_answer"]
    assert [i for i in check_script(bad, q) if i.target == "final_answer"]


def test_malformed_script_reports_schema_issue(phy):
    found = problems({"beats": "nope"}, phy)
    assert found and all(t == "script" for t, _ in found)


def test_numbers_one_operation_away_are_allowed():
    from jee_explainer.gates.script_gate import one_step, supported
    allowed = one_step({16.0, 20.0, 5.0})
    assert supported(36, allowed) and supported(4, allowed) and supported(320, allowed)  # 16+20, 20/5, 16x20
    assert supported(4.47, allowed)  # root 20, said rounded
    assert not supported(37, allowed)


def test_formula_notation_is_normalised():
    from jee_explainer.gates.script_gate import _norm
    assert _norm("v² = u² − 2as") == _norm("v^2 = u^2 - 2 a s")
