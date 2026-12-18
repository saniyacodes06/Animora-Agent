"""Gate G2: scene gate (master document 6.2). Deterministic, never an LLM."""

from __future__ import annotations

import json
import re
import textwrap
from collections import Counter
from typing import Any

from jsonschema import Draft202012Validator

from .. import PACKAGE_DIR
from .script_gate import Issue, echoes

STATIC_MAX_SECONDS = 15  # a one-line text card holds a still frame; longer than this and viewers drift

CATALOGUE: dict[str, Any] = json.loads((PACKAGE_DIR / "schemas" / "scene_catalogue.json").read_text())
TEMPLATES: dict[str, Any] = CATALOGUE["templates"]
PLAN_SCHEMA: dict[str, Any] = json.loads((PACKAGE_DIR / "schemas" / "scene_plan.schema.json").read_text())
_PLAN_VALIDATOR = Draft202012Validator(PLAN_SCHEMA)
_PARAM_VALIDATORS = {name: Draft202012Validator(t["params"]) for name, t in TEMPLATES.items()}


def wrap_lines(text: str, chars_per_line: int) -> list[str]:
    """How text is laid out on screen. The templates wrap with this same function, so the gate's count is exact."""
    return [line for para in text.split("\n") for line in (textwrap.wrap(para, chars_per_line) or [""])]


def _values(node: Any, path: list[str]) -> list[Any]:
    """Values at a catalogue text path like 'forces[].label' or 'rows[][]' (path given pre-split)."""
    if not path:
        return [node]
    head, rest = path[0], path[1:]
    if head == "[]":
        return [v for item in node for v in _values(item, rest)] if isinstance(node, list) else []
    return _values(node[head], rest) if isinstance(node, dict) and head in node else []


def _split_path(path: str) -> list[str]:
    parts: list[str] = []
    for name in path.split("."):
        base = name.replace("[]", "")
        parts += ([base] if base else []) + ["[]"] * name.count("[]")
    return parts


def _in(v: float, lo_hi: list[float]) -> bool:
    return lo_hi[0] <= v <= lo_hi[1]


GEOMETRY_NEEDS = {"surface": ["points"], "circle": ["center", "radius"], "line": ["from", "to"], "arrow": ["from", "to"],
                  "dot": ["at"], "arc": ["center", "radius", "start_deg", "end_deg"], "angle": ["vertex", "from", "to"],
                  "move": ["targets", "by"], "rotate": ["targets", "about", "degrees"]}


def _semantic(template: str, p: dict[str, Any]) -> list[str]:
    """Checks the schema cannot express. Each would otherwise fail or draw wrong in Manim."""
    problems = []
    for key in ("x_range", "y_range"):
        if key in p and not p[key][0] < p[key][1]:
            problems.append(f"{key} must be [min, max] with min < max")
    if problems:
        return problems
    if template == "graph_line":
        for c in p["curves"]:
            if any(not (_in(x, p["x_range"]) and _in(y, p["y_range"])) for x, y in c["points"]):
                problems.append(f"curve {c['label']!r} has points outside x_range or y_range")
            shape = p.get("equal_aspect")  # a true shape (ellipse, circle) is drawn in point order, not as y = f(x)
            if not shape and [x for x, _ in c["points"]] != sorted(x for x, _ in c["points"]):
                problems.append(f"curve {c['label']!r}: points must be in increasing x order")
    elif template == "number_line":
        for m in p.get("marks", []):
            if not _in(m["value"], p["x_range"]):
                problems.append(f"mark {m['label']!r} is outside x_range")
        for iv in p.get("intervals", []):
            if not (iv["from"] < iv["to"] and _in(iv["from"], p["x_range"]) and _in(iv["to"], p["x_range"])):
                problems.append(f"interval {iv['from']}..{iv['to']} must have from < to, inside x_range")
    elif template == "grid_table":
        if any(len(row) != len(p["header"]) for row in p["rows"]):
            problems.append("every row must have as many cells as the header")
    elif template == "equation_build":
        for line in p["lines"]:
            if line.count("{") != line.count("}") or "$" in line:
                problems.append(f"LaTeX line {line!r}: unbalanced braces or a $ sign")
    elif template == "geometry":
        ids: set[str] = set()
        for i, it in enumerate(p["items"]):
            missing = [k for k in GEOMETRY_NEEDS[it["kind"]] if k not in it]
            if missing:
                problems.append(f"items[{i}] ({it['kind']}) needs {', '.join(missing)}")
            if it["kind"] in ("move", "rotate"):
                unknown = [t for t in it.get("targets", []) if t not in ids]
                if unknown:
                    problems.append(f"items[{i}] moves {unknown}: no earlier shape has that id")
            elif "id" in it:
                if it["id"] in ids:
                    problems.append(f"items[{i}]: id {it['id']!r} is used twice")
                ids.add(it["id"])
            if it["kind"] == "angle" and {tuple(it.get("from", ())), tuple(it.get("to", ()))} & {tuple(it.get("vertex", ()))}:
                problems.append(f"items[{i}]: an angle's from and to must differ from its vertex")
    elif template == "answer_reveal":
        if p["options"] and p["correct"] not in {o["label"] for o in p["options"]}:
            problems.append(f"correct {p['correct']!r} is not one of the option labels")
    return problems


def check_scene(scene: dict[str, Any]) -> list[Issue]:
    """Template, parameters and text size for one scene (also used to check render-repair output)."""
    sid, template, params = scene.get("id", "?"), scene.get("template"), scene.get("params")
    if template not in TEMPLATES:
        return [Issue(sid, f"unknown template {template!r}", f"Use one of: {', '.join(TEMPLATES)}")]
    errors = sorted(_PARAM_VALIDATORS[template].iter_errors(params), key=lambda e: list(e.path))
    if errors:
        return [Issue(sid, f"params: {'/'.join(map(str, e.path)) or '(root)'}: {e.message}",
                      f"Follow the {template} parameter schema exactly; no extra keys") for e in errors]
    issues = []
    for path, (cpl, max_lines) in TEMPLATES[template]["text_limits"].items():
        for value in _values(params, _split_path(path)):
            if isinstance(value, str) and len(wrap_lines(value, cpl)) > max_lines:
                issues.append(Issue(sid, f"text too long for {path}: {value[:40]!r}...",
                                    f"Fit in {max_lines} line(s) of {cpl} characters; shorten the text"))
    issues += [Issue(sid, p, "Fix the parameter values") for p in _semantic(template, params)]
    return issues


def check_plan(plan: Any, beat_ids: list[str], *, target_seconds: float, scene_seconds: tuple[float, float],
               sum_tolerance: float, narration: dict[str, str] | None = None) -> list[Issue]:
    """`beat_ids`: the (split) script's beats in order. Durations must already be set by our code.
    `narration`: beat id -> spoken text, for the on-screen echo check."""
    errors = sorted(_PLAN_VALIDATOR.iter_errors(plan), key=lambda e: list(e.path))
    if errors:
        return [Issue("plan", f"schema: {'/'.join(map(str, e.path)) or '(root)'}: {e.message}",
                      "Follow the output schema exactly") for e in errors]
    scenes = plan["scenes"]
    issues: list[Issue] = []

    ids = [s["id"] for s in scenes]
    if ids != [f"s{n:02d}" for n in range(1, len(scenes) + 1)]:
        issues.append(Issue("plan", f"scene ids {ids} are not s01, s02, ... in order", "Number scenes s01, s02, ..."))

    lo, hi = scene_seconds
    for s in scenes:
        issues += check_scene(s)
        d = s.get("duration_hint_seconds", 0)
        if not lo <= d <= hi:
            issues.append(Issue(s["id"], f"scene is {d:.1f} s; allowed {lo} to {hi} s",
                                "Merge a short scene with a neighbour" if d < lo else "Give each beat its own scene"))
        said = " ".join((narration or {}).get(b, "") for b in s["beat_ids"])
        body = s["params"].get("body") if s["template"] == "text_card" and isinstance(s["params"], dict) else None
        if isinstance(body, str) and said and echoes(body, said):
            issues.append(Issue(s["id"], "text_card body repeats the narration word for word",
                                "Show a short label, formula or number (under about 6 words), not the spoken sentence"))
        if isinstance(body, str) and len(wrap_lines(body, TEMPLATES["text_card"]["text_limits"]["body"][0])) <= 1 \
                and s.get("duration_hint_seconds", 0) > STATIC_MAX_SECONDS:
            issues.append(Issue(s["id"], f"a one-line text card held for {s['duration_hint_seconds']:.0f} s "
                                f"(over {STATIC_MAX_SECONDS} s with nothing moving)",
                                "Split the beat, or use an animated template (equation_build, graph_line, ...)"))

    reveals = [s["id"] for s in scenes if s["template"] == "answer_reveal"]
    for sid in reveals[1:]:  # the options are shown once; the answer is highlighted on that same card
        issues.append(Issue(sid, f"a second answer_reveal scene (first is {reveals[0]}): options would show twice",
                            "Use one answer_reveal scene; put the options beat and the answer beat in it"))

    titles = [s["params"].get("title") if isinstance(s["params"], dict) else None for s in scenes]
    for prev, s, title in zip(scenes, scenes[1:], titles[1:], strict=False):
        if title and title == (prev["params"].get("title") if isinstance(prev["params"], dict) else None):
            issues.append(Issue(s["id"], f"same title as the scene before it ({title!r})",
                                "Merge the two scenes, or give this one its own title"))

    used = [b for s in scenes for b in s["beat_ids"]]
    if used != beat_ids:
        counts = Counter(used)
        missing = [b for b in beat_ids if b not in counts]
        twice = sorted(b for b, n in counts.items() if n > 1)
        unknown = sorted(set(counts) - set(beat_ids))
        problem = "; ".join(x for x in (
            f"missing beats {missing}" if missing else "", f"beats in more than one scene {twice}" if twice else "",
            f"unknown beats {unknown}" if unknown else "") if x) or "beats are out of order"
        issues.append(Issue("plan", problem, "Cover every beat exactly once, in script order"))

    total = sum(s.get("duration_hint_seconds", 0) for s in scenes)
    if abs(total - target_seconds) > sum_tolerance * target_seconds:
        issues.append(Issue("plan", f"scenes sum to {total:.1f} s; target {target_seconds} s +/- "
                                    f"{sum_tolerance:.0%}", "The script length is off; re-run the script stage"))
    return issues
