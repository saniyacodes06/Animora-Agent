"""Stage 1: config router. Difficulty -> config A or B, from config/models.yaml."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from .load import Question


@dataclass(frozen=True)
class RouteDecision:
    config_name: str
    models: dict[str, str]  # stage -> model id
    price_per_million: dict[str, float]
    verified: bool
    rate_inr_per_usd: float
    reasoning: dict[str, Any] | None = None  # OpenRouter `reasoning` request field for this config
    step_reasoning: dict[str, Any] = field(default_factory=dict)  # per step, for this config only (wins)


def read_models(models_file: Path | str) -> dict[str, Any]:
    return yaml.safe_load(Path(models_file).read_text())


def route(question: Question, models_file: Path | str) -> RouteDecision:
    cfg = read_models(models_file)
    difficulty = question.get("difficulty")
    name = cfg["routing"].get(difficulty)
    if name is None:
        raise ValueError(f"no config for difficulty {difficulty!r} in {models_file}")
    conf = cfg["configs"][name]
    return RouteDecision(
        config_name=name,
        models={k: v for k, v in conf.items() if isinstance(v, str)},
        price_per_million=dict(conf["price_per_million"]),
        verified=bool(cfg.get("verified", False)),
        rate_inr_per_usd=float(cfg["rate_inr_per_usd"]),
        reasoning=conf.get("reasoning"),
        step_reasoning=conf.get("step_reasoning") or {},
    )


def price_table(models_file: Path | str) -> dict[str, dict[str, float]]:
    """model id -> price_per_million, for every model in every config."""
    table: dict[str, dict[str, float]] = {}
    for conf in read_models(models_file)["configs"].values():
        for v in conf.values():
            if isinstance(v, str):
                table[v] = dict(conf["price_per_million"])
    return table
