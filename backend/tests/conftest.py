import json
import shutil
import socket
from pathlib import Path

import httpx
import pytest

from jee_explainer import ROOT
from jee_explainer.runs import Project

FIXTURES = Path(__file__).parent / "fixtures"
GOOD = FIXTURES / "good" / "questions"
BAD = FIXTURES / "bad"


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Every test runs offline: any socket connect or real httpx transport raises."""

    def blocked(*_a, **_k):
        raise RuntimeError("network access is blocked in tests")

    real_connect = socket.socket.connect

    def connect(sock, address):  # Windows asyncio builds its self-pipe with a loopback socketpair
        if isinstance(address, tuple) and address[0] in ("127.0.0.1", "::1"):
            return real_connect(sock, address)
        blocked()

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket, "create_connection", blocked)
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", blocked)
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", blocked)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)


@pytest.fixture
def project(tmp_path) -> Project:
    """A throwaway repo root: real config files, fixture questions, empty runs/."""
    shutil.copytree(ROOT / "config", tmp_path / "config")
    cfg = tmp_path / "config" / "pipeline.yaml"  # tests start locked whatever the real config says; unlock() opens
    cfg.write_text(cfg.read_text(encoding="utf-8").replace("locked: false", "locked: true"), encoding="utf-8")
    return Project.at(tmp_path, GOOD)


def unlock(project: Project) -> None:
    """Turn llm.locked off in the throwaway config, to test what a real (unlocked) run does."""
    cfg = project.root / "config" / "pipeline.yaml"
    cfg.write_text(cfg.read_text(encoding="utf-8").replace("locked: true", "locked: false"), encoding="utf-8")


def load(path: Path) -> dict:
    return json.loads(path.read_text())


@pytest.fixture
def phy() -> dict:
    return load(GOOD / "test_phy_1.json")


@pytest.fixture
def good_script() -> dict:
    return load(FIXTURES / "good" / "script_test_phy_1.json")
