"""Rounds: run every question as far as the stored answers go, send what is missing as one batch, repeat.

Job folder runs/_batch/<job>/:
  answers/<key>.json     every model answer (the store; makes a job resumable and re-runs free)
  batches.json           batch ids sent, with their keys (a restarted job waits on a batch instead of resending)
  round_NN.jsonl         the requests of each round, exactly as sent
  intake/<id>.json       tag + solve result per question
  scratch/               throwaway runs of the in-between rounds
  report.md              status and cost per question
Finished runs move to runs/<id>/<run_id>/ like any other run, so `make <id>` renders them.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx

from .. import load_env
from ..llm.base import LLMError
from ..llm.cost import usd_to_inr
from ..llm.openrouter import OpenRouterClient
from ..route import price_table
from ..runs import Project, create_run, execute_run, execute_scene_plan, write_json
from .batch_api import BatchAPI
from .intake import intake
from .replay import BatchConfig, ReplayClient, Store, record_from_live, record_from_result

log = logging.getLogger(__name__)


def load_raw(project: Project, qid: str) -> tuple[dict[str, Any], bool]:
    """(record, from_inbox). data/inbox/<id>.json is a new question; else the finished data/questions/<id>.json."""
    for folder, new in ((project.root / "data" / "inbox", True), (project.data_dir, False)):
        path = folder / f"{qid}.json"
        if path.is_file():
            return json.loads(path.read_text(encoding="utf-8")), new
    raise FileNotFoundError(f"{qid}: not in data/inbox/ or {project.data_dir}")


def inbox_ids(project: Project) -> list[str]:
    return sorted(p.stem for p in (project.root / "data" / "inbox").glob("*.json"))


@contextmanager
def _quiet():
    """In-between rounds end every waiting stage with an exception; the run modules would log each one."""
    loggers = [logging.getLogger(n) for n in ("jee_explainer.runs",)]
    old = [lg.disabled for lg in loggers]
    for lg in loggers:
        lg.disabled = True
    try:
        yield
    finally:
        for lg, o in zip(loggers, old, strict=True):
            lg.disabled = o


def advance(project: Project, raw: dict[str, Any], job_dir: Path, store: Store, config: BatchConfig,
            attempts: int) -> dict[str, Any]:
    """Take one question as far as the store allows. Returns its state; state["pending"] holds new calls."""
    pending: dict[str, dict[str, Any]] = {}
    clients: list[ReplayClient] = []

    def client_for(step: str, attempt: int) -> ReplayClient:
        clients.append(ReplayClient(store, config, pending, salt=f"{raw['id']}:{step}:{attempt}"))
        return clients[-1]

    def state(status: str, **extra: Any) -> dict[str, Any]:
        cost = sum(u["cost_usd"] for c in clients for u in c.used)
        return {"id": raw["id"], "status": status, "pending": pending, "cost_usd": cost,
                "calls": sum(len(c.used) for c in clients), **extra}

    got = intake(raw, client_for, config, project.root, attempts)
    if got["status"] in ("waiting", "needs_review"):
        return state(got["status"], step="intake", issues=got.get("issues", []))
    record = got["record"]
    write_json(job_dir / "intake" / f"{raw['id']}.json", got)

    settings, decision = project.settings(record), project.route(record)
    scratch = replace(project, runs_root=job_dir / "scratch")
    shutil.rmtree(scratch.runs_dir / raw["id"], ignore_errors=True)
    extra = {"record": record, "record_changed": got["changed"], "config": decision.config_name}
    run_dir, summary = None, {}
    for attempt in range(attempts):
        run_dir = create_run(scratch, record, decision, settings)
        summary = execute_run(run_dir, record, decision, client_for("script", attempt), settings)
        if pending:
            return state("waiting", step="script", **extra)
        if summary["status"] == "ok":
            break
    else:
        return state("needs_review", step="script", run_dir=run_dir, issues=_problems(summary), **extra)
    for attempt in range(attempts):
        summary = execute_scene_plan(run_dir, record, decision, client_for("plan", attempt), settings)
        if pending:
            return state("waiting", step="scene_plan", **extra)
        if summary["status"] == "ok":
            return state("ok", step="done", run_dir=run_dir, **extra)
    return state("needs_review", step="scene_plan", run_dir=run_dir, issues=_problems(summary), **extra)


def _problems(summary: dict[str, Any]) -> list[str]:
    return [str(i.get("problem", "")).splitlines()[0][:200] for i in summary.get("issues") or []]


def estimate(pending: dict[str, dict[str, Any]], config: BatchConfig) -> tuple[float, dict[str, int]]:
    """Rough USD for one round: input from the text length (4 characters a token, 1600 a picture), output from
    what such calls used in our runs."""
    usd, per_stage = 0.0, {}
    for p in pending.values():
        body = p["params"]
        chars = sum(len(b.get("text", "")) for m in body["messages"] for b in m["content"])
        chars += sum(len(b["text"]) for b in body.get("system", []))
        pictures = sum(b["type"] == "image" for m in body["messages"] for b in m["content"])
        out = config.raw.get("typical_output_tokens", {}).get(p["stage"], body["max_tokens"] // 2)
        usd += config.cost_usd(p["model"], {"input_tokens": chars // 4 + 1600 * pictures, "output_tokens": out})
        per_stage[p["stage"]] = per_stage.get(p["stage"], 0) + 1
    return usd, per_stage


def run_job(project: Project, ids: list[str], *, job: str | None = None, attempts: int | None = None,
            dry_run: bool = False, transport: httpx.BaseTransport | None = None,
            sleep: Callable[[float], None] = time.sleep, say: Callable[[str], None] = print,
            live: bool = False, max_usd: float | None = None, workers: int = 4,
            live_client: Any = None, on_stage: Callable[[list[str]], None] | None = None) -> dict[str, Any]:
    """live: each round's calls go to OpenRouter at once (full price, minutes) instead of one Anthropic batch.
    max_usd: stop before a round that would take the job's spend past it (live only; spend is OpenRouter's).
    live_client: answers instead of OpenRouter (tests, the site's demo mode), so the lock and key do not matter.
    on_stage: told which steps each round is about to run."""
    config = BatchConfig.load(project.root)
    attempts = attempts or int(config.raw.get("attempts", 2))
    job_dir = project.runs_dir / "_batch" / (job or datetime.now().strftime("%Y%m%dT%H%M%S"))
    store = Store(job_dir / "answers")
    raws = {qid: load_raw(project, qid)[0] for qid in ids}
    api_conf = config.raw["api"]
    api: BatchAPI | None = None
    say(f"job {job_dir.name}: {len(ids)} question(s)")

    for n in range(1, 50):  # each round moves every question at least one step; 50 is far above the ~6 needed
        with _quiet():
            states = [advance(project, raw, job_dir, store, config, attempts) for raw in raws.values()]
        pending = {k: v for s in states for k, v in s["pending"].items()}
        if not pending:
            break
        stages = estimate(pending, config)
        if live:  # the estimate is at batch prices
            stages = (stages[0] / config.raw.get("batch_discount", 0.5), stages[1])
        say(f"round {n}: {len(pending)} request(s) {stages[1]}, about Rs {usd_to_inr(stages[0], _rate(project)):.2f}")
        lines = [{"custom_id": k, "params": v["params"]} for k, v in pending.items()]
        job_dir.mkdir(parents=True, exist_ok=True)
        (job_dir / f"round_{n:02d}.jsonl").write_text(
            "".join(json.dumps(line, ensure_ascii=False) + "\n" for line in lines), encoding="utf-8")
        why = _why_not_send(project, dry_run, live) if dry_run or live_client is None else None
        spent = sum(json.loads(f.read_text(encoding="utf-8")).get("cost_usd", 0.0)
                    for f in (job_dir / "answers").glob("*.json"))
        if not why and live and max_usd is not None and spent + stages[0] > max_usd:
            why = f"budget: spent ${spent:.3f}, this round about ${stages[0]:.3f}, limit ${max_usd:.2f}"
        if why:
            say(f"not sent: {why}. The requests are in {job_dir / f'round_{n:02d}.jsonl'}")
            return {"job": job_dir.name, "sent": False, "reason": why, "round": n, "pending": len(pending),
                    "estimate_usd": stages[0]}
        if on_stage:
            on_stage(sorted(stages[1]))
        if live:
            if not _run_live(project, pending, store, live_client, workers, say, n, sleep):
                why = "no live call got an answer this round (see the errors above)"
                say(f"stopped: {why}")
                return {"job": job_dir.name, "sent": False, "reason": why, "round": n, "pending": len(pending)}
            continue
        api = api or BatchAPI(api_conf["url"], api_conf["version"], transport=transport)
        batch_id = _send_or_resume(api, job_dir, lines)
        say(f"round {n}: batch {batch_id} sent, waiting (usually under an hour)")
        api.wait(batch_id, api_conf.get("poll_seconds", 60), api_conf.get("max_wait_hours", 24), sleep=sleep)
        for line in api.results(batch_id):
            key = line.get("custom_id")
            if key in pending:
                store.put(key, record_from_result(line, pending[key]["model"], config))
    return finish(project, job_dir, states, say, "OpenRouter, live" if live else "batch prices")


def _run_live(project: Project, pending: dict[str, dict[str, Any]], store: Store, client: Any, workers: int,
              say: Callable[[str], None], n: int, sleep: Callable[[float], None] = time.sleep) -> int:
    """Send the pending calls to OpenRouter, `workers` at a time. A billed answer (or billed failure) goes to the
    store. A call that got no answer at all (HTTP error, nothing billed) is not stored, so it goes out again next
    round instead of counting as a failed try. Returns how many calls got an answer."""
    if client is None:
        settings = project.settings()
        client = OpenRouterClient(price_table(project.models_file), timeout=600, retries=settings.retries,
                                  response_format=settings.response_format)

    def call(item: tuple[str, dict[str, Any]]) -> tuple[str, dict[str, Any]]:
        key, p = item
        a = p["args"]
        for wait in (30, 60, 120, 0):
            try:
                result = client.complete_json(p["model"], a["prompt"], {}, temperature=a["temperature"],
                                              max_tokens=a["max_tokens"], reasoning=a["reasoning"],
                                              system=a["system"], images=a["images"] or None)
                return key, record_from_live(p["model"], result)
            except LLMError as e:
                if e.result is not None:  # billed but unusable: stored, the stage fails and retries fresh
                    return key, record_from_live(p["model"], e.result, str(e))
                # OpenRouter holds back credit for every call in flight (HTTP 402 in_flight_budget); wait for it
                if "in_flight" not in str(e) or not wait:
                    say(f"round {n}: {p['stage']} got no answer: {str(e)[:160]}")
                    return key, None
                sleep(wait)
        return key, None

    t0 = time.monotonic()
    answered = 0
    with ThreadPoolExecutor(max(1, workers)) as ex:
        for key, record in ex.map(call, pending.items()):
            if record is not None:
                store.put(key, record)
                answered += 1
    say(f"round {n}: {answered} of {len(pending)} live call(s) answered in {time.monotonic() - t0:.0f} s")
    return answered


def _rate(project: Project) -> float:
    from ..route import read_models
    return float(read_models(project.models_file)["rate_inr_per_usd"])


def _why_not_send(project: Project, dry_run: bool, live: bool = False) -> str | None:
    if dry_run:
        return "dry run"
    if project.settings().locked:
        return "LLM calls are locked (config/pipeline.yaml llm.locked: true)"
    load_env(project.root)
    key = "OPENROUTER_API_KEY" if live else "ANTHROPIC_API_KEY"
    if not os.environ.get(key):
        return f"{key} is not set (add it to backend/.env)"
    return None


def _send_or_resume(api: BatchAPI, job_dir: Path, lines: list[dict[str, Any]]) -> str:
    """A job restarted while its batch was running waits on that batch instead of paying for it twice."""
    path = job_dir / "batches.json"
    sent = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else []
    keys = sorted(line["custom_id"] for line in lines)
    for b in sent:
        if b["keys"] == keys:
            return b["batch_id"]
    batch_id = api.submit(lines)
    now = datetime.now().isoformat(timespec="seconds")
    write_json(path, [*sent, {"batch_id": batch_id, "keys": keys, "sent": now}])
    return batch_id


def sync_set(project: Project) -> None:
    """data/questions/final.json is what the pipeline loads. Rebuild its records from the per-question files (the
    ones the batch pipeline and hand edits write) and its config lists from the routing, so `make` finds new
    questions and `validate` stays consistent."""
    final = project.data_dir / "final.json"
    if not final.is_file():
        return  # no set file: the loader reads the per-question files directly
    data = json.loads(final.read_text(encoding="utf-8"))
    records = [json.loads(f.read_text(encoding="utf-8")) for f in sorted(project.data_dir.glob("*.json"))
               if f.name != "final.json"]
    configs: dict[str, list[str]] = {}
    for r in records:
        configs.setdefault(project.route(r).config_name, []).append(r["id"])
    count = lambda key: {v: sum(r[key] == v for r in records) for v in sorted({r[key] for r in records})}  # noqa: E731
    data["questions"] = records
    data["set"] = {**data.get("set", {}), "configs": configs,
                   "counts": {"total": len(records), "by_exam": count("exam"), "by_subject": count("subject")}}
    write_json(final, data)


def finish(project: Project, job_dir: Path, states: list[dict[str, Any]], say: Callable[[str], None],
           priced: str = "batch prices") -> dict[str, Any]:
    """Write new question records, move finished runs to runs/<id>/, write report.md."""
    rate = _rate(project)
    rows = []
    for s in states:
        if s.get("record_changed"):  # the finished record joins data/questions; the raw one moves to inbox/done
            write_json(project.data_dir / f"{s['id']}.json", s["record"])
            raw = project.root / "data" / "inbox" / f"{s['id']}.json"
            if raw.is_file():
                (raw.parent / "done").mkdir(exist_ok=True)
                raw.replace(raw.parent / "done" / raw.name)
        run = ""
        if s.get("run_dir"):
            dest = project.runs_dir / s["id"] / s["run_dir"].name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(s["run_dir"]), dest)
            run = dest.name
        rows.append({"id": s["id"], "status": s["status"], "step": s.get("step"), "config": s.get("config", ""),
                     "run": run, "calls": s["calls"], "cost_inr": usd_to_inr(s["cost_usd"], rate),
                     "issues": s.get("issues", [])})
    if any(s.get("record_changed") for s in states):
        sync_set(project)
    shutil.rmtree(job_dir / "scratch", ignore_errors=True)
    total = sum(r["cost_inr"] for r in rows)
    lines = [f"# Batch job {job_dir.name}", "", "| question | status | stopped at | config | run | calls | cost Rs |",
             "|---|---|---|---|---|---|---|"]
    lines += [f"| {r['id']} | {r['status']} | {r['step']} | {r['config']} | {r['run']} | {r['calls']} | "
              f"{r['cost_inr']:.2f} |" for r in rows]
    lines += ["", f"Total: Rs {total:.2f} ({priced}). Render with: python -m jee_explainer.cli make "
              + " ".join(r["id"] for r in rows if r["status"] == "ok"), ""]
    lines += [f"- {r['id']}: {i}" for r in rows for i in r["issues"]]
    job_dir.mkdir(parents=True, exist_ok=True)
    (job_dir / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    say("\n".join(lines))
    return {"job": job_dir.name, "sent": True, "rows": rows, "total_inr": total}
