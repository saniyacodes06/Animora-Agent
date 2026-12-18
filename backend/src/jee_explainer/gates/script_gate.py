"""Gate G1: deterministic checks on script.json (master document 6.1). No LLM."""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from typing import Any

from jsonschema import Draft202012Validator

from .. import PACKAGE_DIR

SCRIPT_SCHEMA: dict[str, Any] = json.loads((PACKAGE_DIR / "schemas" / "script.schema.json").read_text())
_VALIDATOR = Draft202012Validator(SCRIPT_SCHEMA)
_BEAT = SCRIPT_SCHEMA["$defs"]["beat"]["properties"]
KINDS: list[str] = _BEAT["kind"]["enum"]
VISUALS: list[str] = _BEAT["visual"]["enum"]

FORBIDDEN = [
    (re.compile(r"http", re.I), "a link (http)"),
    (re.compile(r"www\.", re.I), "a link (www.)"),
    (re.compile(r"@"), "an email or handle (@)"),
    (re.compile(r"\d{7,}"), "a run of 7 or more digits (phone number?)"),
    (re.compile(r"<topic>", re.I), "leaked prompt text (<topic>)"),
    (re.compile(r"as an AI model", re.I), "leaked model text (as an AI model)"),
]
_NUMBER = re.compile(r"\d+(?:\.\d+)?")
_WORD = re.compile(r"[a-z0-9]+")
ECHO_WORDS = 6  # on-screen text sharing this many words in a row with the narration is reading the script
ON_SCREEN_MAX_WORDS = 6


def echoes(text: str, narration: str, n: int = ECHO_WORDS) -> bool:
    """True when `text` repeats a run of n words from `narration`: the screen should add, not subtitle."""
    said = " " + " ".join(_WORD.findall(narration.lower())) + " "
    words = _WORD.findall(text.lower())
    return any(f" {' '.join(words[i:i + n])} " in said for i in range(len(words) - n + 1))
_THOUSANDS = re.compile(r"(?<=\d),(?=\d{3}\b)")


@dataclass
class Issue:
    target: str  # beat id, "final_answer" or "script"
    problem: str
    fix_hint: str


def count_words(text: str) -> int:
    return len(text.split())


def word_range(target_seconds: float, wps_min: float, wps_max: float, tolerance: float) -> tuple[int, int]:
    """Target words = target seconds x midpoint words-per-second; allowed band is +/- tolerance."""
    target = target_seconds * (wps_min + wps_max) / 2
    return round(target * (1 - tolerance)), round(target * (1 + tolerance))


def numbers_in(text: str) -> set[float]:
    return {float(n) for n in _NUMBER.findall(_THOUSANDS.sub("", text))}


_SAME_NOTATION = str.maketrans({"²": "^2", "³": "^3", "⁴": "^4", "−": "-", "–": "-", "×": "*", "·": "*",
                                "÷": "/", "√": "sqrt"})


def _norm(s: str) -> str:
    """Formula text compared without spaces and with one spelling of powers, minus and times."""
    return re.sub(r"\s+", "", s.translate(_SAME_NOTATION))


def one_step(base: set[float]) -> set[float]:
    """`base` plus every result of one operation (+, -, x, /, square root) on its numbers: explaining a
    step may say "16 plus 20 is 36" when only 16 and 20 are written in the record."""
    out = set(base)
    for a in base:
        out.add(round(math.sqrt(a), 6))
        for b in base:
            out |= {round(a + b, 6), round(abs(a - b), 6), round(a * b, 6)}
            if b:
                out.add(round(a / b, 6))
    return out


def supported(n: float, allowed: set[float]) -> bool:
    """A spoken number may be rounded (root 20 said as 4.47): within 0.01, or 0.1 percent."""
    return any(abs(n - a) <= max(0.01, 0.001 * abs(a)) for a in allowed)


def check_script(
    script: dict[str, Any],
    question: dict[str, Any],
    *,
    wps: tuple[float, float] = (2.3, 2.6),
    tolerance: float = 0.08,
) -> list[Issue]:
    """Run every G1 check. Empty list means pass."""
    schema_issues = _schema_issues(script)
    if schema_issues:  # the other checks need a well-formed script
        return schema_issues
    beats: list[dict[str, Any]] = script["beats"]
    issues: list[Issue] = []

    # 1. Answer check.
    answer, final = question["answer"], script["final_answer"]
    if answer.get("label") is not None:
        got = final.get("label")
        if not isinstance(got, str) or got.strip().upper() != answer["label"].strip().upper():
            issues.append(Issue("final_answer", f"final_answer.label is {got!r}, record answer is "
                                f"{answer['label']!r}", f"Set final_answer.label to {answer['label']!r}"))
    else:
        want, got, tol = answer["value"], final.get("value"), answer.get("tolerance", 0.01)
        ok = isinstance(got, int | float) and (abs(got - want) <= tol * abs(want) if want else abs(got) <= tol)
        if not ok:
            issues.append(Issue("final_answer", f"final_answer.value is {got!r}, record answer is {want!r} "
                                f"(relative tolerance {tol})", f"Set final_answer.value to {want!r}"))

    # 2. Step coverage, in order.
    steps: list[str] = question["steps"]
    refs = [(b["id"], b["step_ref"]) for b in beats if b["step_ref"] is not None]
    prev = 0
    for bid, ref in refs:
        if ref > len(steps):
            issues.append(Issue(bid, f"step_ref {ref} is not a step of the record (1..{len(steps)})",
                                "Refer only to existing steps; do not add new steps"))
        elif ref < prev:
            issues.append(Issue(bid, f"step_ref {ref} comes after step {prev}; steps must be in order",
                                "Narrate the steps in the record's order"))
        prev = max(prev, ref)
    for k in sorted(set(range(1, len(steps) + 1)) - {r for _, r in refs}):
        issues.append(Issue("script", f"step {k} is not covered by any beat",
                            f"Give a beat step_ref {k} that narrates: {steps[k - 1][:120]}"))

    # 3. Formula coverage (whitespace-normalised).
    for formula in question.get("formulas") or []:
        f = _norm(formula)
        if not any(f in {_norm(r) for r in b["formula_refs"]} or f in _norm(b["narration"])
                   or f in _norm(b["on_screen"]) for b in beats):
            issues.append(Issue("script", f"formula {formula!r} is not used in any beat",
                                f"Add {formula!r} to formula_refs of the beat that uses it"))

    # 4. Word count.
    low, high = word_range(script.get("target_seconds", 180), *wps, tolerance)
    total = sum(count_words(b["narration"]) for b in beats)
    if not low <= total <= high:
        issues.append(Issue("script", f"narration has {total} words; allowed {low} to {high}",
                            "Lengthen or shorten the narration of existing beats, keeping the same steps"))

    allowed_numbers = one_step(numbers_in(" ".join([question["text"], *steps,
                                                    *(o["text"] for o in question.get("options") or [])])))
    allowed_numbers |= {float(i) for i in range(1, 11)}
    for b in beats:
        bid = b["id"]
        # 5. Enum checks.
        if b["kind"] not in KINDS:
            issues.append(Issue(bid, f"kind {b['kind']!r} is not allowed", f"Use one of {KINDS}"))
        if b["visual"] not in VISUALS:
            issues.append(Issue(bid, f"visual {b['visual']!r} is not allowed", f"Use one of {VISUALS}"))
        # 6. Forbidden content.
        text = f"{b['narration']}\n{b['on_screen']}"
        for pattern, what in FORBIDDEN:
            if pattern.search(text):
                issues.append(Issue(bid, f"contains {what}", "Remove it; plain spoken English only"))
        # 6b. On-screen text is a short label, not the narration.
        if count_words(b["on_screen"]) > ON_SCREEN_MAX_WORDS:
            issues.append(Issue(bid, f"on_screen has {count_words(b['on_screen'])} words; at most "
                                f"{ON_SCREEN_MAX_WORDS}", "Use a short label, formula or number"))
        elif echoes(b["on_screen"], b["narration"]):
            issues.append(Issue(bid, "on_screen repeats the narration", "Show what is not said: a label or formula"))
        # 7. Unsupported numbers.
        extra = sorted(n for n in numbers_in(b["narration"]) if not supported(n, allowed_numbers))
        if extra:
            shown = ", ".join(f"{n:g}" for n in extra)
            issues.append(Issue(bid, f"numbers not in the question, options or steps, nor one operation on "
                                     f"them: {shown}",
                                "Use numbers from the question, options or steps, or one +, -, x, / or square "
                                "root of them"))

    # 8. Beat ids unique and ordered b01, b02, ...
    ids = [b["id"] for b in beats]
    expected = [f"b{i:02d}" for i in range(1, len(beats) + 1)]
    if ids != expected:
        issues.append(Issue("script", f"beat ids are {ids}; expected {expected}",
                            "Number beats b01, b02, ... in order with no gaps or repeats"))
    return issues


def _schema_issues(script: Any) -> list[Issue]:
    issues = []
    for e in _VALIDATOR.iter_errors(script):
        if e.validator == "enum":
            continue  # reported by check 5 with a clearer message
        path = list(e.absolute_path)
        target = "script"
        if path[:1] == ["final_answer"]:
            target = "final_answer"
        elif len(path) >= 2 and path[0] == "beats":
            beat = script["beats"][path[1]]
            target = beat.get("id") if isinstance(beat, dict) and isinstance(beat.get("id"), str) else target
        where = "/".join(map(str, path)) or "(script)"
        issues.append(Issue(target, f"schema: {where}: {e.message}", "Follow script.schema.json"))
    return issues
