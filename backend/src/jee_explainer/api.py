"""HTTP API. Run: uvicorn jee_explainer.api:app --reload --port 8000 (from backend/)."""

from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from . import ROOT
from .llm.base import LLMError
from .load import Question, QuestionValidationError
from .runs import Project, create_run, execute_run, list_runs, make_client, read_run

log = logging.getLogger(__name__)


class RunRequest(BaseModel):
    question_id: str
    fake: bool = False


def create_app(root: Path = ROOT, data_dir: Path | None = None) -> FastAPI:
    project = Project.at(root, data_dir)
    app = FastAPI(title="JEE explainer, Phase 1")
    app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173"],
                       allow_methods=["GET", "POST"], allow_headers=["Content-Type"])
    active: dict[str, str] = {}  # question_id -> run_id of the run in progress
    lock = threading.Lock()

    def questions() -> dict[str, Question]:
        try:
            return {q["id"]: q for q in project.questions()}
        except QuestionValidationError as e:
            raise HTTPException(503, f"question data unavailable: {e}") from e

    def runs() -> list[dict[str, Any]]:
        rows = list_runs(project.runs_dir)
        with lock:
            for r in rows:  # 'running' on disk but not in this process: the server stopped mid-run
                if r["status"] == "running" and active.get(r["question_id"]) != r["run_id"]:
                    r["status"] = "failed"
        return rows

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/questions")
    def list_questions() -> list[dict[str, Any]]:
        last: dict[str, str] = {}
        for r in runs():
            last.setdefault(r["question_id"], r["status"])
        return [{"id": q["id"], "subject": q["subject"], "exam": q["exam"], "difficulty": q["difficulty"],
                 "config": project.route(q).config_name, "last_run_status": last.get(q["id"])}
                for q in questions().values()]

    @app.get("/api/questions/{question_id}")
    def get_question(question_id: str) -> Question:
        q = questions().get(question_id)
        if q is None:
            raise HTTPException(404, f"unknown question {question_id!r}")
        return q

    @app.post("/api/runs")
    def start_run(req: RunRequest) -> dict[str, str]:
        q = questions().get(req.question_id)
        if q is None:
            raise HTTPException(404, f"unknown question {req.question_id!r}")
        settings, decision = project.settings(), project.route(q)
        try:
            client = make_client(project, q, settings, req.fake)
        except LLMError as e:
            raise HTTPException(400, str(e)) from e
        with lock:
            if q["id"] in active:
                raise HTTPException(409, f"a run for {q['id']} is already running ({active[q['id']]})")
            run_dir = create_run(project, q, decision, settings, req.fake)
            active[q["id"]] = run_dir.name

        def work() -> None:
            try:
                execute_run(run_dir, q, decision, client, settings, req.fake)
            finally:
                with lock:
                    active.pop(q["id"], None)

        threading.Thread(target=work, name=f"run-{run_dir.name}", daemon=True).start()
        return {"run_id": run_dir.name, "question_id": q["id"], "status": "running"}

    @app.get("/api/runs")
    def get_runs() -> list[dict[str, Any]]:
        return [{k: r.get(k) for k in ("run_id", "question_id", "config", "status", "fake", "total_calls",
                                       "total_cost_usd", "total_cost_inr", "total_seconds")} for r in runs()]

    @app.get("/api/runs/{question_id}/{run_id}")
    def get_run(question_id: str, run_id: str) -> dict[str, Any]:
        detail = read_run(project.runs_dir, question_id, run_id)
        if detail is None:
            raise HTTPException(404, f"unknown run {question_id}/{run_id}")
        return detail

    return app


logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
app = create_app()
