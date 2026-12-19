"""Fake LLM client for tests and `--fake` runs. Never touches the network."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from .base import LLMResult, parse_json_text, sha256_text

Response = dict[str, Any] | str


class FakeClient:
    """`responses` is a dict {prompt substring: response} (first match in insertion order wins)
    or a function of the prompt. A str response is parsed as model text, so bad JSON can be tested."""

    def __init__(self, responses: dict[str, Response] | Callable[[str], Response]):
        self.responses = responses
        self.calls: list[dict[str, Any]] = []

    def complete_json(
        self, model: str, prompt: str, schema: dict[str, Any], *, temperature: float, max_tokens: int,
        system: str = "",
        reasoning: dict[str, Any] | None = None,
    ) -> LLMResult:
        self.calls.append({"model": model, "prompt": prompt, "system": system, "temperature": temperature,
                           "max_tokens": max_tokens, "reasoning": reasoning})
        if callable(self.responses):
            resp = self.responses(prompt)
        else:
            resp = next((v for k, v in self.responses.items() if k in prompt), None)
            if resp is None:
                raise KeyError("FakeClient: no response matches the prompt")
        raw = resp if isinstance(resp, str) else json.dumps(resp)
        return LLMResult(parse_json_text(raw), raw, sha256_text(prompt), 0, 0, 0.0)


def fake_script_for(question: dict[str, Any], target_words: int) -> dict[str, Any]:
    """A deterministic script built straight from the record: one beat per step, padded to
    `target_words`. Used by `--fake` runs to exercise the plumbing, not to judge quality."""
    answer = question["answer"]
    beats: list[dict[str, Any]] = [
        _beat("hook", "Let us work through this question together, one idea at a time.", "text_card", None, [])
    ]
    for i, step in enumerate(question["steps"], start=1):
        refs = list(question.get("formulas") or []) if i == 1 else []
        beats.append(_beat("step", step, "equation_build", i, refs))
    closing = f"So the correct option is {answer['label']}." if answer.get("label") else "That is the answer to this question."
    beats.append(_beat("answer", closing, "answer_reveal", None, []))
    filler = "we go back over each step and check the reasoning carefully".split()
    words = sum(len(b["narration"].split()) for b in beats)
    recap = ["To recap,"] + [filler[i % len(filler)] for i in range(max(target_words - words - 2, 0))]
    beats.append(_beat("recap", " ".join(recap) + ".", "text_card", None, []))
    for n, b in enumerate(beats, start=1):
        b["id"] = f"b{n:02d}"
    return {"final_answer": {"label": answer.get("label"), "value": answer.get("value")}, "beats": beats}


def _beat(kind: str, narration: str, visual: str, step_ref: int | None, refs: list[str]) -> dict[str, Any]:
    return {
        "id": "",
        "kind": kind,
        "narration": narration,
        "on_screen": "",
        "visual": visual,
        "step_ref": step_ref,
        "formula_refs": refs,
    }


def fake_plan_for(beats: list[dict[str, Any]]) -> dict[str, Any]:
    """A deterministic scene plan: one text card per beat, answer_reveal for answer beats. Plumbing only."""
    scenes = []
    for n, b in enumerate(beats, start=1):
        if b.get("visual") == "answer_reveal":
            template, params = "answer_reveal", {"options": [], "correct": "-"}
        else:
            # numbered title and two lines, so placeholders pass G2's repeated-title and still-frame rules
            template, params = "text_card", {"title": f"{b['kind'].capitalize()} {n}",
                                             "body": _fit(b.get("on_screen") or "") + f"\nBeat {b['id']}"}
        scenes.append({"id": f"s{n:02d}", "beat_ids": [b["id"]], "template": template, "params": params})
    return {"scenes": scenes}


def _fit(text: str, cpl: int = 42, max_lines: int = 6) -> str:
    """On-screen text cut to what fits a text_card body (never the narration: G2 rejects echoes)."""
    import textwrap
    lines = textwrap.wrap(text, cpl)
    return " ".join(lines[:max_lines]) if len(lines) <= max_lines else " ".join(lines[:max_lines])[:-3].rstrip() + "..."
