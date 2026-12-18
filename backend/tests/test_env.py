import logging

from jee_explainer import load_env, log_to_file


def test_load_env_never_overrides(tmp_path, monkeypatch):
    (tmp_path / "backend").mkdir()
    (tmp_path / "backend" / ".env").write_text("# c\nJEE_T1=from_file\nJEE_T2=\"quoted\"\n", encoding="utf-8")
    monkeypatch.setenv("JEE_T1", "already")
    monkeypatch.delenv("JEE_T2", raising=False)
    load_env(tmp_path)
    import os
    assert os.environ["JEE_T1"] == "already" and os.environ["JEE_T2"] == "quoted"
    monkeypatch.delenv("JEE_T2")


def test_log_file_once(tmp_path):
    log_to_file(tmp_path)
    log_to_file(tmp_path)
    root = logging.getLogger()
    mine = [h for h in root.handlers if getattr(h, "baseFilename", "").startswith(str(tmp_path.resolve()))]
    assert len(mine) == 1
    logging.getLogger("x").info("hello")
    mine[0].flush()
    assert "hello" in (tmp_path / "logs" / "pipeline.log").read_text(encoding="utf-8")
    root.removeHandler(mine[0])
    mine[0].close()


def test_locked_llm_sends_nothing(project, monkeypatch):
    from dataclasses import replace

    import pytest

    from jee_explainer.llm.base import LLMError
    from jee_explainer.runs import LockedClient, make_client
    monkeypatch.setenv("OPENROUTER_API_KEY", "would-be-used")
    q = project.questions()[0]
    client = make_client(project, q, replace(project.settings(), locked=True), fake=False)
    assert isinstance(client, LockedClient)
    with pytest.raises(LLMError, match="locked"):
        client.complete_json("m", "p", {}, temperature=0, max_tokens=1)
