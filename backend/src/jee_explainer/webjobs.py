"""The quiz site's Generate video button: one question through solve, script, scene plan, voice and render.

The LLM steps are the batch pipeline's live mode (batch/runner.py) with one question per job, so every paid answer
is stored in runs/_batch/web_<id>/ and a job that stops half way goes on from there without paying twice.
Job state is runs/_web/<id>.json, which the page polls.

Demo mode answers the LLM steps with a fake client and works in runs/_demo/, a copy of the config and figures:
the same code end to end, with no network call, and nothing written to data/ or outputs/.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

from . import load_env
from .batch.runner import load_raw, run_job
from .llm.base import LLMError, LLMResult, sha256_text
from .llm.cost import usd_to_inr
from .llm.fake import fake_plan_for, fake_script_for
from .runs import SAFE_ID, Project, _read, render_and_archive, write_json

log = logging.getLogger(__name__)

STAGES = ["solve", "script", "plan", "render"]  # what the page shows, in order
STAGE_OF = {"tag": "solve", "solve": "solve", "write_script": "script", "repair_script": "script",
            "plan_scenes": "plan", "repair_scene_plan": "plan"}
DEMO_SECONDS = 90  # a demo video is this long instead of target_seconds, so a full run takes a minute or two


class JobError(Exception):
    def __init__(self, code: int, message: str):
        self.code = code
        super().__init__(message)


class VideoJobs:
    def __init__(self, project: Project, demo: bool = False):
        self.source, self.demo = project, demo
        self.project = demo_project(project) if demo else project
        self._active: set[str] = set()
        self._lock = threading.Lock()
        # ponytail: one question at a time (Kokoro and Manim fill this laptop's memory); others wait as "queued".
        # A worker queue on a bigger machine if several students generate at once.
        self._turn = threading.Lock()

    def _config(self) -> dict[str, Any]:
        raw = yaml.safe_load((self.source.root / "config" / "pipeline.yaml").read_text(encoding="utf-8"))
        return raw.get("web") or {}

    def _question(self, qid: str) -> dict[str, Any]:
        if not SAFE_ID.match(qid):
            raise JobError(404, f"unknown question {qid!r}")
        try:
            return load_raw(self.source, qid)[0]
        except FileNotFoundError as e:
            raise JobError(404, f"unknown question {qid!r}") from e

    def _state_file(self, qid: str) -> Path:
        return self.project.runs_dir / "_web" / f"{qid}.json"

    def _set(self, qid: str, **fields: Any) -> None:
        state = {**(_read(self._state_file(qid)) or {}), **fields,
                 "updated": datetime.now().isoformat(timespec="seconds")}
        write_json(self._state_file(qid), state)

    def folder(self, qid: str) -> Path:
        """The newest finished video's folder in outputs/."""
        self._question(qid)
        done = [p for p in (self.project.root / "outputs" / qid).glob("*/video.mp4")]
        if not done:
            raise JobError(404, f"{qid} has no video yet")
        return max(done, key=lambda p: p.stat().st_mtime).parent

    def captions(self, qid: str) -> str:
        srt = self.folder(qid) / "video.srt"
        text = srt.read_text(encoding="utf-8") if srt.is_file() else ""
        return "WEBVTT\n\n" + re.sub(r"(\d\d:\d\d:\d\d),(\d\d\d)", r"\1.\2", text)

    def blocked(self) -> str | None:
        """Why a new video cannot be started now, or None."""
        if self.demo:
            return None
        if self.project.settings().locked:
            return "LLM calls are locked (config/pipeline.yaml llm.locked: true)"
        load_env(self.project.root)
        if not os.environ.get("OPENROUTER_API_KEY"):
            return "OPENROUTER_API_KEY is not set (add it to backend/.env)"
        return None

    def status(self, qid: str) -> dict[str, Any]:
        q = self._question(qid)
        state = _read(self._state_file(qid)) or {}
        status = state.get("status", "none")
        with self._lock:
            running = qid in self._active
        error = state.get("error")
        if status in ("queued", "running") and not running:  # the server stopped in the middle
            status, error = "failed", "The server stopped half way. Press the button to go on from there."
        out = {"id": qid, "status": status, "stage": state.get("stage"), "stages": STAGES, "demo": self.demo,
               "error": error if status == "failed" else None, "cost_inr": state.get("cost_inr", 0.0),
               "blocked": self.blocked(),
               "about_inr": 0 if self.demo else (self._config().get("about_inr") or {}).get(q.get("difficulty"))}
        if status not in ("queued", "running"):
            try:
                folder = self.folder(qid)
            except JobError:
                return out
            out |= {"status": "done", "error": None, "video": f"/api/videos/{qid}/video.mp4?v={folder.name}",
                    "captions": f"/api/videos/{qid}/captions.vtt?v={folder.name}"}
        return out

    def start(self, qid: str) -> dict[str, Any]:
        """Start the job, or return where it is: a running job or a finished video is never started (paid) again."""
        now = self.status(qid)
        if now["status"] in ("queued", "running", "done"):
            return now
        if now["blocked"]:
            raise JobError(423, now["blocked"])
        with self._lock:
            started = qid not in self._active
            if started:
                self._active.add(qid)
                self._set(qid, status="queued", stage=None, error=None)
        if started:
            threading.Thread(target=self._run, args=(qid,), name=f"video-{qid}", daemon=True).start()
        return self.status(qid)

    def _run(self, qid: str) -> None:
        try:
            with self._turn:
                self._set(qid, status="running", stage="solve")
                self._make(qid)
                self._set(qid, status="done", stage=None)
        except Exception as e:  # noqa: BLE001 - whatever went wrong, the page must hear about it
            log.exception("video %s failed", qid)
            self._set(qid, status="failed", error=str(e) or type(e).__name__)
        finally:
            with self._lock:
                self._active.discard(qid)

    def _make(self, qid: str) -> None:
        conf = self._config()
        job, client = f"web_{qid}", None
        if self.demo:
            client = DemoClient(prepare_demo(self.source, self.project, qid, job), self.project)
        answers = self.project.runs_dir / "_batch" / job / "answers"
        tries = (_read(self._state_file(qid)) or {}).get("tries", 0)

        def spent() -> float:
            usd = sum(json.loads(f.read_text(encoding="utf-8")).get("cost_usd", 0.0) for f in answers.glob("*.json"))
            return usd_to_inr(usd, self._rate())

        def on_stage(steps: list[str]) -> None:
            self._set(qid, stage=STAGE_OF.get(steps[0], "solve"), cost_inr=spent())

        unanswered: list[str] = []

        def say(line: str) -> None:
            log.info(line)
            if " got no answer: " in line:
                unanswered.append(line.split(" got no answer: ", 1)[1])

        # Stored answers replay, so each press after a failed gate allows one more fresh try per step.
        attempts = int(yaml.safe_load((self.project.root / "config" / "batch.yaml").read_text(encoding="utf-8"))
                       .get("attempts", 2)) + tries
        result = run_job(self.project, [qid], job=job, attempts=attempts, live=True, live_client=client, workers=1,
                         max_usd=float(conf.get("max_usd_per_question", 0.5)), on_stage=on_stage, say=say)
        self._set(qid, cost_inr=spent())
        if not result["sent"]:
            raise RuntimeError(f"The AI service did not answer: {unanswered[-1]}" if unanswered else result["reason"])
        row = result["rows"][0]
        if row["status"] != "ok":
            self._set(qid, tries=tries + 1)
            raise RuntimeError(f"stopped at {row['step']}: " + "; ".join(row["issues"][:3]))

        self._set(qid, stage="render")
        record = _read(self.project.data_dir / f"{qid}.json")
        project = replace(self.project, tts_engine="kokoro" if self.demo else conf.get("voice"),
                          render_quality="l" if self.demo else conf.get("quality"))
        out, summary = render_and_archive(project, record, row["run"])
        if out is None:
            raise RuntimeError("render: " + "; ".join(i["problem"].splitlines()[0][:200] for i in summary["issues"]))
        if not self.demo:
            self._export()

    def _rate(self) -> float:
        from .route import read_models
        return float(read_models(self.project.models_file)["rate_inr_per_usd"])

    def _export(self) -> None:
        """Refresh web/public so the site shows the video without this server too. The video is safe already."""
        script = self.project.root / "scripts" / "export_web.py"
        if script.is_file():
            got = subprocess.run([sys.executable, str(script)], capture_output=True, text=True, timeout=300)
            if got.returncode:
                log.warning("export_web failed: %s", got.stderr[-500:])


# ---- demo mode ----

def demo_project(project: Project) -> Project:
    """runs/_demo/: this repo's config (locked, short videos) with its own data, runs and outputs. Each demo server
    starts with no videos, so the button can be tried again; the voice and render caches stay."""
    root = project.root / "runs" / "_demo"
    for old in ("outputs", "data", "runs/_web"):
        shutil.rmtree(root / old, ignore_errors=True)
    shutil.copytree(project.root / "config", root / "config", dirs_exist_ok=True)
    cfg = root / "config" / "pipeline.yaml"
    text = cfg.read_text(encoding="utf-8").replace("locked: false", "locked: true")
    text = re.sub(r"(?m)^target_seconds_by_difficulty:.*$", "", text)  # every demo video has the one short length
    cfg.write_text(re.sub(r"(?m)^target_seconds: \d+", f"target_seconds: {DEMO_SECONDS}", text), encoding="utf-8")
    return Project.at(root)


def prepare_demo(source: Project, demo: Project, qid: str, job: str) -> dict[str, Any]:
    """Put the bare question (no steps, as a new one arrives) in the demo's inbox and forget its earlier demo run."""
    raw = {k: v for k, v in load_raw(source, qid)[0].items() if k not in ("steps", "formulas")}
    shutil.rmtree(demo.runs_dir / "_batch" / job, ignore_errors=True)
    (demo.data_dir / f"{qid}.json").unlink(missing_ok=True)
    figure = (raw.get("figure") or {}).get("path")
    if figure:
        (demo.root / figure).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source.root / figure, demo.root / figure)
    write_json(demo.root / "data" / "inbox" / f"{qid}.json", raw)
    return raw


class DemoClient:
    """Answers each pipeline prompt by its TASK line with a placeholder that passes the gates."""

    def __init__(self, raw: dict[str, Any], project: Project, delay: float = 1.5):
        settings = project.settings(raw)
        self.raw, self.words = raw, round(settings.target_seconds * settings.mid_wps)
        self.delay = delay  # so the page's steps can be seen moving
        self.steps = ["Demo step one: write down what the question gives us.",
                      "Demo step two: pick the idea that links it to what is asked.",
                      "Demo step three: work it out and match the official answer."]

    def complete_json(self, model: str, prompt: str, schema: dict[str, Any], **_: Any) -> LLMResult:
        time.sleep(self.delay)
        task = prompt.split("\n", 1)[0]
        if task.startswith("TASK: TAG"):
            got: dict[str, Any] = {"topics": ["Demo chapter", "Demo concept"], "difficulty": "medium",
                                   "figure_description": "Demo description of the figure."}
        elif task.startswith("TASK: SOLVE"):
            got = {"steps": self.steps, "formulas": [], "answer": self.raw.get("answer") or {"value": 1}}
        elif task.startswith("TASK: WRITE_SCRIPT"):
            got = fake_script_for({**self.raw, "steps": self.steps, "formulas": []}, self.words)
        elif task.startswith("TASK: PLAN_SCENES"):
            beats = re.search(r"<beats>\n(.*?)\n</beats>", prompt, re.S)
            got = fake_plan_for(json.loads(beats.group(1)))
        else:
            raise LLMError(f"demo mode has no answer for {task!r}")
        text = json.dumps(got)
        return LLMResult(got, text, sha256_text(prompt), 0, 0, 0.0)
