"""Stage 2: script agent, and its one-round repair (master document 5.3, 4.2)."""

from __future__ import annotations

import copy
import json
import re
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import yaml

from .. import PACKAGE_DIR
from ..gates.script_gate import KINDS, SCRIPT_SCHEMA, VISUALS, Issue, count_words, word_range
from ..llm.base import LLMClient, LLMResult
from ..load import Question
from ..route import RouteDecision

# Repair output: changed beats only, plus final_answer when flagged.
REPAIR_SCHEMA: dict[str, Any] = {
    "version": f"{SCRIPT_SCHEMA['version']}-repair",
    "type": "object",
    "required": ["beats"],
    "properties": {
        "final_answer": SCRIPT_SCHEMA["properties"]["final_answer"],
        "beats": {"type": "array", "items": SCRIPT_SCHEMA["$defs"]["beat"]},
    },
}


@dataclass(frozen=True)
class Prompt:
    name: str
    version: str
    text: str


def load_prompt(filename: str) -> Prompt:
    path = PACKAGE_DIR / "prompts" / filename
    name, version = path.stem.rsplit("_", 1)
    return Prompt(name, version, path.read_text(encoding="utf-8"))


SCRIPT_PROMPT = load_prompt("script_v1.txt")
REPAIR_PROMPT = load_prompt("script_repair_v1.txt")


@dataclass(frozen=True)
class Settings:
    target_seconds: float = 180
    wps: tuple[float, float] = (2.3, 2.6)
    tolerance: float = 0.08
    temperature: float = 0.2
    max_tokens: int = 6000
    timeout_seconds: float = 120
    retries: int = 3

    @classmethod
    def from_yaml(cls, path: Path | str) -> Settings:
        cfg = yaml.safe_load(Path(path).read_text())
        llm = cfg.get("llm", {})
        return cls(
            target_seconds=cfg.get("target_seconds", 180),
            wps=(cfg["words_per_second"]["min"], cfg["words_per_second"]["max"]),
            tolerance=cfg.get("word_tolerance", 0.08),
            temperature=llm.get("temperature", 0.2),
            max_tokens=llm.get("max_tokens", 6000),
            timeout_seconds=llm.get("timeout_seconds", 120),
            retries=llm.get("retries", 3),
        )

    @property
    def word_range(self) -> tuple[int, int]:
        return word_range(self.target_seconds, *self.wps, self.tolerance)


@dataclass
class StageCall:
    """One LLM call, with everything the run log needs."""

    stage: str
    prompt: Prompt
    prompt_text: str
    model: str
    result: LLMResult
    seconds: float


_PLACEHOLDER = re.compile(r"\{\{(\w+)\}\}")


def fill(template: str, **values: Any) -> str:
    """Single-pass substitution, so record text containing '{{...}}' is never re-expanded."""
    missing = set(_PLACEHOLDER.findall(template)) - values.keys()
    if missing:
        raise ValueError(f"prompt placeholders without values: {sorted(missing)}")
    return _PLACEHOLDER.sub(lambda m: str(values[m.group(1)]), template)


def _common(question: Question, settings: Settings) -> dict[str, Any]:
    low, high = settings.word_range
    record = {k: question.get(k) for k in ("text", "options", "answer", "steps", "formulas")}
    record["figure_description"] = (question.get("figure") or {}).get("description")
    return {
        "record": json.dumps(record, indent=2, ensure_ascii=False),
        "steps": "\n".join(f"{i}. {s}" for i, s in enumerate(question["steps"], start=1)),
        "answer": json.dumps(question["answer"]),
        "min_words": low,
        "max_words": high,
        "wps_min": settings.wps[0],
        "wps_max": settings.wps[1],
        "target_seconds": settings.target_seconds,
        "kinds": ", ".join(KINDS),
        "visuals": ", ".join(VISUALS),
    }


def _call(stage: str, prompt: Prompt, text: str, schema: dict[str, Any], model: str,
          client: LLMClient, settings: Settings) -> StageCall:
    t0 = time.monotonic()
    result = client.complete_json(model, text, schema, temperature=settings.temperature,
                                  max_tokens=settings.max_tokens)
    return StageCall(stage, prompt, text, model, result, time.monotonic() - t0)


def finalize(script: dict[str, Any], question: Question, decision: RouteDecision,
             settings: Settings) -> dict[str, Any]:
    """Set the fields our code owns (ids, config, target, word counts); never trust the model for them."""
    script = {**copy.deepcopy(script), "question_id": question["id"], "config": decision.config_name,
              "target_seconds": settings.target_seconds}
    for beat in script.get("beats") or []:
        if isinstance(beat, dict) and isinstance(beat.get("narration"), str):
            beat["word_count"] = count_words(beat["narration"])
    return script


def write_script(question: Question, decision: RouteDecision, client: LLMClient,
                 settings: Settings) -> tuple[dict[str, Any], StageCall]:
    text = fill(SCRIPT_PROMPT.text, **_common(question, settings),
                schema=json.dumps(SCRIPT_SCHEMA, indent=2))
    call = _call("script", SCRIPT_PROMPT, text, SCRIPT_SCHEMA, decision.models["script"], client, settings)
    return finalize(call.result.parsed, question, decision, settings), call


def merge_repair(script: dict[str, Any], repair: dict[str, Any], issues: list[Issue]) -> dict[str, Any]:
    """Replace flagged beats by id (any beat if a script-level issue exists), and final_answer if flagged."""
    beats = [b for b in script.get("beats") or [] if isinstance(b, dict)]
    ids = {b.get("id") for b in beats}
    targets = {i.target for i in issues}
    allowed = ids if targets - ids - {"final_answer"} else targets
    new = {b["id"]: b for b in repair.get("beats") or [] if isinstance(b, dict) and b.get("id") in allowed}
    merged = {**copy.deepcopy(script), "beats": [new.get(b.get("id"), b) for b in beats]}
    if "final_answer" in targets and isinstance(repair.get("final_answer"), dict):
        merged["final_answer"] = repair["final_answer"]
    return merged


def repair_script(script: dict[str, Any], issues: list[Issue], question: Question, decision: RouteDecision,
                  client: LLMClient, settings: Settings) -> tuple[dict[str, Any], StageCall]:
    text = fill(REPAIR_PROMPT.text, **_common(question, settings),
                script=json.dumps(script, indent=2, ensure_ascii=False),
                issues=json.dumps([asdict(i) for i in issues], indent=2, ensure_ascii=False),
                schema=json.dumps(SCRIPT_SCHEMA["$defs"]["beat"], indent=2))
    call = _call("script_repair", REPAIR_PROMPT, text, REPAIR_SCHEMA, decision.models["script"], client,
                 settings)
    merged = merge_repair(script, call.result.parsed, issues)
    return finalize(merged, question, decision, settings), call
