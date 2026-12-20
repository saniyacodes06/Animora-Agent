"""HTTP API. Run: uvicorn jee_explainer.api:app --reload --port 8000 (from backend/)."""

from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, PlainTextResponse
from pydantic import BaseModel

from . import ROOT, load_env, log_to_file
from .llm.base import LLMError
from .load import Question, QuestionValidationError
from .runs import (
    SAFE_ID,
    Project,
    create_run,
    execute_render,
    execute_run,
    execute_scene_plan,
    find_run,
    list_runs,
    make_client,
    read_run,
    write_json,
)
from .webjobs import JobError, VideoJobs

log = logging.getLogger(__name__)


class RunRequest(BaseModel):
    question_id: str
    fake: bool = False


def create_app(root: Path = ROOT, data_dir: Path | None = None, demo: bool = False) -> FastAPI:
    project = Project.at(root, data_dir)
    videos = VideoJobs(project, demo)
    log_to_file(root)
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
        settings, decision = project.settings(q), project.route(q)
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

    @app.post("/api/runs/{question_id}/{run_id}/{stage}")
    def start_stage(question_id: str, run_id: str, stage: str, fake: bool = False) -> dict[str, str]:
        """Phase 2: run the scene plan (+G2) or the render on an existing run, in the background."""
        if stage not in ("plan", "render"):
            raise HTTPException(404, f"unknown stage {stage!r}")
        q = questions().get(question_id)
        if q is None:
            raise HTTPException(404, f"unknown question {question_id!r}")
        try:
            run_dir = find_run(project, question_id, run_id)
        except (FileNotFoundError, ValueError) as e:
            raise HTTPException(404, str(e)) from e
        detail = read_run(project.runs_dir, question_id, run_id) or {}
        gate = "G1" if stage == "plan" else "G2"
        g = (detail.get("gates") or {}).get(gate) or {}
        if (g["after"] if g.get("after") is not None else g.get("before")) != []:
            raise HTTPException(409, f"{gate} has not passed on this run")
        settings, decision = project.settings(q), project.route(q)
        try:
            client = make_client(project, q, settings, fake or bool(detail["summary"].get("fake")), run_dir)
        except LLMError as e:
            raise HTTPException(400, str(e)) from e
        with lock:
            if q["id"] in active:
                raise HTTPException(409, f"a run for {q['id']} is already running ({active[q['id']]})")
            active[q["id"]] = run_dir.name
            write_json(run_dir / "run_summary.json", {**detail["summary"], "status": "running", "last_stage": stage})

        def work() -> None:
            try:
                if stage == "plan":
                    execute_scene_plan(run_dir, q, decision, client, settings)
                else:
                    load_env(project.root)  # backend/.env: Gemini keys and Google credentials for the voice
                    execute_render(run_dir, q, decision, client, settings, project.runs_dir / "_cache" / "render",
                                   tts=project.tts())
            except Exception as e:  # never leave the run stuck at 'running'
                log.exception("%s %s failed", stage, run_dir.name)
                write_json(run_dir / "run_summary.json", {**detail["summary"], "status": "failed", "issues": [
                    {"target": "run", "problem": f"{type(e).__name__}: {e}", "fix_hint": "See the server log"}]})
            finally:
                with lock:
                    active.pop(q["id"], None)

        threading.Thread(target=work, name=f"{stage}-{run_dir.name}", daemon=True).start()
        return {"run_id": run_dir.name, "question_id": q["id"], "status": "running"}

    @app.get("/api/runs/{question_id}/{run_id}/renders/{scene_id}.mp4")
    def get_render(question_id: str, run_id: str, scene_id: str) -> FileResponse:
        path = project.runs_dir / question_id / run_id / "renders" / f"{scene_id}.mp4"
        if not all(SAFE_ID.match(x) for x in (question_id, run_id, scene_id)) or not path.is_file():
            raise HTTPException(404, "no such render")
        return FileResponse(path, media_type="video/mp4")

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

    # ---- the quiz site: question -> solve -> script -> scene plan -> video, started by a button ----

    def video_call(fn: Any, question_id: str) -> Any:
        try:
            return fn(question_id)
        except JobError as e:
            raise HTTPException(e.code, str(e)) from e

    @app.get("/api/videos/{question_id}")
    def video_status(question_id: str) -> dict[str, Any]:
        return video_call(videos.status, question_id)

    @app.post("/api/videos/{question_id}")
    def video_start(question_id: str, x_requested_with: str | None = Header(None)) -> dict[str, Any]:
        # This spends money. A custom header makes the browser ask first (CORS preflight), so another site open in
        # the same browser cannot press the button.
        if x_requested_with != "jee-paper":
            raise HTTPException(403, "missing X-Requested-With header")
        return video_call(videos.start, question_id)

    @app.get("/api/videos/{question_id}/video.mp4")
    def video_file(question_id: str) -> FileResponse:
        return FileResponse(video_call(videos.folder, question_id) / "video.mp4", media_type="video/mp4")

    @app.get("/api/videos/{question_id}/captions.vtt")
    def video_captions(question_id: str) -> PlainTextResponse:
        return PlainTextResponse(video_call(videos.captions, question_id), media_type="text/vtt")

    return app


logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
app = create_app()
