"""Stage 3: scene plan agent and its one-round repair (master document 5.4). Also the beat splitter."""

from __future__ import annotations

import copy
import json
import math
import re
import string
from dataclasses import asdict
from typing import Any

from ..gates.scene_gate import PLAN_SCHEMA, TEMPLATES
from ..gates.script_gate import Issue, count_words
from ..llm.base import LLMClient
from ..load import Question
from ..route import RouteDecision
from .script import Settings, StageCall, _call, fill, load_prompt

PLAN_PROMPT = load_prompt("scene_plan_v2.txt")
PLAN_REPAIR_PROMPT = load_prompt("scene_plan_repair_v1.txt")
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


def _even_chunks(words: list[str], n: int) -> list[str]:
    size = math.ceil(len(words) / n)
    return [" ".join(words[i:i + size]) for i in range(0, len(words), size)]


def split_narration(text: str, max_words: int) -> list[str]:
    """Cut text into the fewest parts of at most `max_words`, at sentence ends where possible, sizes balanced."""
    words = text.split()
    if len(words) <= max_words:
        return [text]
    n = math.ceil(len(words) / max_words)
    goal = len(words) / n
    parts: list[list[str]] = [[]]
    done = 0
    for sentence in _SENTENCE_END.split(text.strip()):
        if parts[-1] and done >= goal * len(parts) and len(parts) < n:
            parts.append([])
        parts[-1] += sentence.split()
        done += len(sentence.split())
    out: list[str] = []
    for p in parts:  # a sentence longer than the limit is cut between words
        out += _even_chunks(p, math.ceil(len(p) / max_words))
    return out


def split_beats(beats: list[dict[str, Any]], max_words: int) -> list[dict[str, Any]]:
    """Beats over the G2 scene limit become b03a, b03b, ... Narration words are kept exactly."""
    out = []
    for beat in beats:
        parts = split_narration(beat["narration"], max_words)
        if len(parts) == 1:
            out.append(beat)
            continue
        for letter, text in zip(string.ascii_lowercase, parts, strict=False):
            out.append({**beat, "id": beat["id"] + letter, "narration": text, "word_count": count_words(text),
                        "split_from": beat["id"]})
    return out


def max_beat_words(settings: Settings) -> int:
    return math.floor(settings.scene_seconds[1] * settings.mid_wps)


def answer_params(question: Question) -> dict[str, Any]:
    """answer_reveal content comes from the record, never from the model."""
    answer = question["answer"]
    correct = answer["label"] if answer.get("label") else f"{answer['value']}"
    options = [{"label": o["label"], "text": o["text"]} for o in question.get("options") or []]
    return {"options": options, "correct": correct}


def finalize_scene(scene: dict[str, Any], question: Question, words: dict[str, int], settings: Settings) -> dict:
    """Set what our code owns: duration (from words until Phase 3 has audio) and answer content."""
    scene = copy.deepcopy(scene)
    if not isinstance(scene, dict):
        return scene
    ids = scene.get("beat_ids") if isinstance(scene.get("beat_ids"), list) else []
    scene["duration_hint_seconds"] = round(sum(words.get(b, 0) for b in ids) / settings.mid_wps, 2)
    scene["beat_starts"] = [round(sum(words.get(b, 0) for b in ids[:i]) / settings.mid_wps, 2) for i in range(len(ids))]
    if scene.get("template") == "answer_reveal" and isinstance(scene.get("params"), dict):
        scene["params"].update(answer_params(question))
    return scene


def finalize_plan(plan: dict[str, Any], question: Question, beats: list[dict[str, Any]],
                  settings: Settings) -> dict[str, Any]:
    words = {b["id"]: b["word_count"] for b in beats}
    plan = {**copy.deepcopy(plan), "question_id": question["id"]}
    if isinstance(plan.get("scenes"), list):
        plan["scenes"] = [finalize_scene(s, question, words, settings) for s in plan["scenes"]]
    return plan


def _catalogue_text() -> str:
    return json.dumps({name: {"use_for": t["use_for"], "params_schema": t["params"],
                              "text_limits_[chars_per_line,max_lines]": t["text_limits"]}
                       for name, t in TEMPLATES.items()}, indent=1, ensure_ascii=False)


def _common(question: Question, beats: list[dict[str, Any]], settings: Settings) -> dict[str, Any]:
    shown = [{k: b.get(k) for k in ("id", "kind", "narration", "on_screen", "visual", "formula_refs")}
             | {"seconds": round(b["word_count"] / settings.mid_wps, 1)} for b in beats]
    return {
        "question": question["text"],
        "beats": json.dumps(shown, indent=1, ensure_ascii=False),
        "catalogue": _catalogue_text(),
        "min_seconds": settings.scene_seconds[0],
        "max_seconds": settings.scene_seconds[1],
    }


def write_plan(question: Question, beats: list[dict[str, Any]], decision: RouteDecision, client: LLMClient,
               settings: Settings) -> tuple[dict[str, Any], StageCall]:
    text = fill(PLAN_PROMPT.text, **_common(question, beats, settings), schema=json.dumps(PLAN_SCHEMA, indent=1))
    call = _call("scene_plan", PLAN_PROMPT, text, PLAN_SCHEMA, decision, client, settings, "scene_plan")
    return finalize_plan(call.result.parsed, question, beats, settings), call


def merge_plan_repair(plan: dict[str, Any], repair: dict[str, Any], issues: list[Issue]) -> dict[str, Any]:
    """A plan-level issue takes the repaired scene list whole; otherwise only flagged scenes are replaced by id."""
    new = [s for s in repair.get("scenes") or [] if isinstance(s, dict)]
    if any(i.target == "plan" for i in issues):
        return {**copy.deepcopy(plan), "scenes": new} if new else copy.deepcopy(plan)
    targets = {i.target for i in issues}
    by_id = {s.get("id"): s for s in new}
    return {**copy.deepcopy(plan), "scenes": [by_id.get(s["id"], s) if s["id"] in targets else s
                                              for s in plan["scenes"]]}


def repair_plan(plan: dict[str, Any], issues: list[Issue], question: Question, beats: list[dict[str, Any]],
                decision: RouteDecision, client: LLMClient, settings: Settings) -> tuple[dict[str, Any], StageCall]:
    text = fill(PLAN_REPAIR_PROMPT.text, **_common(question, beats, settings),
                plan=json.dumps(plan, indent=1, ensure_ascii=False),
                issues=json.dumps([asdict(i) for i in issues], indent=1, ensure_ascii=False),
                schema=json.dumps(PLAN_SCHEMA, indent=1))
    call = _call("scene_plan_repair", PLAN_REPAIR_PROMPT, text, PLAN_SCHEMA, decision, client, settings,
                 "scene_plan")
    merged = merge_plan_repair(plan, call.result.parsed, issues)
    return finalize_plan(merged, question, beats, settings), call
