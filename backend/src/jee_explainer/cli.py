"""Command line: validate, route, script.

    python -m jee_explainer.cli validate
    python -m jee_explainer.cli route <id>
    python -m jee_explainer.cli script <id> [--fake]
    python -m jee_explainer.cli script --all [--fake]
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from . import ROOT
from .llm.base import LLMError
from .load import QuestionValidationError, check_set
from .runs import Project, run_question, summary_table


def _table(rows: list[list[str]]) -> str:
    widths = [max(len(str(r[i])) for r in rows) for i in range(len(rows[0]))]
    return "\n".join("  ".join(str(c).ljust(w) for c, w in zip(r, widths, strict=True)) for r in rows)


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
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

    project = Project.at(args.root, args.data)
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

    summaries = []
    for qid in ids:
        try:
            summaries.append(run_question(project, by_id[qid], fake=args.fake))
        except LLMError as e:  # e.g. missing API key: nothing to run
            print(f"error: {e}", file=sys.stderr)
            return 1
        s = summaries[-1]
        print(f"{qid}: {s['status']} ({s['run_id']}), {len(s['issues'])} issue(s)")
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


if __name__ == "__main__":
    sys.exit(main())
