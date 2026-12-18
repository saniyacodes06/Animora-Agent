from jee_explainer.cli import main
from jee_explainer.pilot import pilot_report


def test_pilot_fake_writes_table(project, capsys):
    args = ["--root", str(project.root), "--data", str(project.data_dir), "pilot", "test_phy_1", "--fake",
            "--repeat", "2"]
    assert main(args) == 0
    text = (project.runs_dir / "pilot_summary.md").read_text(encoding="utf-8")
    assert text.count("| test_phy_1 | v2 |") == 2 and text.count("| test_phy_1 | v3 |") == 2
    assert len(list((project.runs_dir / "test_phy_1").iterdir())) == 4  # every run is its own folder


def _row(v, g1, repairs):
    return {"question": "q", "prompts": v, "run_id": "r", "status": "ok", "g1_first_pass": g1, "g2_first_pass": True,
            "repairs": repairs, "words": 0, "narration_seconds_est": 0, "cost_inr": 0.0, "cached_tokens": 0,
            "seconds": 0}


def test_decision_rule():
    assert "adopt v3" in pilot_report([_row("v2", False, 1), _row("v3", True, 0)])
    assert "keep v2" in pilot_report([_row("v2", True, 1), _row("v3", False, 0)])  # fewer repairs, lower pass
    assert "keep v2" in pilot_report([_row("v2", True, 0), _row("v3", True, 0)])  # not fewer repairs
