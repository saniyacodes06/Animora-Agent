"""JEE explainer pipeline, Phase 1: load, route, script agent, gate G1."""

import os
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
# Repo root: backend/src/jee_explainer -> repo. JEE_ROOT overrides it.
ROOT = Path(os.environ.get("JEE_ROOT") or PACKAGE_DIR.parents[2])
