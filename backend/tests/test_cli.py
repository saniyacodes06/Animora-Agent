from conftest import BAD, GOOD

from jee_explainer import ROOT
from jee_explainer.cli import main


def _args(project, *rest):
    return ["--root", str(project.root), "--data", str(project.data_dir), *rest]


def test_validate_fixtures(project, capsys):
    assert main(_args(project, "validate")) == 0
    out = capsys.readouterr().out
    assert "3 records valid" in out and "test_chem_1" in out


def test_validate_bad_folder(tmp_path, capsys):
    assert main(["--root", str(ROOT), "--data", str(BAD), "validate"]) == 1
    assert "bad_enums" in capsys.readouterr().err


def test_route(project, capsys):
    assert main(_args(project, "route", "test_chem_1")) == 0
    assert "config B" in capsys.readouterr().out


def test_script_fake_one(project, capsys):
    assert main(_args(project, "script", "test_phy_1", "--fake")) == 0
    assert "test_phy_1: ok" in capsys.readouterr().out
    assert len(list((project.runs_dir / "test_phy_1").iterdir())) == 1


def test_script_fake_all_writes_summary(project):
    assert main(_args(project, "script", "--all", "--fake")) == 0
    text = (project.runs_dir / "phase1_summary.md").read_text()
    assert all(qid in text for qid in ("test_phy_1", "test_mat_1", "test_chem_1"))


def test_script_real_without_key_fails(project, capsys):
    from conftest import unlock
    unlock(project)
    assert main(_args(project, "script", "test_phy_1")) == 1
    assert "OPENROUTER_API_KEY" in capsys.readouterr().err


def test_unknown_id(project):
    assert main(_args(project, "script", "nope", "--fake")) == 1


def test_fixtures_dir_is_good():
    assert GOOD.is_dir()


def test_script_all_parallel_matches_serial(project, capsys):
    def lines(workers):
        assert main(_args(project, "script", "--all", "--fake", "--workers", workers)) == 0
        return [ln.split(" (")[0] for ln in capsys.readouterr().out.splitlines() if ln.startswith("test_")]
    serial = lines("1")
    assert serial == lines("6") and len(serial) == 3


def test_locked_config_sends_nothing(project, capsys, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "would-be-used")
    assert main(_args(project, "script", "test_phy_1")) == 1
    assert "LLM calls are locked" in capsys.readouterr().out
