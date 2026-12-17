"""Stage 4 and 5: narration audio per beat (local Kokoro-82M) and the timeline that fits scenes to it.

Scene length = its beats' audio + a fixed pause (master document 5.6); the Manim templates then hold
the last frame until that length. Audio is cached by engine, voice, speed and text, written atomically.
"""

from __future__ import annotations

import os
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from ..llm.base import sha256_text


def probe_seconds(path: Path) -> float:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                         capture_output=True, text=True, check=True)
    return float(out.stdout.strip())


_KOKORO: dict[str, Any] = {}  # lang code -> KPipeline, loaded once per process (~11 s, ~330 MB model)


def _kokoro(text: str, tts: dict[str, Any], tmp: str) -> None:
    """Local Kokoro-82M on CPU (about 0.5 s per second of audio here). 24 kHz WAV."""
    import numpy as np
    import soundfile as sf
    from kokoro import KPipeline
    lang = tts.get("lang", "a")
    if lang not in _KOKORO:
        _KOKORO[lang] = KPipeline(lang_code=lang, repo_id="hexgrad/Kokoro-82M")
    parts = [r.audio.numpy() for r in _KOKORO[lang](text, voice=tts["voice"], speed=float(tts.get("speed", 1.0)))]
    sf.write(tmp, np.concatenate(parts), 24000, format="WAV")


def speak(text: str, tts: dict[str, Any], out: Path, cache_dir: Path) -> None:
    """One beat's narration to `out` (WAV). Cached by (voice, speed, lang, text); written atomically."""
    key = sha256_text("kokoro", text, tts["voice"], str(tts.get("rate", "")), str(tts.get("speed", "")),
                      str(tts.get("lang", "")))
    cached = cache_dir / f"{key}{out.suffix}"
    if not cached.is_file():
        cache_dir.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=cache_dir, suffix=".part")
        os.close(fd)
        try:
            _kokoro(text, tts, tmp)
            os.replace(tmp, cached)
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(cached.read_bytes())


def narrate(run_dir: Path, beats: list[dict[str, Any]], plan: dict[str, Any], tts: dict[str, Any],
            cache_dir: Path) -> dict[str, Any]:
    """Audio for every beat, then timeline.json: each scene's start, end and audio files."""
    seconds: dict[str, float] = {}
    ext = ".wav"
    audio_dir = run_dir / "audio"
    for old in audio_dir.glob("*.*"):  # files of an earlier run would otherwise linger
        old.unlink()
    for b in beats:
        out = audio_dir / f"{b['id']}{ext}"
        speed = (tts.get("speed_by_kind") or {}).get(b["kind"])
        speak(b["narration"], {**tts, "speed": speed} if speed else tts, out, cache_dir)
        seconds[b["id"]] = probe_seconds(out)
    pauses = tts.get("pause_by_kind") or {}
    kind = {b["id"]: b["kind"] for b in beats}
    default, t, scenes = float(tts.get("pause_seconds", 0.8)), 0.0, []
    for s in plan["scenes"]:
        # pause after the scene by what it was: longer after a result lands, shorter between steps
        pause = float(pauses.get(kind[s["beat_ids"][-1]], default))
        length = round(sum(seconds[b] for b in s["beat_ids"]) + pause, 2)
        starts = [round(sum(seconds[x] for x in s["beat_ids"][:i]), 2) for i in range(len(s["beat_ids"]))]
        scenes.append({"id": s["id"], "start": round(t, 2), "end": round(t + length, 2), "seconds": length,
                       "beat_starts": starts,
                       "audio": [f"audio/{b}{ext}" for b in s["beat_ids"]]})
        t += length
    return {"engine": "kokoro", "voice": tts["voice"], "total_seconds": round(t, 2), "scenes": scenes}


def mux_scene(video: Path, audio: list[Path], out: Path) -> None:
    """Scene video + its beats' audio, padded with silence to the video's length."""
    inputs = [a for p in audio for a in ("-i", str(p))]
    joined = "".join(f"[{i + 1}:a]" for i in range(len(audio))) + f"concat=n={len(audio)}:v=0:a=1,apad[a]"
    out.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(video), *inputs, "-filter_complex", joined,
                    "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-ar", "44100", "-shortest",
                    str(out)], capture_output=True, text=True, check=True, timeout=120)
