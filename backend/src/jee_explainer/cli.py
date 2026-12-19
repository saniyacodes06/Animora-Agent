"""Command line: validate, route, script, plan, render.

    python -m jee_explainer.cli validate
    python -m jee_explainer.cli route <id>
    python -m jee_explainer.cli script <id> [--fake]
    python -m jee_explainer.cli script --all [--fake]
    python -m jee_explainer.cli plan <id>|--all [--run RUN_ID] [--fake]     (Phase 2: scene plan + G2)
    python -m jee_explainer.cli render <id>|--all [--run RUN_ID] [--fake]   (Phase 2: Manim, silent scenes)
    python -m jee_explainer.cli batch <id>... | --all [--job NAME] [--dry-run]  (batch pipeline, docs/batch_pipeline.md)
    python -m jee_explainer.cli serve [--demo]          (API behind the quiz site's Generate video button)

plan and render work on the newest run of the question whose script passed G1 (or --run).
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from functools import partial
from pathlib import Path

from . import ROOT, log_to_file
from .llm.base import LLMError
from .load import QuestionValidationError, check_set
from .pilot import pilot_run, write_pilot
from .runs import (
    Project,
    plan_question,
    prepare_question,
    render_and_archive,
    render_question,
    run_question,
    summary_table,
)


def _table(rows: list[list[str]]) -> str:
    widths = [max(len(str(r[i])) for r in rows) for i in range(len(rows[0]))]
    return "\n".join("  ".join(str(c).ljust(w) for c, w in zip(r, widths, strict=True)) for r in rows)


def _each(ids: list[str], fn, workers: int):
    """(id, result or exception) in id order, with up to `workers` questions running at once.
    Each result gets wall_seconds, the time that question took."""
    def timed(qid: str):
        start = time.perf_counter()
        try:
            s = fn(qid)
        except Exception as e:  # handed back so the caller decides, in order
            return e
        if isinstance(s, dict):  # a run summary; make's prepare step returns (run folder, how) instead
            s["wall_seconds"] = round(time.perf_counter() - start, 1)
        return s
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        return list(zip(ids, pool.map(timed, ids)))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="jee_explainer")
    parser.add_argument("--root", type=Path, default=ROOT, help="repo root (config/, runs/, figures)")
    parser.add_argument("--data", type=Path, help="question folder (default: <root>/data/questions)")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("validate", help="validate all records")
    p_route = sub.add_parser("route", help="print config and models for one record")
    p_route.add_argument("id")
    p_script = sub.add_parser("script", help="run load, route, script and G1")
    p_script.add_argument("id", nargs="?")
    p_script.add_argument("--all", action="store_true")
    p_script.add_argument("--fake", action="store_true", help="use the fake LLM (no network, no cost)")
    p_script.add_argument("--workers", type=int, default=6, help="questions run at once with --all")
    p_script.add_argument("--prompts", help="prompt set (v2, v3); default: pipeline.yaml llm.prompts")
    p_script.add_argument("--fresh", action="store_true",
                          help="skip the LLM cache: a new model call even for a prompt sent before (costs money)")
    for name, help_text in (("plan", "scene plan agent and G2 on a run whose script passed G1"),
                            ("render", "render each scene of a run whose plan passed G2 (silent)")):
        p = sub.add_parser(name, help=help_text)
        p.add_argument("id", nargs="?")
        p.add_argument("--all", action="store_true")
        p.add_argument("--run", help="run id (default: newest run whose script passed G1)")
        p.add_argument("--fresh", action="store_true", help="skip the LLM cache (a new, paid model call)")
        p.add_argument("--fake", action="store_true", help="use the fake LLM (no network, no cost)")
        p.add_argument("--workers", type=int, default=6 if name == "plan" else 1,
                       help="questions run at once with --all (render: 1, Kokoro and Manim use ~1 GB each)")
        p.add_argument("--prompts", help="prompt set (v2, v3); default: pipeline.yaml llm.prompts")
        if name == "render":
            p.add_argument("--voice", choices=["kokoro", "chirp", "gemini"], help="tts engine for this render")
            p.add_argument("--quality", choices=["l", "m", "h", "k"],
                           help="manim quality: l draft 480p15, m 720p30, h 1080p60, k 4K")
            p.add_argument("--stills", action="store_true",
                           help="only the last frame of each scene, to qc/ (seconds; no voice)")
    p_pilot = sub.add_parser("pilot", help="prompt pilot: fresh script + plan runs per question and prompt set")
    p_make = sub.add_parser("make", help="question record(s) to archived video: script, plan, render, archive")
    p_make.add_argument("ids", nargs="*")
    p_make.add_argument("--all", action="store_true")
    p_make.add_argument("--attempts", type=int, default=3, help="tries per gate (each after the first is a fresh call)")
    p_make.add_argument("--workers", type=int, default=6, help="questions scripted and planned at once")
    p_make.add_argument("--quality", choices=["l", "m", "h", "k"], help="manim quality (default: pipeline.yaml)")
    p_make.add_argument("--voice", choices=["kokoro", "chirp", "gemini"], help="tts engine (default: pipeline.yaml)")
    p_batch = sub.add_parser("batch", help="batch pipeline: raw question(s) to tagged, solved, scripted and "
                                           "planned runs via Anthropic's Batches API (half price), or --live")
    p_batch.add_argument("ids", nargs="*", help="ids in data/inbox/ (new) or data/questions/ (script + plan only)")
    p_batch.add_argument("--all", action="store_true", help="every question in data/inbox/")
    p_batch.add_argument("--job", help="job name; give an old one to resume it (default: a new timestamp)")
    p_batch.add_argument("--attempts", type=int, help="tries per step (default: config/batch.yaml)")
    p_batch.add_argument("--live", action="store_true",
                         help="send each round to OpenRouter at once (full price, minutes) instead of a batch")
    p_batch.add_argument("--max-usd", type=float, help="live: stop before a round that would pass this spend")
    p_batch.add_argument("--workers", type=int, default=4, help="live: calls at once")
    p_batch.add_argument("--dry-run", action="store_true", 
                         help="write round 1's requests and the estimate; send nothing")
    p_serve = sub.add_parser("serve", help="API for the quiz site (web/): the Generate video button")
    p_serve.add_argument("--port", type=int, default=8000)
    p_serve.add_argument("--demo", action="store_true",
                         help="fake LLM answers and a short draft video: the whole flow, no network, no cost")
    p_pilot.add_argument("ids", nargs="*", default=["maths_Adv1", "physics_Adv7"])
    p_pilot.add_argument("--prompts", nargs="+", default=["v2", "v3"], help="prompt sets to compare")
    p_pilot.add_argument("--repeat", type=int, default=3, help="runs per question per prompt set")
    p_pilot.add_argument("--workers", type=int, default=6)
    p_pilot.add_argument("--fake", action="store_true", help="use the fake LLM (no network, no cost)")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    log_to_file(args.root)

    project = Project.at(args.root, args.data)
    if isinstance(getattr(args, "prompts", None), str):
        project = replace(project, prompts=args.prompts)
    if getattr(args, "voice", None):
        project = replace(project, tts_engine=args.voice)
    if getattr(args, "quality", None):
        project = replace(project, render_quality=args.quality)
    if getattr(args, "fresh", False):
        project = replace(project, llm_cache=False)
    if args.cmd == "serve":
        import uvicorn

        from .api import create_app
        uvicorn.run(create_app(args.root, args.data, demo=args.demo), host="127.0.0.1", port=args.port)
        return 0
    if args.cmd == "batch":  # before loading data/questions: new questions are not there yet
        from .batch.runner import inbox_ids, run_job
        ids = inbox_ids(project) if args.all else args.ids
        if not ids:
            print("no questions: give ids, or --all with files in data/inbox/", file=sys.stderr)
            return 1
        result = run_job(project, ids, job=args.job, attempts=args.attempts, dry_run=args.dry_run, live=args.live,
                         max_usd=args.max_usd, workers=args.workers)
        return 0 if not result["sent"] or all(r["status"] == "ok" for r in result["rows"]) else 1

    try:
        questions = project.questions()
    except QuestionValidationError as e:
        print(e, file=sys.stderr)
        return 1
    by_id = {q["id"]: q for q in questions}

    if args.cmd == "validate":
        rows = [["id", "subject", "exam", "difficulty", "config", "figure"]]
        rows += [[q["id"], q["subject"], q["exam"], q["difficulty"], project.route(q).config_name,
                  "yes" if (q.get("figure") or {}).get("present") else "no"] for q in questions]
        print(_table(rows))
        set_errors = check_set(project.data_dir, questions, {r[0]: r[4] for r in rows[1:]})
        if set_errors:
            print("\nset is inconsistent:\n" + "\n".join(f"- {e}" for e in set_errors), file=sys.stderr)
            return 1
        counts = {c: sum(r[4] == c for r in rows[1:]) for c in sorted({r[4] for r in rows[1:]})}
        print(f"\n{len(questions)} records valid; per config: {counts}")
        return 0

    if args.cmd == "make":
        return _make(project, by_id, list(by_id) if args.all else args.ids, args.attempts, args.workers)

    if args.cmd == "pilot":
        unknown = [i for i in args.ids if i not in by_id]
        if unknown:
            print(f"unknown question id: {unknown}", file=sys.stderr)
            return 1
        jobs = [f"{q}|{v}|{n}" for q in args.ids for v in args.prompts for n in range(args.repeat)]
        rows = []
        for job, row in _each(jobs, lambda j: pilot_run(project, by_id[j.split("|")[0]], j.split("|")[1],
                                                        fake=args.fake), args.workers):
            if isinstance(row, Exception):
                print(f"{job}: error: {row}", file=sys.stderr)
                continue
            rows.append(row)
        out = write_pilot(project.runs_dir, rows)
        print(out.read_text(encoding="utf-8"))
        return 0 if len(rows) == len(jobs) else 1

    ids = list(by_id) if getattr(args, "all", False) else [args.id]
    unknown = [i for i in ids if i not in by_id]
    if not ids or None in ids or unknown:
        print(f"unknown or missing question id: {unknown or 'give <id> or --all'}", file=sys.stderr)
        return 1

    if args.cmd == "route":
        d = project.route(by_id[args.id])
        print(f"{args.id}: config {d.config_name}, models {d.models}, "
              f"{'verified' if d.verified else 'UNVERIFIED'}")
        return 0

    if args.cmd in ("plan", "render"):
        if args.all and args.run:
            print("--run needs one question id, not --all", file=sys.stderr)
            return 1
        stage = plan_question if args.cmd == "plan" else render_question
        if args.cmd == "render" and args.stills:
            stage = partial(render_question, stills=True)
        summaries = []
        for qid, s in _each(ids, lambda q: stage(project, by_id[q], run_id=args.run, fake=args.fake), args.workers):
            if isinstance(s, (LLMError, FileNotFoundError, ValueError)):
                print(f"{qid}: error: {s}", file=sys.stderr)
                continue
            if isinstance(s, Exception):
                raise s
            summaries.append(s)
            print(f"{qid}: {s['status']} ({s['run_id']}), {len(s['issues'])} issue(s), {s['wall_seconds']} s")
            for issue in s["issues"]:
                print(f"  - [{issue['target']}] {issue['problem'].splitlines()[0][:200]}")
        if summaries:
            print("\n" + summary_table(summaries))
        return 0 if len(summaries) == len(ids) and all(s["status"] == "ok" for s in summaries) else 1

    summaries = []
    for qid, s in _each(ids, lambda q: run_question(project, by_id[q], fake=args.fake), args.workers):
        if isinstance(s, LLMError):  # e.g. missing API key: nothing to run
            print(f"error: {s}", file=sys.stderr)
            return 1
        if isinstance(s, Exception):
            raise s
        summaries.append(s)
        print(f"{qid}: {s['status']} ({s['run_id']}), {len(s['issues'])} issue(s), {s['wall_seconds']} s")
        for issue in s["issues"]:
            print(f"  - [{issue['target']}] {issue['problem']}")
    table = summary_table(summaries)
    print("\n" + table)
    if args.all:
        verified = all(s["models_verified"] for s in summaries)
        out = project.runs_dir / "phase1_summary.md"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text("# Phase 1 summary\n\n"
                       f"Models: {'verified' if verified else 'UNVERIFIED'}"
                       f"{' (fake LLM)' if args.fake else ''}\n\n" + table)
        print(f"wrote {out}")
    return 0 if all(s["status"] == "ok" for s in summaries) else 1


def _make(project: Project, by_id: dict, ids: list[str], attempts: int, workers: int) -> int:
    """Scripts and plans for all questions at once (model calls are remote), then renders one by one (Kokoro and
    Manim use this machine), then each video is archived. Ends with one line per question."""
    unknown = [i for i in ids if i not in by_id]
    if not ids or unknown:
        print(f"unknown or missing question id: {unknown or 'give ids or --all'}", file=sys.stderr)
        return 1
    ready, report = {}, {}
    for qid, got in _each(ids, lambda q: prepare_question(project, by_id[q], attempts), workers):
        if isinstance(got, Exception):
            report[qid] = f"failed: {type(got).__name__}: {got}"
            continue
        run_dir, how = got
        if run_dir is None:
            report[qid] = f"failed: {how}"
        else:
            ready[qid] = run_dir
            print(f"{qid}: script and plan ready ({how}, {run_dir.name})", flush=True)
    for qid, run_dir in ready.items():
        fake = bool((json.loads((run_dir / "run_summary.json").read_text(encoding="utf-8"))).get("fake"))
        try:
            out, s = render_and_archive(project, by_id[qid], run_dir.name, fake=fake)
        except Exception as e:  # noqa: BLE001 - one bad question must not stop the others
            report[qid] = f"render failed: {type(e).__name__}: {e}"
            continue
        if out is None:
            report[qid] = f"render {s['status']}: " + "; ".join(i["problem"].splitlines()[0][:120] for i in s["issues"])
            continue
        layout = [i for i in s["issues"] if i["problem"].startswith("layout")]
        report[qid] = f"ok -> outputs/{out.relative_to(project.root / 'outputs').as_posix()}" + \
            (f" ({len(layout)} layout note(s))" if layout else "")
        print(f"{qid}: {report[qid]}", flush=True)
    print("\nmake:")
    for qid in ids:
        print(f"  {qid}: {report.get(qid, 'not reached')}")
    return 0 if all(report.get(q, "").startswith("ok") for q in ids) else 1


if __name__ == "__main__":
    sys.exit(main())
