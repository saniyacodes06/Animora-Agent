"""Run folder writer and the Phase 1 pipeline: load -> route -> script -> G1 -> (repair -> G1)."""

from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from .gates.script_gate import Issue, check_script
from .llm.base import LLMClient
from .llm.cache import CachedClient, LLMCache, atomic_write_text
from .llm.cost import usd_to_inr
from .llm.fake import FakeClient, fake_script_for
from .llm.openrouter import OpenRouterClient
from .load import Question, load_set
from .route import RouteDecision, price_table, route
from .stages.script import Settings, StageCall, repair_script, write_script

log = logging.getLogger(__name__)
SAFE_ID = re.compile(r"^[A-Za-z0-9_-]+$")


@dataclass(frozen=True)
class Project:
    """Where config, data and runs live."""

    root: Path
    data_dir: Path

    @classmethod
    def at(cls, root: Path, data_dir: Path | None = None) -> Project:
        return cls(Path(root), Path(data_dir) if data_dir else Path(root) / "data" / "questions")

    @property
    def models_file(self) -> Path:
        return self.root / "config" / "models.yaml"

    @property
    def runs_dir(self) -> Path:
        return self.root / "runs"

    def settings(self) -> Settings:
        return Settings.from_yaml(self.root / "config" / "pipeline.yaml")

    def questions(self) -> list[Question]:
        return load_set(self.data_dir, self.root)

    def route(self, question: Question) -> RouteDecision:
        return route(question, self.models_file)


def make_client(project: Project, question: Question, settings: Settings, fake: bool) -> LLMClient:
    if fake:  # not cached: fake output must never be served to a real run
        target = round(settings.target_seconds * sum(settings.wps) / 2)
        return FakeClient(lambda _prompt: fake_script_for(question, target))
    real = OpenRouterClient(price_table(project.models_file), timeout=settings.timeout_seconds,
                            retries=settings.retries)
    return CachedClient(real, LLMCache(project.runs_dir / "_cache" / "llm"))


def write_json(path: Path, data: Any) -> None:
    atomic_write_text(path, json.dumps(data, indent=2, ensure_ascii=False))


def create_run(project: Project, question: Question, decision: RouteDecision, settings: Settings,
               fake: bool = False) -> Path:
    """Make a new run folder (never reuses an old one) with input.json and a 'running' summary."""
    stamp = datetime.now().strftime("%Y%m%dT%H%M%S")
    base = project.runs_dir / question["id"]
    base.mkdir(parents=True, exist_ok=True)
    n = 1
    while True:
        run_id = f"{stamp}_{decision.config_name}" + (f"_{n}" if n > 1 else "")
        try:
            (base / run_id).mkdir()
            break
        except FileExistsError:
            n += 1  # two runs in the same second
    run_dir = base / run_id
    write_json(run_dir / "input.json", {"question": question, "route": asdict(decision),
                                        "settings": asdict(settings), "fake": fake})
    write_json(run_dir / "run_summary.json", {"run_id": run_id, "question_id": question["id"],
                                              "config": decision.config_name, "status": "running",
                                              "fake": fake})
    return run_dir


def execute_run(run_dir: Path, question: Question, decision: RouteDecision, client: LLMClient,
                settings: Settings, fake: bool = False) -> dict[str, Any]:
    t0 = time.monotonic()
    calls: list[StageCall] = []
    gates: dict[str, Any] = {"G1": {"before": None, "after": None}}
    final_answer: Any = None

    def record(call: StageCall, issues: list[Issue]) -> None:
        calls.append(call)
        r = call.result
        write_json(run_dir / "logs" / "llm" / f"{len(calls):02d}_{call.stage}.json", {
            "stage": call.stage, "model": call.model, "prompt_name": call.prompt.name,
            "prompt_version": call.prompt.version, "prompt_hash": r.prompt_hash, "cache_hit": r.cache_hit,
            "request": {"prompt": call.prompt_text, "temperature": settings.temperature,
                        "max_tokens": settings.max_tokens},
            "response": {"raw": r.raw, "parsed": r.parsed},
            "usage": {"tokens_in": r.tokens_in, "tokens_out": r.tokens_out, "cost_usd": r.cost_usd},
            "seconds": round(call.seconds, 3),
        })
        log.info("llm %s %s model=%s in=%d out=%d cost_usd=%.6f cache_hit=%s", question["id"], call.stage,
                 call.model, r.tokens_in, r.tokens_out, r.cost_usd, r.cache_hit)
        log.info("gate G1 %s after %s: %s", question["id"], call.stage,
                 "pass" if not issues else f"fail ({len(issues)} issues)")

    try:
        script, call = write_script(question, decision, client, settings)
        write_json(run_dir / "script.json", script)
        issues = check_script(script, question, wps=settings.wps, tolerance=settings.tolerance)
        gates["G1"]["before"] = [asdict(i) for i in issues]
        record(call, issues)
        if issues:  # one repair round only
            script, call = repair_script(script, issues, question, decision, client, settings)
            write_json(run_dir / "script_repair.json", script)
            issues = check_script(script, question, wps=settings.wps, tolerance=settings.tolerance)
            gates["G1"]["after"] = [asdict(i) for i in issues]
            record(call, issues)
        final_answer = script.get("final_answer")
        status = "ok" if not issues else "needs_review"
        final_issues = [asdict(i) for i in issues]
    except Exception as e:  # hard error: the run is 'failed', earlier outputs stay on disk
        log.exception("run %s failed", run_dir.name)
        status = "failed"
        final_issues = [{"target": "run", "problem": f"{type(e).__name__}: {e}",
                         "fix_hint": "See the logs; fix the cause and start a new run"}]
    write_json(run_dir / "gates.json", gates)

    stages = []
    for c in calls:
        r = c.result
        stages.append({"name": c.stage, "model": c.model, "calls": 1, "tokens_in": r.tokens_in,
                       "tokens_out": r.tokens_out, "cost_usd": r.cost_usd,
                       "cost_inr": usd_to_inr(r.cost_usd, decision.rate_inr_per_usd),
                       "seconds": round(c.seconds, 3), "cache_hits": int(r.cache_hit)})
    total_usd = sum(s["cost_usd"] for s in stages)
    summary = {
        "run_id": run_dir.name,
        "question_id": question["id"],
        "config": decision.config_name,
        "status": status,
        "fake": fake,
        "models_verified": decision.verified,
        "models": decision.models,
        "prompts": [{"name": c.prompt.name, "version": c.prompt.version} for c in calls],
        "stages": stages,
        "total_calls": len(calls),
        "total_cost_usd": total_usd,
        "total_cost_inr": usd_to_inr(total_usd, decision.rate_inr_per_usd),
        "total_seconds": round(time.monotonic() - t0, 3),
        "final_answer": final_answer,
        "issues": final_issues,
    }
    write_json(run_dir / "run_summary.json", summary)
    return summary


def run_question(project: Project, question: Question, *, fake: bool = False) -> dict[str, Any]:
    settings = project.settings()
    decision = project.route(question)
    client = make_client(project, question, settings, fake)
    run_dir = create_run(project, question, decision, settings, fake)
    return execute_run(run_dir, question, decision, client, settings, fake)


def _read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def list_runs(runs_dir: Path) -> list[dict[str, Any]]:
    """Every run summary, newest first (run ids start with a timestamp)."""
    rows = []
    for path in runs_dir.glob("*/*/run_summary.json"):
        if path.parts[-3].startswith("_"):
            continue
        try:
            rows.append(_read(path))
        except json.JSONDecodeError:
            log.warning("unreadable run summary %s", path)
    return sorted(rows, key=lambda s: s["run_id"], reverse=True)


def read_run(runs_dir: Path, question_id: str, run_id: str) -> dict[str, Any] | None:
    if not (SAFE_ID.match(question_id) and SAFE_ID.match(run_id)):
        return None
    run_dir = runs_dir / question_id / run_id
    summary = _read(run_dir / "run_summary.json")
    if summary is None:
        return None
    original, repaired = _read(run_dir / "script.json"), _read(run_dir / "script_repair.json")
    return {"summary": summary, "script": repaired or original,
            "original_script": original if repaired else None, "gates": _read(run_dir / "gates.json")}


def summary_table(summaries: list[dict[str, Any]]) -> str:
    lines = ["| id | config | status | calls | cost USD | cost INR | seconds | G1 issues left |",
             "|---|---|---|---|---|---|---|---|"]
    for s in summaries:
        lines.append(f"| {s['question_id']} | {s['config']} | {s['status']} | {s['total_calls']} | "
                     f"{s['total_cost_usd']:.6f} | {s['total_cost_inr']:.4f} | {s['total_seconds']:.1f} | "
                     f"{len(s['issues'])} |")
    usd = sum(s["total_cost_usd"] for s in summaries)
    inr = sum(s["total_cost_inr"] for s in summaries)
    lines.append(f"| **total** | | | {sum(s['total_calls'] for s in summaries)} | {usd:.6f} | {inr:.4f} | "
                 f"{sum(s['total_seconds'] for s in summaries):.1f} | |")
    return "\n".join(lines) + "\n"
