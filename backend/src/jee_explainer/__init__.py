"""JEE explainer pipeline, Phase 1: load, route, script agent, gate G1."""

import os
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
# Repo root: backend/src/jee_explainer -> repo. JEE_ROOT overrides it.
ROOT = Path(os.environ.get("JEE_ROOT") or PACKAGE_DIR.parents[2])


def load_env(root: Path) -> None:
    """<root>/backend/.env (KEY=value lines, gitignored) into os.environ; a variable already set wins.
    Called only where a real provider is about to be used, so tests and --fake runs never see keys."""
    path = Path(root) / "backend" / ".env"
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


def log_to_file(root: Path) -> None:
    """Also write log lines to <root>/logs/pipeline.log (gitignored), once per process and file."""
    import logging

    path = (Path(root) / "logs" / "pipeline.log").resolve()
    logger = logging.getLogger()
    if any(getattr(h, "baseFilename", None) == str(path) for h in logger.handlers):
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    handler = logging.FileHandler(path, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logger.addHandler(handler)
    logger.setLevel(min(logger.level or logging.INFO, logging.INFO))
