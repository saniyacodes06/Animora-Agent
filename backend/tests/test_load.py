import copy
import json

import pytest
from conftest import BAD, GOOD

from jee_explainer.load import QuestionValidationError, check_record, load_question, load_set


def test_valid_records_load():
    qs = load_set(GOOD)
    assert {q["id"] for q in qs} == {"test_phy_1", "test_mat_1", "test_chem_1"}
    assert load_question(GOOD / "test_phy_1.json")["answer"]["label"] == "B"


@pytest.mark.parametrize(
    "mutate, expected",
    [
        (lambda r: r.pop("subject"), "'subject' is a required property"),
        (lambda r: r.update(subject="biology"), "subject"),
        (lambda r: r.update(exam="mains"), "exam"),
        (lambda r: r.update(difficulty="extreme"), "difficulty"),
        (lambda r: r["answer"].update(label="E"), "answer.label 'E' is not one of the option labels"),
        (lambda r: r.update(steps=[]), "steps"),
        (lambda r: r.update(steps=["ok", "  "]), "steps/1"),
        (lambda r: r.update(steps="not a list"), "steps"),
        (lambda r: r.update(figure={"present": True, "path": "data/figs/missing.png"}), "figure.path"),
        (lambda r: (r.update(options=[]), r["answer"].update(value=None)), "answer.value is required"),
    ],
)
def test_each_rule_fails(phy, mutate, expected):
    record = copy.deepcopy(phy)
    mutate(record)
    errors = check_record(record)
    assert any(expected in e for e in errors), errors


def test_figure_present_and_existing_passes(phy, tmp_path):
    (tmp_path / "data" / "figs").mkdir(parents=True)
    (tmp_path / "data" / "figs" / "q.png").write_bytes(b"png")
    phy["figure"] = {"present": True, "path": "data/figs/q.png", "description": "a block"}
    assert check_record(phy, root=tmp_path) == []


def test_all_errors_reported_together():
    with pytest.raises(QuestionValidationError) as exc:
        load_set(BAD)
    errors = exc.value.errors
    for needle in ["bad_enums", "bad_missing", "bad_answer", "'biology'", "'mains'", "'extreme'",
                   "'subject' is a required property", "'steps' is a required property",
                   "answer.label 'E'", "figure.path", "steps/0"]:
        assert any(needle in e for e in errors), (needle, errors)


def test_duplicate_ids(tmp_path, phy):
    for name in ("a.json", "b.json"):
        (tmp_path / name).write_text(json.dumps(phy))
    with pytest.raises(QuestionValidationError, match="duplicate id"):
        load_set(tmp_path)


def test_final_json_preferred(tmp_path, phy):
    (tmp_path / "final.json").write_text(json.dumps([phy]))
    (tmp_path / "broken.json").write_text("{not json")  # ignored when final.json exists
    assert [q["id"] for q in load_set(tmp_path)] == ["test_phy_1"]


def test_empty_folder(tmp_path):
    with pytest.raises(QuestionValidationError, match="no question files"):
        load_set(tmp_path)


def test_check_set_catches_config_and_record_drift(tmp_path, phy):
    from jee_explainer.load import check_set

    (tmp_path / "final.json").write_text(json.dumps({"set": {"configs": {"A": [phy["id"]]}}, "questions": [phy]}))
    (tmp_path / f"{phy['id']}.json").write_text(json.dumps(phy))
    assert check_set(tmp_path, [phy], {phy["id"]: "A"}) == []
    assert "does not match the routing" in check_set(tmp_path, [phy], {phy["id"]: "B"})[0]
    (tmp_path / f"{phy['id']}.json").write_text(json.dumps({**phy, "text": "edited only here"}))
    assert "differs from its record" in check_set(tmp_path, [phy], {phy["id"]: "A"})[0]
