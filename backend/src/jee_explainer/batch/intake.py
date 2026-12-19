"""The two steps before the script: tag (topics, difficulty, figure description) and solve (steps, answer).

Input is a raw question (data/inbox/<id>.json): id, subject, exam, text, and optionally options, answer (the
official key), figure, paper, question_number. Output is a full question record that load.py accepts. The solver
never sees the official key; when there is one, its answer must match it, else the question stops for review.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .. import PACKAGE_DIR
from ..llm.base import LLMError
from ..load import check_record
from ..stages.script import fill
from .replay import BatchConfig, ReplayClient, Waiting

TAG_SCHEMA: dict[str, Any] = {
    "version": "tag-1", "type": "object", "required": ["topics", "difficulty"],
    "properties": {"topics": {"type": "array", "items": {"type": "string"}, "minItems": 2, "maxItems": 4},
                   "difficulty": {"enum": ["easy", "medium", "hard"]},
                   "figure_description": {"type": ["string", "null"]}}}
SOLVE_SCHEMA: dict[str, Any] = {
    "version": "solve-1", "type": "object", "required": ["steps", "answer"],
    "properties": {"steps": {"type": "array", "items": {"type": "string"}, "minItems": 3, "maxItems": 8},
                   "formulas": {"type": "array", "items": {"type": "string"}},
                   "answer": {"type": "object", "properties": {"label": {"type": ["string", "null"]},
                                                               "value": {"type": ["number", "null"]}}}}}
FIELDS = ("id", "paper", "question_number", "subject", "exam", "difficulty", "difficulty_source", "topics", "text",
          "text_source", "options", "answer", "steps", "formulas", "figure", "notes")


def _prompt(step: str) -> tuple[str, str]:
    folder = PACKAGE_DIR / "prompts" / "batch"
    return ((folder / f"{step}.system.txt").read_text(encoding="utf-8"),
            (folder / f"{step}.user.txt").read_text(encoding="utf-8"))


def _ask(step: str, schema: dict[str, Any], raw: dict[str, Any], client: ReplayClient, config: BatchConfig,
         root: Path) -> dict[str, Any]:
    system, user = _prompt(step)
    shown = {k: raw[k] for k in ("subject", "exam", "text", "options") if raw.get(k)}  # never the answer key
    figure = raw.get("figure") or {}
    images = [root / figure["path"]] if figure.get("present") and figure.get("path") else []
    if figure.get("description"):
        shown["figure_description"] = figure["description"]
    conf = config.raw["steps"][step]
    client.stage = step
    return client.complete_json(conf["model"], fill(user, question=json.dumps(shown, indent=2, ensure_ascii=False),
                                                    schema=json.dumps(schema, indent=2)), schema,
                                temperature=0.2, max_tokens=conf["max_tokens"], reasoning=conf.get("reasoning"),
                                system=system, images=images).parsed


def check_tag(out: dict[str, Any], raw: dict[str, Any]) -> list[str]:
    topics = out.get("topics")
    problems = []
    if not (isinstance(topics, list) and 2 <= len(topics) <= 4
            and all(isinstance(t, str) and 0 < len(t.strip()) <= 40 for t in topics)):
        problems.append(f"topics must be 2 to 4 names of at most 40 characters, got {topics!r}")
    if out.get("difficulty") not in ("easy", "medium", "hard"):
        problems.append(f"difficulty must be easy, medium or hard, got {out.get('difficulty')!r}")
    return problems


def _labels(text: Any) -> str:
    """'A, C' and 'CA' compare equal: multi-correct answers."""
    return "".join(sorted(re.findall(r"[A-Z0-9]+", str(text).upper())))


def check_solve(out: dict[str, Any], raw: dict[str, Any]) -> list[str]:
    steps, answer = out.get("steps"), out.get("answer") or {}
    problems = []
    if not (isinstance(steps, list) and len(steps) >= 3 and all(isinstance(s, str) and s.strip() for s in steps)):
        problems.append("steps must be at least 3 non-empty sentences")
    labels = [o.get("label") for o in raw.get("options") or []]
    if labels and not answer.get("label"):
        problems.append(f"the answer needs an option label, one of {labels}")
    if not labels and not isinstance(answer.get("value"), int | float):
        problems.append("a numerical question needs answer.value")
    key = raw.get("answer") or {}
    if problems or not key:
        return problems
    if key.get("label") is not None:
        if _labels(answer.get("label")) != _labels(key["label"]):
            problems.append(f"solver answered {answer.get('label')!r}, the official key is {key['label']!r}")
    elif key.get("value") is not None:
        tol = key.get("tolerance") or max(abs(key["value"]) * 0.01, 1e-9)
        if abs(answer["value"] - key["value"]) > tol:
            problems.append(f"solver answered {answer['value']}, the official key is {key['value']}")
    return problems


def intake(raw: dict[str, Any], client_for: Callable[[str, int], ReplayClient], config: BatchConfig, root: Path,
           attempts: int) -> dict[str, Any]:
    """{"status": waiting | ok | needs_review | ready, "record", "issues", "changed"}. ready: nothing to ask."""
    fig = raw.get("figure") or {}
    blind = bool(fig.get("present")) and not fig.get("description")  # the script writer only reads text
    steps = [("tag", TAG_SCHEMA, check_tag, blind or not (raw.get("difficulty") and raw.get("topics"))),
             ("solve", SOLVE_SCHEMA, check_solve, not raw.get("steps"))]
    outputs: dict[str, dict[str, Any]] = {}
    issues: dict[str, list[str]] = {}
    waiting = False
    for step, schema, check, needed in steps:
        if not needed:
            continue
        for attempt in range(attempts):
            try:
                out = _ask(step, schema, raw, client_for(step, attempt), config, root)
                problems = check(out, raw)
            except Waiting:
                waiting = True
                break
            except LLMError as e:
                problems = [str(e)]
            if not problems:
                outputs[step] = out
                issues.pop(step, None)
                break
            issues[step] = problems
    if waiting:
        return {"status": "waiting"}
    if issues:
        return {"status": "needs_review", "issues": [f"{k}: {p}" for k, v in issues.items() for p in v]}

    record = dict(raw)
    if "tag" in outputs:
        if not record.get("topics"):  # topics given with the question stay as they are
            record["topics"] = [t.strip() for t in outputs["tag"]["topics"]]
        if not record.get("difficulty"):  # a human's difficulty wins
            record["difficulty"], record["difficulty_source"] = outputs["tag"]["difficulty"], "tagger"
        fig, desc = record.get("figure"), outputs["tag"].get("figure_description")
        if isinstance(fig, dict) and fig.get("present") and not fig.get("description") and desc:
            record["figure"] = {**fig, "description": desc}
    if "solve" in outputs:
        record["steps"] = [s.strip() for s in outputs["solve"]["steps"]]
        record["formulas"] = outputs["solve"].get("formulas") or []
        if not record.get("answer"):  # no official key: the solver's answer, flagged
            record["answer"] = {k: v for k, v in outputs["solve"]["answer"].items() if v is not None}
            record["notes"] = (record.get("notes", "") + " Answer from the solver; no official key to check.").strip()
    record = {k: record[k] for k in FIELDS if k in record} | {k: v for k, v in record.items() if k not in FIELDS}
    errors = check_record(record, root)
    if errors:
        return {"status": "needs_review", "issues": [f"record: {e}" for e in errors]}
    return {"status": "ok" if outputs else "ready", "record": record, "changed": bool(outputs)}
