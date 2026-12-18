"""Prompt pilot (LLM plan 03, 3.3): the same questions with each prompt set, several fresh runs each,
script then scene plan, and a table to decide which set to keep."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

from .load import Question
from .runs import Project, _read, plan_question, run_question


def pilot_run(project: Project, question: Question, prompts: str, fake: bool = False) -> dict[str, Any]:
    """One fresh run (no LLM cache) with prompt set `prompts`: script + G1, then scene plan + G2 if G1 passed."""
    p = replace(project, prompts=prompts, llm_cache=False)
    s = run_question(p, question, fake=fake)
    if s["status"] == "ok":
        s = plan_question(p, question, run_id=s["run_id"], fake=fake)
    run_dir = project.runs_dir / question["id"] / s["run_id"]
    gates = _read(run_dir / "gates.json") or {}
    script = _read(run_dir / "script_repair.json") or _read(run_dir / "script.json") or {}
    words = sum(len(b.get("narration", "").split()) for b in script.get("beats") or [] if isinstance(b, dict))
    settings = p.settings()
    stages = s.get("stages") or []
    first = {g: (gates.get(g) or {}).get("before") == [] if g in gates else None for g in ("G1", "G2")}
    return {"question": question["id"], "prompts": prompts, "run_id": s["run_id"], "status": s["status"],
            "g1_first_pass": first["G1"], "g2_first_pass": first["G2"],
            "repairs": sum(r["calls"] for r in stages if r["name"].endswith("_repair")),
            "words": words, "narration_seconds_est": round(words / settings.mid_wps),
            "cost_usd": round(s.get("total_cost_usd", 0.0), 5), "cost_inr": round(s.get("total_cost_inr", 0.0), 2),
            "cached_tokens": sum(r.get("cached_tokens", 0) for r in stages),
            "seconds": round(sum(r["seconds"] for r in stages), 1)}


def _rate(rows: list[dict[str, Any]], key: str) -> float:
    return sum(bool(r[key]) for r in rows) / len(rows) if rows else 0.0


def pilot_report(rows: list[dict[str, Any]], baseline: str = "v2", candidate: str = "v3") -> str:
    cols = ["question", "prompts", "run_id", "status", "g1_first_pass", "g2_first_pass", "repairs", "words",
            "narration_seconds_est", "cost_inr", "cached_tokens", "seconds"]
    lines = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    lines += ["| " + " | ".join(str(r[c]) for c in cols) + " |" for r in rows]
    out = ["# Prompt pilot", "", *lines, "", "| prompts | runs | G1 first-try | G2 first-try | repairs/run | ok | "
           "cost INR/run |", "|---|---|---|---|---|---|---|"]
    agg = {}
    for v in sorted({r["prompts"] for r in rows}):
        rs = [r for r in rows if r["prompts"] == v]
        agg[v] = {"first": (_rate(rs, "g1_first_pass") + _rate(rs, "g2_first_pass")) / 2,
                  "repairs": sum(r["repairs"] for r in rs) / len(rs)}
        out.append(f"| {v} | {len(rs)} | {_rate(rs, 'g1_first_pass'):.0%} | {_rate(rs, 'g2_first_pass'):.0%} | "
                   f"{agg[v]['repairs']:.2f} | {sum(r['status'] == 'ok' for r in rs)} | "
                   f"{sum(r['cost_inr'] for r in rs) / len(rs):.2f} |")
    if baseline in agg and candidate in agg:
        b, c = agg[baseline], agg[candidate]
        keep = c["first"] >= b["first"] and c["repairs"] < b["repairs"]
        out += ["", f"Decision rule: adopt {candidate} if its first-try pass rate is at least {baseline}'s and it "
                f"needs fewer repairs. Result: {'adopt ' + candidate if keep else 'keep ' + baseline}."]
    return "\n".join(out) + "\n"


def write_pilot(runs_dir: Path, rows: list[dict[str, Any]]) -> Path:
    runs_dir.mkdir(parents=True, exist_ok=True)
    (runs_dir / "pilot.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")
    out = runs_dir / "pilot_summary.md"
    out.write_text(pilot_report(rows), encoding="utf-8")
    return out
