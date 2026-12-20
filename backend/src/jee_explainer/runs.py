"""Run folder writer and the Phase 1 pipeline: load -> route -> script -> G1 -> (repair -> G1)."""

from __future__ import annotations

import json
import logging
import re
import shutil
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Any

from . import load_env
from .gates.latex import fallback as latex_fallback
from .gates.scene_gate import check_plan, check_scene
from .gates.script_gate import Issue, check_script
from .llm.base import LLMClient, LLMError
from .llm.cache import CachedClient, LLMCache, atomic_write_text
from .llm.cost import usd_to_inr
from .llm.fake import FakeClient, fake_plan_for, fake_script_for
from .llm.openrouter import OpenRouterClient
from .load import Question, load_set
from .route import RouteDecision, price_table, route
from .stages.render import RenderResult, render_scene, repair_render, with_context
from .stages.scene_plan import finalize_scene, max_beat_words, repair_plan, split_beats, write_plan
from .stages.voice import mux_scene, narrate, probe_seconds
from .stages.script import Settings, StageCall, StageFailed, repair_script, write_script

log = logging.getLogger(__name__)
SAFE_ID = re.compile(r"^[A-Za-z0-9_-]+$")


@dataclass(frozen=True)
class Project:
    """Where config, data and runs live."""

    root: Path
    data_dir: Path
    prompts: str | None = None  # overrides pipeline.yaml llm.prompts (cli --prompts, the pilot)
    tts_engine: str | None = None  # overrides pipeline.yaml tts.engine (cli render --voice)
    render_quality: str | None = None  # overrides pipeline.yaml render.quality (cli render --quality)
    llm_cache: bool = True  # the pilot turns it off: repeated runs must be fresh model calls
    runs_root: Path | None = None  # overrides <root>/runs (the batch pipeline's scratch runs)

    @classmethod
    def at(cls, root: Path, data_dir: Path | None = None) -> Project:
        return cls(Path(root), Path(data_dir) if data_dir else Path(root) / "data" / "questions")

    @property
    def models_file(self) -> Path:
        return self.root / "config" / "models.yaml"

    @property
    def runs_dir(self) -> Path:
        return self.runs_root or self.root / "runs"

    def settings(self, question: Question | None = None) -> Settings:
        """pipeline.yaml, with the video length for this question's difficulty."""
        settings = Settings.from_yaml(self.root / "config" / "pipeline.yaml")
        target = settings.target_by_difficulty.get(question["difficulty"]) if question else None
        if target:
            settings = replace(settings, target_seconds=target)
        if self.prompts:
            settings = replace(settings, prompts=self.prompts)
        return replace(settings, render_quality=self.render_quality) if self.render_quality else settings

    def questions(self) -> list[Question]:
        return load_set(self.data_dir, self.root)

    def tts(self, language: str | None = None) -> dict[str, Any] | None:
        """pipeline.yaml `tts` block (voice, rate, pause_seconds), or None to render without narration. A
        narration language listed under tts.by_language (hi) uses its own engine and voice, whatever --voice says:
        an English voice cannot read Hindi."""
        import yaml
        tts = (yaml.safe_load((self.root / "config" / "pipeline.yaml").read_text(encoding="utf-8")) or {}).get("tts")
        if tts and language in (tts.get("by_language") or {}):
            return {**tts, **tts["by_language"][language]}
        return {**tts, "engine": self.tts_engine} if tts and self.tts_engine else tts

    def route(self, question: Question) -> RouteDecision:
        return route(question, self.models_file)


class LockedClient:
    """pipeline.yaml llm.locked: refuses every call, so nothing reaches OpenRouter. A stage that needs the model
    (a new script, a render repair) then ends as failed or needs_review instead of spending money."""

    def complete_json(self, *args: Any, **kwargs: Any) -> Any:
        raise LLMError("LLM calls are locked (config/pipeline.yaml llm.locked: true); nothing was sent")


def make_client(project: Project, question: Question, settings: Settings, fake: bool,
                run_dir: Path | None = None) -> LLMClient:
    if fake:  # not cached: fake output must never be served to a real run
        target = round(settings.target_seconds * settings.mid_wps)
        # Hand-written stand-ins for the model's output, when present: data/scripts/<id>/{script,scene_plan}.json
        written = project.root / "data" / "scripts" / question["id"]

        def respond(prompt: str) -> dict[str, Any]:
            if prompt.startswith("TASK: PLAN_SCENES") and run_dir is not None:
                return _read(written / "scene_plan.json") or fake_plan_for(_read(run_dir / "beats.json")["beats"])
            if prompt.startswith("TASK: REPAIR_SCENE_PLAN"):
                return {"scenes": []}
            if prompt.startswith("TASK: REPAIR_RENDER"):
                return {"params": {}}  # fails G2 on purpose: a fake model cannot fix a real Manim error
            return _read(written / "script.json") or fake_script_for(question, target)

        return FakeClient(respond)
    if settings.locked:
        return LockedClient()
    load_env(project.root)  # backend/.env: OPENROUTER_API_KEY
    real = OpenRouterClient(price_table(project.models_file), timeout=settings.timeout_seconds,
                            retries=settings.retries, response_format=settings.response_format)
    return CachedClient(real, LLMCache(project.runs_dir / "_cache" / "llm")) if project.llm_cache else real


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


def log_call(run_dir: Path, call: StageCall, settings: Settings, usable: bool = True) -> None:
    """One file per LLM call in logs/llm/, numbered across all stages of the run."""
    r = call.result
    folder = run_dir / "logs" / "llm"
    n = len(list(folder.glob("*.json"))) + 1 if folder.is_dir() else 1
    write_json(folder / f"{n:02d}_{call.stage}{'' if usable else '_failed'}.json", {
        "stage": call.stage, "model": call.model, "prompt_name": call.prompt.name,
        "prompt_version": call.prompt.version, "prompt_hash": r.prompt_hash, "cache_hit": r.cache_hit,
        "request": {"system": call.system_text, "prompt": call.prompt_text,
                    **(call.request or {"temperature": settings.temperature, "max_tokens": settings.max_tokens})},
        "response": {"raw": r.raw, "parsed": r.parsed},
        "usage": {"tokens_in": r.tokens_in, "tokens_out": r.tokens_out, "cached_tokens": r.cached_tokens,
                  "cost_usd": r.cost_usd},
        "seconds": round(call.seconds, 3),
    })
    log.info("llm %s %s model=%s in=%d out=%d cost_usd=%.6f cache_hit=%s", run_dir.parent.name, call.stage,
             call.model, r.tokens_in, r.tokens_out, r.cost_usd, r.cache_hit)


def stage_rows(calls: list[StageCall], decision: RouteDecision) -> list[dict[str, Any]]:
    """One run_summary row per stage name; a stage with several calls (render repairs) is summed."""
    rows: dict[str, dict[str, Any]] = {}
    for c in calls:
        r = c.result
        row = rows.setdefault(c.stage, {"name": c.stage, "model": c.model, "calls": 0, "tokens_in": 0,
                                        "tokens_out": 0, "cached_tokens": 0, "cost_usd": 0.0, "seconds": 0.0,
                                        "cache_hits": 0})
        row["calls"] += 1
        row["tokens_in"] += r.tokens_in
        row["tokens_out"] += r.tokens_out
        row["cached_tokens"] += r.cached_tokens
        row["cost_usd"] += r.cost_usd
        row["seconds"] = round(row["seconds"] + c.seconds, 3)
        row["cache_hits"] += int(r.cache_hit)
    for row in rows.values():
        row["cost_inr"] = usd_to_inr(row["cost_usd"], decision.rate_inr_per_usd)
    return list(rows.values())


def execute_run(run_dir: Path, question: Question, decision: RouteDecision, client: LLMClient,
                settings: Settings, fake: bool = False) -> dict[str, Any]:
    t0 = time.monotonic()
    calls: list[StageCall] = []
    gates: dict[str, Any] = {"G1": {"before": None, "after": None}}
    final_answer: Any = None

    def record(call: StageCall, issues: list[Issue] | None) -> None:
        calls.append(call)
        log_call(run_dir, call, settings, usable=issues is not None)
        if issues is not None:
            log.info("gate G1 %s after %s: %s", question["id"], call.stage,
                     "pass" if not issues else f"fail ({len(issues)} issues)")

    try:
        script, call = write_script(question, decision, client, settings)
        write_json(run_dir / "script.json", script)
        lang = settings.for_language(script.get("language") if isinstance(script, dict) else None)
        issues = check_script(script, question, wps=lang.wps, tolerance=settings.tolerance)
        gates["G1"]["before"] = [asdict(i) for i in issues]
        record(call, issues)
        if issues:  # one repair round only
            script, call = repair_script(script, issues, question, decision, client, settings)
            write_json(run_dir / "script_repair.json", script)
            issues = check_script(script, question, wps=lang.wps, tolerance=settings.tolerance)
            gates["G1"]["after"] = [asdict(i) for i in issues]
            record(call, issues)
        final_answer = script.get("final_answer")
        status = "ok" if not issues else "needs_review"
        final_issues = [asdict(i) for i in issues]
    except Exception as e:  # hard error: the run is 'failed', earlier outputs stay on disk
        if isinstance(e, StageFailed):  # billed but unusable: keep its raw output and cost in the record
            record(e.call, None)
        log.exception("run %s failed", run_dir.name)
        status = "failed"
        final_issues = [{"target": "run", "problem": f"{type(e).__name__}: {e}",
                         "fix_hint": "See the logs; fix the cause and start a new run"}]
    write_json(run_dir / "gates.json", gates)

    stages = stage_rows(calls, decision)
    total_usd = sum(s["cost_usd"] for s in stages)
    summary = {
        "run_id": run_dir.name,
        "question_id": question["id"],
        "config": decision.config_name,
        "status": status,
        "fake": fake,
        "models_verified": decision.verified,
        "models": decision.models,
        "prompts": [{"name": c.prompt.name, "version": c.prompt.version, "hash": c.result.prompt_hash}
                    for c in calls],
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
    settings = project.settings(question)
    decision = project.route(question)
    client = make_client(project, question, settings, fake)
    run_dir = create_run(project, question, decision, settings, fake)
    return execute_run(run_dir, question, decision, client, settings, fake)


# ---- Phase 2: scene plan (Stage 3 + G2) and render (Stage 6), added to a run whose script passed G1 ----

PLAN_STAGES = {"scene_plan", "scene_plan_repair"}
RENDER_STAGES = {"render", "render_repair"}


def last_gate(gates: dict[str, Any] | None, name: str) -> list[dict[str, Any]] | None:
    """Issues left by a gate (after repair if one ran); None if the gate never ran."""
    g = (gates or {}).get(name) or {}
    return g["after"] if g.get("after") is not None else g.get("before")


def final_script(run_dir: Path) -> dict[str, Any] | None:
    return _read(run_dir / "script_repair.json") or _read(run_dir / "script.json")


def final_plan(run_dir: Path) -> dict[str, Any] | None:
    return _read(run_dir / "scene_plan_repair.json") or _read(run_dir / "scene_plan.json")


def find_run(project: Project, question_id: str, run_id: str | None = None, fake: bool = False) -> Path:
    """The given run, or the newest run of the question (real or fake, as asked) whose script passed G1."""
    if not SAFE_ID.match(question_id) or (run_id is not None and not SAFE_ID.match(run_id)):
        raise ValueError("bad question or run id")
    base = project.runs_dir / question_id
    if run_id is not None:
        if not (base / run_id / "run_summary.json").is_file():
            raise FileNotFoundError(f"no run {question_id}/{run_id}")
        return base / run_id
    for run_dir in sorted(base.glob("*/"), reverse=True):
        summary = _read(run_dir / "run_summary.json") or {}
        if bool(summary.get("fake")) == fake and last_gate(_read(run_dir / "gates.json"), "G1") == []:
            return run_dir
    raise FileNotFoundError(f"no {'fake ' if fake else ''}run of {question_id} whose script passed G1; "
                            f"run `script {question_id}` first")


def _update_summary(run_dir: Path, rows: list[dict[str, Any]], calls: list[StageCall], drop: set[str],
                    decision: RouteDecision, **fields: Any) -> dict[str, Any]:
    """Replace this stage's rows (a re-run never double counts), recompute totals, set status and issues."""
    s = _read(run_dir / "run_summary.json")
    s["stages"] = [r for r in s.get("stages", []) if r["name"] not in drop] + rows
    s["prompts"] = [p for p in s.get("prompts", []) if p["name"] not in drop] + [
        {"name": c.prompt.name, "version": c.prompt.version, "hash": c.result.prompt_hash} for c in calls]
    s["total_calls"] = sum(r["calls"] for r in s["stages"])
    s["total_cost_usd"] = sum(r["cost_usd"] for r in s["stages"])
    s["total_cost_inr"] = usd_to_inr(s["total_cost_usd"], decision.rate_inr_per_usd)
    s["total_seconds"] = round(sum(r["seconds"] for r in s["stages"]), 3)
    s.update(fields)
    write_json(run_dir / "run_summary.json", s)
    return s


def _failure(e: Exception) -> list[dict[str, Any]]:
    return [{"target": "run", "problem": f"{type(e).__name__}: {e}",
             "fix_hint": "See the logs; fix the cause and run the stage again"}]


def execute_scene_plan(run_dir: Path, question: Question, decision: RouteDecision, client: LLMClient,
                       settings: Settings) -> dict[str, Any]:
    gates = _read(run_dir / "gates.json") or {}
    if last_gate(gates, "G1") != []:
        raise ValueError(f"{run_dir.name}: the script has not passed G1, so it cannot be planned")
    script = final_script(run_dir)
    settings = settings.for_language(script.get("language"))  # Hindi narration: Hindi words per second
    beats = split_beats(script["beats"], max_beat_words(settings))
    write_json(run_dir / "beats.json", {"question_id": question["id"], "max_words_per_beat": max_beat_words(settings),
                                        "beats": beats})
    (run_dir / "scene_plan_repair.json").unlink(missing_ok=True)  # left by an earlier plan of this run
    gates["G2"] = {"before": None, "after": None}
    beat_ids = [b["id"] for b in beats]
    calls: list[StageCall] = []

    def check(plan: dict[str, Any]) -> list[Issue]:
        return check_plan(plan, beat_ids, target_seconds=settings.target_seconds,
                          scene_seconds=settings.scene_seconds, sum_tolerance=settings.sum_tolerance,
                          narration={b["id"]: b["narration"] for b in beats})

    def record(call: StageCall, usable: bool = True) -> None:
        calls.append(call)
        log_call(run_dir, call, settings, usable)

    try:
        plan, call = write_plan(question, beats, decision, client, settings)
        record(call)
        write_json(run_dir / "scene_plan.json", plan)
        issues = check(plan)
        gates["G2"]["before"] = [asdict(i) for i in issues]
        if issues:  # one repair round only
            plan, call = repair_plan(plan, issues, question, beats, decision, client, settings)
            record(call)
            write_json(run_dir / "scene_plan_repair.json", plan)
            issues = check(plan)
            gates["G2"]["after"] = [asdict(i) for i in issues]
        log.info("gate G2 %s: %s", question["id"], "pass" if not issues else f"fail ({len(issues)} issues)")
        status, final_issues = ("ok" if not issues else "needs_review"), [asdict(i) for i in issues]
    except Exception as e:
        if isinstance(e, StageFailed):
            record(e.call, usable=False)
        log.exception("scene plan %s failed", run_dir.name)
        status, final_issues = "failed", _failure(e)
    write_json(run_dir / "gates.json", gates)
    return _update_summary(run_dir, stage_rows(calls, decision), calls, PLAN_STAGES | RENDER_STAGES, decision,
                           status=status, issues=final_issues, last_stage="scene_plan", output=None)


def subtitles(timeline: dict[str, Any], beats: list[dict[str, Any]], pause: float = 0.6) -> str:
    """SRT cues from the narration: one per sentence, timed by its share of words inside its beat's audio
    (no word timings from the voice engines, so a long sentence may lead or lag a little)."""
    said = {b["id"]: b["narration"] for b in beats}
    stamp = lambda t: f"{int(t // 3600):02d}:{int(t % 3600 // 60):02d}:{int(t % 60):02d},{int(t * 1000 % 1000):03d}"  # noqa: E731
    cues = []
    for s in timeline["scenes"]:
        if s.get("words"):  # the voice gave word timings: a cue per sentence (long ones split at a comma),
            sentence: list[list[Any]] = []  # from its first word to its last
            for w in s["words"]:
                sentence.append(w)
                end = str(w[0])[-1:]  # Kokoro may give "R." as one token
                if (end and end in ".?!") or (end == "," and len(sentence) >= 8) or w is s["words"][-1]:
                    text = "".join(f"{x[0]}{x[3]}" for x in sentence).strip()
                    if text:
                        a, b = s["start"] + float(sentence[0][1]), s["start"] + float(sentence[-1][2])
                        cues.append(f"{len(cues) + 1}\n{stamp(a)} --> {stamp(b)}\n{text}\n")
                    sentence = []
            continue
        ids = [Path(a).stem for a in s["audio"]]
        edges = [s["start"] + b for b in s["beat_starts"]] + [s["end"]]
        for i, bid in enumerate(ids):
            parts = [p for p in re.split(r"(?<=[.?!])\s+", said.get(bid, "").strip()) if p]
            words = [len(p.split()) for p in parts]
            t, end = edges[i], max(edges[i + 1] - pause, edges[i] + 0.5)
            for p, w in zip(parts, words, strict=True):
                d = (end - edges[i]) * w / sum(words)
                cues.append(f"{len(cues) + 1}\n{stamp(t)} --> {stamp(t + d)}\n{p}\n")
                t += d
    return "\n".join(cues)


def write_preview(run_dir: Path, results: list[RenderResult], timeline: dict[str, Any] | None = None) -> str | None:
    """All scene videos joined in order into renders/preview.mp4, with the narration when a timeline exists.
    Scenes share one encoder setting, so FFmpeg copies the streams without re-encoding."""
    paths = [run_dir / "renders" / f"{r.scene_id}.mp4" for r in results]
    if not paths or not all(p.exists() for p in paths):
        return None
    if timeline:
        audio = {s["id"]: [run_dir / a for a in s["audio"]] for s in timeline["scenes"]}
        voiced = [run_dir / "voiced" / p.name for p in paths]
        try:
            for p, v in zip(paths, voiced, strict=True):
                mux_scene(p, audio[p.stem], v)
        except (OSError, KeyError, subprocess.SubprocessError) as e:
            log.warning("voiced preview %s failed: %s", run_dir.name, e)
            return None
        paths = voiced
        try:
            (run_dir / "renders" / "preview.srt").write_text(
                subtitles(_actual_times(timeline, paths), _read(run_dir / "beats.json")["beats"]), encoding="utf-8")
        except (OSError, KeyError, TypeError) as e:
            log.warning("subtitles %s failed: %s", run_dir.name, e)
            (run_dir / "renders" / "preview.srt").unlink(missing_ok=True)  # never ship an older run's subtitles
    listing = run_dir / "renders" / "preview.txt"
    listing.write_text("".join(f"file '{p.as_posix()}'\n" for p in paths), encoding="utf-8")
    out = run_dir / "renders" / "preview.mp4"
    try:
        proc = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(listing),
                    "-c", "copy", str(out)], capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.SubprocessError) as e:
        log.warning("preview %s failed: %s", run_dir.name, e)
        return None
    if proc.returncode != 0 or not out.exists():
        log.warning("preview %s failed: %s", run_dir.name, (proc.stderr or "")[-500:])
        return None
    if timeline:
        try:
            finish(out, run_dir / "renders" / "preview.srt")
        except (OSError, ValueError, KeyError, subprocess.SubprocessError) as e:
            log.warning("loudnorm/subtitle track %s failed, preview kept as is: %s", run_dir.name, e)
    return str(out)


def _actual_times(timeline: dict[str, Any], videos: list[Path]) -> dict[str, Any]:
    """Scene starts from the rendered videos' real lengths: a scene a few frames longer than its narration
    would otherwise shift every later subtitle. Keeps the planned times if a video cannot be measured."""
    try:
        real = {p.stem: probe_seconds(p) for p in videos}
        t, scenes = 0.0, []
        for s in timeline["scenes"]:
            scenes.append({**s, "start": round(t, 3), "end": round(t + real[s["id"]], 3)})
            t += real[s["id"]]
    except (OSError, KeyError, ValueError, subprocess.SubprocessError):
        return timeline
    return {**timeline, "scenes": scenes}


LOUD = "loudnorm=I=-14:TP=-1.5:LRA=11"  # YouTube -14 LUFS; -1.5 so AAC overshoot stays under -1 dBTP


def finish(video: Path, srt: Path) -> None:
    """Two-pass loudnorm to -14 LUFS, plus the .srt as a soft subtitle track. Video stream copied."""
    probe = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(video), "-af", LOUD + ":print_format=json",
                            "-vn", "-f", "null", "-"], capture_output=True, text=True, timeout=300, check=True)
    m = json.loads(probe.stderr[probe.stderr.rindex("{"):probe.stderr.rindex("}") + 1])
    second = (f"{LOUD}:measured_I={m['input_i']}:measured_TP={m['input_tp']}:measured_LRA={m['input_lra']}"
              f":measured_thresh={m['input_thresh']}:offset={m['target_offset']}:linear=true")
    subs = ["-i", str(srt), "-map", "1:s", "-c:s", "mov_text", "-metadata:s:s:0", "language=eng"] \
        if srt.exists() else []
    tmp = video.with_suffix(".tmp.mp4")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(video), *subs[:2], "-map", "0:v", "-map", "0:a",
                    *subs[2:], "-c:v", "copy", "-af", second, "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
                    "-movflags", "+faststart", str(tmp)], capture_output=True, text=True, timeout=600, check=True)
    tmp.replace(video)


def write_stills(run_dir: Path, results: list[RenderResult]) -> None:
    """qc/<scene>_final.png: each scene's last frame, its settled final state. Visual QC (Phase 4) judges these,
    never mid-animation samples, which can catch a formula half drawn."""
    for r in results:
        if not r.ok:
            continue
        out = run_dir / "qc" / f"{r.scene_id}_final.png"
        out.parent.mkdir(parents=True, exist_ok=True)
        try:
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-sseof", "-0.5", "-i",  # before the 0.3 s fade
                            str(run_dir / "renders" / f"{r.scene_id}.mp4"), "-frames:v", "1", str(out)],
                           capture_output=True, text=True, timeout=60, check=True)
        except (OSError, subprocess.SubprocessError) as e:
            log.warning("final still %s %s failed: %s", run_dir.name, r.scene_id, e)


def _latex_fallback(scene: dict[str, Any], result: RenderResult, run_dir: Path, cache_dir: Path, settings: Settings,
                    run: Any) -> tuple[RenderResult, dict[str, str] | None]:
    """An equation scene failed: compile its lines one by one, show the failing ones as plain text, render again."""
    patched, bad = latex_fallback(scene, cache_dir.parent / "manim" / "check" / "Tex")
    if not bad:
        return result, None
    log.warning("render %s: LaTeX lines %s shown as text", scene["id"], bad)
    note = {"target": scene["id"], "problem": f"LaTeX line(s) {bad} did not compile; shown as plain text",
            "fix_hint": "Correct the LaTeX in scene_plan.json and render again"}
    return render_scene(patched, run_dir, cache_dir, settings, run), note


def layout_issues(results: list[RenderResult]) -> list[dict[str, str]]:
    """Overlaps found in each scene's settled frame. Reported, not blocking: the video still joins."""
    return [{"target": r.scene_id, "problem": "layout: " + "; ".join(r.layout),
             "fix_hint": f"See qc/{r.scene_id}_final.png; shorten text or move a label (label_at)"}
            for r in results if r.ok and r.layout]


def execute_stills(run_dir: Path, settings: Settings, cache_dir: Path, run: Any = subprocess.run) -> list[RenderResult]:
    """Last frame of every scene to qc/<id>_final.png (manim -s), in parallel: check layout in seconds before a
    full render. Lengths are the word estimates; no voice, no model call."""
    if last_gate(_read(run_dir / "gates.json"), "G2") != []:
        raise ValueError(f"{run_dir.name}: the scene plan has not passed G2")
    scenes = with_context(final_plan(run_dir)["scenes"], _read(run_dir / "beats.json")["beats"])
    with ThreadPoolExecutor(max_workers=max(1, settings.render_workers)) as pool:
        results = list(pool.map(lambda s: render_scene(s, run_dir, cache_dir, settings, run, stills=True), scenes))
    for i, (s, r) in enumerate(zip(scenes, results, strict=True)):
        if not r.ok and s["template"] == "equation_build":
            patched, bad = latex_fallback(s, cache_dir.parent / "manim" / "check" / "Tex")
            if bad:
                results[i] = render_scene(patched, run_dir, cache_dir, settings, run, stills=True)
                results[i].error = f"LaTeX line(s) {bad} shown as plain text"
                results[i].ok = False  # still reported, so someone fixes the plan
    return results


def execute_render(run_dir: Path, question: Question, decision: RouteDecision, client: LLMClient,
                   settings: Settings, cache_dir: Path, run: Any = subprocess.run,
                   tts: dict[str, Any] | None = None) -> dict[str, Any]:
    """Render every scene. With `tts`, narration audio comes first and sets each scene's length."""
    if last_gate(_read(run_dir / "gates.json"), "G2") != []:
        raise ValueError(f"{run_dir.name}: the scene plan has not passed G2, so it cannot be rendered")
    plan = final_plan(run_dir)
    beats = _read(run_dir / "beats.json")["beats"]
    words = {b["id"]: b["word_count"] for b in beats}
    calls: list[StageCall] = []
    results: list[RenderResult] = []
    fixes: dict[str, Any] = {}
    latex_notes: list[dict[str, str]] = []
    timeline = None
    (run_dir / "timeline.json").unlink(missing_ok=True)
    try:
        if tts:  # Stage 4 + 5: audio per beat, then scene length = audio + pause
            timeline = narrate(run_dir, beats, plan, tts, cache_dir.parent / "tts")
            write_json(run_dir / "timeline.json", timeline)
            fit = {s["id"]: s for s in timeline["scenes"]}
            plan = {**plan, "scenes": [{**s, "duration_hint_seconds": fit[s["id"]]["seconds"],
                                        "beat_starts": fit[s["id"]]["beat_starts"],
                                        "words": fit[s["id"]].get("words")} for s in plan["scenes"]]}
        plan = {**plan, "scenes": with_context(plan["scenes"], beats)}
        # Scenes are independent manim processes: render them at once, then repair failures one by one
        with ThreadPoolExecutor(max_workers=max(1, settings.render_workers)) as pool:
            first = list(pool.map(lambda s: render_scene(s, run_dir, cache_dir, settings, run), plan["scenes"]))
        for scene, result in zip(plan["scenes"], first):
            if not result.ok and scene["template"] == "equation_build":  # LaTeX last resort, before any model call
                result, note = _latex_fallback(scene, result, run_dir, cache_dir, settings, run)
                if note:
                    latex_notes.append(note)
            if not result.ok:  # 6R: one repair call, parameters only, checked by G2 before rendering again
                try:
                    fixed, call = repair_render(scene, result.error, decision, client, settings)
                    calls.append(call)
                    log_call(run_dir, call, settings)
                    fixed = finalize_scene(fixed, question, words, settings)
                    if isinstance(fixed, dict):  # keep the audio-fitted length, not the word estimate
                        fixed["duration_hint_seconds"] = scene["duration_hint_seconds"]
                    problems = check_scene(fixed)
                    if problems:
                        result.error = f"repair output failed G2: {problems[0].problem}\n\n{result.error}"
                    else:
                        fixes[scene["id"]] = fixed["params"]
                        result = render_scene(fixed, run_dir, cache_dir, settings, run)
                        result.repaired = True
                except StageFailed as e:
                    calls.append(e.call)
                    log_call(run_dir, e.call, settings, usable=False)
                    result.error = f"render repair unusable: {e}\n\n{result.error}"
                except LLMError as e:
                    result.error = f"render repair call failed: {e}\n\n{result.error}"
            log.info("render %s %s: %s", question["id"], scene["id"], "ok" if result.ok else "failed")
            results.append(result)
        failed = [r for r in results if not r.ok]
        status = "ok" if not failed else "needs_review"
        final_issues = [{"target": r.scene_id, "problem": "render failed: " + (r.error or "").strip()[-300:],
                         "fix_hint": f"See logs/render/{r.scene_id}.log"} for r in failed] + latex_notes \
            + layout_issues(results)
    except Exception as e:
        log.exception("render %s failed", run_dir.name)
        status, final_issues = "failed", _failure(e)
    write_stills(run_dir, results)
    preview = write_preview(run_dir, results, timeline) if status == "ok" else None
    if status == "ok" and preview is None:  # scenes are fine; only the joined video is missing
        final_issues.append({"target": "preview", "problem": "could not join the scenes into preview.mp4",
                             "fix_hint": "Re-run render (scenes and audio come from the cache); see the log warning"})
    write_json(run_dir / "renders.json", {"scenes": [asdict(r) for r in results], "render_fixes": fixes,
                                          "preview": preview})
    render_row = {"name": "render", "model": None, "calls": 0, "tokens_in": 0, "tokens_out": 0, "cost_usd": 0.0,
                  "seconds": round(sum(r.seconds for r in results), 3),
                  "cache_hits": sum(r.cache_hit for r in results), "cost_inr": 0.0}
    return _update_summary(run_dir, [render_row, *stage_rows(calls, decision)], calls, RENDER_STAGES, decision,
                           status=status, issues=final_issues, last_stage="render",
                           output=[r.path for r in results if r.ok])


def plan_question(project: Project, question: Question, *, run_id: str | None = None,
                  fake: bool = False) -> dict[str, Any]:
    settings, decision = project.settings(question), project.route(question)
    run_dir = find_run(project, question["id"], run_id, fake)
    client = make_client(project, question, settings, fake, run_dir)
    return execute_scene_plan(run_dir, question, decision, client, settings)


def render_question(project: Project, question: Question, *, run_id: str | None = None,
                    fake: bool = False, stills: bool = False) -> dict[str, Any]:
    settings, decision = project.settings(question), project.route(question)
    run_dir = find_run(project, question["id"], run_id, fake)
    if stills:
        results = execute_stills(run_dir, settings, project.runs_dir / "_cache" / "render")
        failed = [r for r in results if not r.ok]
        return {**(_read(run_dir / "run_summary.json") or {}), "status": "ok" if not failed else "needs_review",
                "issues": [{"target": r.scene_id, "problem": "still failed: " + (r.error or "")[-300:],
                            "fix_hint": f"See logs/render/{r.scene_id}.log"} for r in failed] + layout_issues(results),
                "stills": [str(run_dir / "qc" / f"{r.scene_id}_final.png") for r in results if r.ok]}
    client = make_client(project, question, settings, fake, run_dir)
    load_env(project.root)  # backend/.env: Gemini keys and Google credentials for the voice
    language = (final_script(run_dir) or {}).get("language")
    return execute_render(run_dir, question, decision, client, settings.for_language(language),
                          project.runs_dir / "_cache" / "render", tts=project.tts(language))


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
    plan, plan_repaired = _read(run_dir / "scene_plan.json"), _read(run_dir / "scene_plan_repair.json")
    return {"summary": summary, "script": repaired or original,
            "original_script": original if repaired else None, "gates": _read(run_dir / "gates.json"),
            "scene_plan": plan_repaired or plan, "original_scene_plan": plan if plan_repaired else None,
            "renders": _read(run_dir / "renders.json")}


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


# ---- make: one command from question record to archived video ----

def prepare_question(project: Project, question: Question, attempts: int = 3) -> tuple[Path | None, str]:
    """A run whose script passed G1 and whose scene plan passed G2: the newest such run if there is one,
    else a new one. The script comes from data/scripts/<id>/ when saved there (hand-written, or an LLM output
    kept for reuse), else from the model. A gate that still fails after its one repair round gets a fresh
    model call (not the cached answer), up to `attempts` in all."""
    qid = question["id"]
    base = project.runs_dir / qid
    saved_dir = project.root / "data" / "scripts" / qid
    saved = [_read(saved_dir / n) or None for n in ("script.json", "scene_plan.json")]
    fake = saved[0] is not None
    for run_dir in sorted(base.glob("*/"), reverse=True) if base.is_dir() else []:
        gates = _read(run_dir / "gates.json")
        if last_gate(gates, "G1") != [] or last_gate(gates, "G2") != []:
            continue
        # A saved script is the source of truth: reuse only the run it was saved from, or a run made from it
        # after its last edit (an old run of a placeholder script also passes the gates). The pipeline rewrites
        # a few fields of what it is given, so a run made from the files is matched by time, not content.
        # With nothing saved, reuse a model run, never a fake one.
        if fake:
            edited = max(f.stat().st_mtime for f in saved_dir.glob("*.json"))
            made_from_files = (_read(run_dir / "run_summary.json") or {}).get("fake") and \
                (run_dir / "input.json").stat().st_mtime >= edited
            if made_from_files or [final_script(run_dir), final_plan(run_dir)] == [saved[0], saved[1] or final_plan(run_dir)]:
                return run_dir, "reused"
        elif not (_read(run_dir / "run_summary.json") or {}).get("fake"):
            return run_dir, "reused"
    if not fake and project.settings().locked:
        return None, "LLM calls are locked and data/scripts has no saved script for this question"
    tries = 1 if fake else attempts  # saved files give the same answer every time
    summary: dict[str, Any] = {}
    for i in range(tries):
        summary = run_question(project if i == 0 else replace(project, llm_cache=False), question, fake=fake)
        if summary["status"] == "ok":
            break
    else:
        return None, f"script failed G1 after {tries} tries: {_first_issue(summary)}"
    run_id = summary["run_id"]
    for i in range(tries):
        summary = plan_question(project if i == 0 else replace(project, llm_cache=False), question,
                                run_id=run_id, fake=fake)
        if summary["status"] == "ok":
            return base / run_id, "written" if fake else "model"
    return None, f"scene plan failed G2 after {tries} tries: {_first_issue(summary)}"


def render_and_archive(project: Project, question: Question, run_id: str,
                       fake: bool = False) -> tuple[Path | None, dict[str, Any]]:
    """Render a planned run and copy the video to outputs/. (None, summary) if there is no video. Scenes that are
    fine but could not be joined (ffmpeg timed out on a busy machine) get one more go: they come from the cache."""
    preview = project.runs_dir / question["id"] / run_id / "renders" / "preview.mp4"
    summary: dict[str, Any] = {}
    for _ in range(2):
        summary = render_question(project, question, run_id=run_id, fake=fake)
        if summary["status"] != "ok":
            return None, summary
        if preview.is_file():
            return archive(project, preview.parents[1], summary), summary
    return None, summary


def _first_issue(summary: dict[str, Any]) -> str:
    issues = summary.get("issues") or [{}]
    return str(issues[0].get("problem", "unknown")).splitlines()[0][:200]


def archive(project: Project, run_dir: Path, summary: dict[str, Any]) -> Path:
    """Copy a finished video to outputs/<id>/<date>_<run id>/ with its subtitles, timeline, stills and notes, and
    add a line to outputs/MADE.md (the list `make` keeps; VIDEOS.md is the hand-written history)."""
    qid = run_dir.parent.name
    out = project.root / "outputs" / qid / f"{datetime.now():%Y-%m-%d}_{run_dir.name}"
    (out / "stills").mkdir(parents=True, exist_ok=True)
    for src, dst in [("renders/preview.mp4", "video.mp4"), ("renders/preview.srt", "video.srt"),
                     ("timeline.json", "timeline.json")]:
        if (run_dir / src).is_file():
            shutil.copyfile(run_dir / src, out / dst)
    for png in (run_dir / "qc").glob("*_final.png"):
        shutil.copyfile(png, out / "stills" / png.name)
    script = final_script(run_dir) or {}
    write_json(out / "script.json", script)  # as voiced: after repairs, not the first draft
    write_json(out / "scene_plan.json", final_plan(run_dir))
    seconds = (_read(run_dir / "timeline.json") or {}).get("total_seconds")
    notes = [f"# {qid} ({run_dir.name}), made {datetime.now():%Y-%m-%d %H:%M}", "",
             f"- Status: {summary['status']}; config {summary.get('config')}; narration {script.get('language', 'en')}",
             f"- Length: {seconds} s; LLM cost: Rs {summary.get('total_cost_inr', 0):.2f}",
             f"- Render: {summary.get('wall_seconds')} s"] + \
            [f"- Issue [{i['target']}]: {i['problem'].splitlines()[0][:200]}" for i in summary.get("issues") or []]
    (out / "NOTES.md").write_text("\n".join(notes) + "\n", encoding="utf-8")
    made = project.root / "outputs" / "MADE.md"
    if not made.is_file():
        made.write_text("# Videos made by `make`\n\n| made | question | run | status | length s | issues | folder |\n"
                        "|---|---|---|---|---|---|---|\n", encoding="utf-8")
    with made.open("a", encoding="utf-8") as f:
        f.write(f"| {datetime.now():%Y-%m-%d %H:%M} | {qid} | {run_dir.name} | {summary['status']} | {seconds} | "
                f"{len(summary.get('issues') or [])} | {out.relative_to(project.root / 'outputs').as_posix()} |\n")
    return out
