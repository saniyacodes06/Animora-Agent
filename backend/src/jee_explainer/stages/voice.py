"""Stage 4 and 5: narration audio per beat and the timeline that fits scenes to it. Engines (tts.engine):
- gemini: Gemini TTS, the most natural; keys GEMINI_API_KEY, _KEY2, _KEY3. If it fails (e.g. the daily free quota
  of ~10 requests per key), the whole video is voiced again by Chirp: one voice per video. Same as animora.
- chirp: Google Cloud TTS Chirp 3 HD; credentials from GOOGLE_APPLICATION_CREDENTIALS.
- kokoro: local Kokoro-82M on CPU, free and offline.

Scene length = its beats' audio + a fixed pause (master document 5.6); the Manim templates then hold
the last frame until that length. Audio is cached by engine, voice, speed and text, written atomically.
"""

from __future__ import annotations

import io
import json
import logging
import os
import re
import subprocess
import tempfile
import threading
import time
import wave
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from ..llm.base import sha256_text
from ..llm.cache import atomic_write_text

log = logging.getLogger(__name__)


def probe_seconds(path: Path) -> float:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                         capture_output=True, text=True, check=True)
    return float(out.stdout.strip())


# The letter a (a side, a vector, an option) as opposed to the word "a": what follows it can never follow the word.
_LETTER_A = re.compile(
    r"(?<![\w'\[\]-])([aA])(?=\s*(?:[,.;:?!)]|$)|\s+(?:(?:squared|cubed)(?!\s+(?:\w+\s+)?(?:terms?|brackets?|numbers?|values?))"
    r"|equals?|is|was|would|means|are|over|times|and|or|to|from"
    r"|(?:plus|minus)(?!\s+(?:sign|side|case|point))|(?:dot|cross)(?!\s+products?))\b(?!-))")


def say_letters(text: str) -> str:
    """Kokoro reads a lone "a" as the word (uh). Marks the ones that are a letter so it says "ay"."""
    return _LETTER_A.sub(r"[\1](/ˈA/)", text)


_KOKORO: dict[str, Any] = {}  # lang code -> KPipeline, loaded once per process (~11 s, ~330 MB model)


def _kokoro(text: str, tts: dict[str, Any], tmp: str) -> list[list[Any]]:
    """Local Kokoro-82M on CPU (about 0.5 s per second of audio here). 24 kHz WAV.
    Returns word timings [text, start, end, following whitespace] in seconds: Kokoro predicts them from phoneme
    lengths, so they are close (good for whole-word reveals), not exact."""
    import numpy as np
    import soundfile as sf
    from kokoro import KPipeline
    lang = tts.get("lang", "a")
    if lang not in _KOKORO:
        _KOKORO[lang] = KPipeline(lang_code=lang, repo_id="hexgrad/Kokoro-82M")
    parts, words, offset = [], [], 0.0
    if lang in "ab":
        text = say_letters(text)
    for r in _KOKORO[lang](text, voice=tts["voice"], speed=float(tts.get("speed", 1.0))):
        audio = r.audio.numpy()
        parts.append(audio)
        for t in r.tokens or []:  # times are per chunk: add where the chunk starts
            if t.start_ts is not None:
                end = t.end_ts if t.end_ts is not None else t.start_ts
                words.append([t.text, round(offset + t.start_ts, 3), round(offset + end, 3), t.whitespace or ""])
        offset += len(audio) / 24000
    sf.write(tmp, np.concatenate(parts), 24000, format="WAV")
    return words


def _chirp(text: str, tts: dict[str, Any], tmp: str) -> None:
    """Google Cloud TTS, Chirp 3 HD voice (e.g. en-IN-Chirp3-HD-Charon). LINEAR16 comes back as a 24 kHz WAV."""
    from google.cloud import texttospeech as gtts
    voice = tts["chirp_voice"]
    response = gtts.TextToSpeechClient().synthesize_speech(
        input=gtts.SynthesisInput(text=text),
        voice=gtts.VoiceSelectionParams(language_code="-".join(voice.split("-")[:2]), name=voice),
        audio_config=gtts.AudioConfig(audio_encoding=gtts.AudioEncoding.LINEAR16, sample_rate_hertz=24000,
                                      speaking_rate=float(tts.get("chirp_rate", 1.0))),
    )
    Path(tmp).write_bytes(response.audio_content)


class VoiceError(RuntimeError):
    """Gemini TTS could not voice a clip (every key out of quota, overloaded, or a bad clip)."""


GEMINI_KEYS = ("GEMINI_API_KEY", "GEMINI_API_KEY2", "GEMINI_API_KEY3")
_spent: set[str] = set()  # keys out of daily quota, for this process (animora keeps them in Postgres)
_spent_lock = threading.Lock()


def _pcm_to_wav(pcm: bytes, rate: int) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(rate)
        w.writeframes(pcm)
    return out.getvalue()


def _wav_seconds(wav: bytes) -> float:
    with wave.open(io.BytesIO(wav)) as w:
        return w.getnframes() / w.getframerate()


def _gemini(text: str, tts: dict[str, Any], tmp: str) -> None:
    """Gemini TTS (animora's narration.py _gemini_wav, without Postgres): keys are tried in turn; a key out of
    daily quota is dropped, one over its per-minute limit waits as long as Google says; a clip far longer than
    the text needs (Gemini sometimes adds words) is asked for again."""
    from google import genai
    from google.genai import errors, types

    keys = [os.environ[k] for k in GEMINI_KEYS if os.environ.get(k)]
    config = types.GenerateContentConfig(response_modalities=["AUDIO"], speech_config=types.SpeechConfig(
        voice_config=types.VoiceConfig(prebuilt_voice_config=types.PrebuiltVoiceConfig(
            voice_name=tts["gemini_voice"]))))
    error: Exception | None = None
    for attempt in range(10):
        with _spent_lock:
            live = [k for k in keys if k not in _spent]
        if not live:
            break
        key = live[attempt % len(live)]
        try:
            # keep a reference (a dropped client closes its connection); speech_config needs the v1beta API
            client = genai.Client(api_key=key, http_options=types.HttpOptions(api_version="v1beta"))
            reply = client.models.generate_content(model=tts.get("gemini_model", "gemini-3.8-flash-tts"),
                                                   contents=text, config=config)
            data = reply.candidates[0].content.parts[0].inline_data
            if data and data.data:
                mime = data.mime_type or ""
                rate = re.search(r"rate=(\d+)", mime)
                wav = data.data if "wav" in mime else _pcm_to_wav(data.data, int(rate.group(1)) if rate else 24000)
                if _wav_seconds(wav) <= len(text.split()) / 2 + 2:  # 2 words a second is slow speech
                    Path(tmp).write_bytes(wav)
                    speed = float(tts.get("gemini_rate", 1.0))  # Gemini TTS has no rate setting: ffmpeg tempo
                    if speed != 1.0:
                        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "wav", "-i", "pipe:0", "-filter:a",
                                        f"atempo={speed:.3f}", "-f", "wav", tmp], input=wav, capture_output=True,
                                       check=True)
                    return
                error = VoiceError("Gemini TTS clip far longer than the text (it added words)")
            else:
                error = VoiceError("Gemini TTS returned no audio")
        except errors.ClientError as exc:
            error = exc
            message = str(exc).lower()
            if exc.code == 429 and "per day" in message:
                with _spent_lock:
                    _spent.add(key)
                log.warning("Gemini TTS key %d of %d is out of daily quota", keys.index(key) + 1, len(keys))
                continue
            if exc.code == 429:
                wait = re.search(r"retry in ([\d.]+)s", message)
                time.sleep(min(float(wait.group(1)) + 1, 40) if wait else 20)
                continue
            if 400 <= exc.code < 500:
                break  # a bad request will not get better
        except Exception as exc:  # overloaded, timeout: try again
            error = exc
        time.sleep(2)
    raise VoiceError(f"Gemini TTS failed: {error}") from error


ENGINES = {"kokoro": _kokoro, "chirp": _chirp, "gemini": _gemini}
VOICE_FIELD = {"kokoro": "voice", "chirp": "chirp_voice", "gemini": "gemini_voice"}
WORKERS = {"kokoro": 1, "chirp": 8, "gemini": 3}  # Kokoro is this CPU; Gemini's free tier allows a few a minute


def engine_voice(tts: dict[str, Any]) -> tuple[str, str]:
    engine = tts.get("engine", "kokoro")
    if engine not in ENGINES:
        raise ValueError(f"tts.engine {engine!r} is not one of {sorted(ENGINES)}")
    return engine, tts[VOICE_FIELD[engine]]


def speak(text: str, tts: dict[str, Any], out: Path, cache_dir: Path) -> list[list[Any]] | None:
    """One beat's narration to `out` (WAV). Cached by (engine, voice, speed, lang, text); written atomically.
    Returns the word timings when the engine gives them (Kokoro), else None."""
    engine, voice = engine_voice(tts)
    rate = tts.get(f"{engine}_rate", "") if engine != "kokoro" else tts.get("rate", "")
    # Kokoro keeps its old key, so clips already made stay cached
    parts = [engine, text, voice, str(rate), str(tts.get("speed", "")) if engine == "kokoro" else "",
             str(tts.get("lang", "")) if engine == "kokoro" else ""]
    if engine == "kokoro" and tts.get("lang", "a") in "ab" and say_letters(text) != text:
        parts.append("letter a")  # only clips that sound different now are voiced again
    if engine == "gemini":
        parts.append(tts.get("gemini_model", ""))
    key = sha256_text(*parts)
    cached = cache_dir / f"{key}{out.suffix}"
    timed = cache_dir / f"{key}.words.json"
    if not cached.is_file() or (engine == "kokoro" and not timed.is_file()):  # older Kokoro clips had no timings
        cache_dir.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=cache_dir, suffix=".part")
        os.close(fd)
        try:
            words = ENGINES[engine](text, tts, tmp)
            if words is not None:
                atomic_write_text(timed, json.dumps(words, ensure_ascii=False))
            os.replace(tmp, cached)
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(cached.read_bytes())
    return json.loads(timed.read_text(encoding="utf-8")) if timed.is_file() else None


def narrate(run_dir: Path, beats: list[dict[str, Any]], plan: dict[str, Any], tts: dict[str, Any],
            cache_dir: Path) -> dict[str, Any]:
    """Audio for every beat, then timeline.json: each scene's start, end and audio files."""
    seconds: dict[str, float] = {}
    ext = ".wav"
    audio_dir = run_dir / "audio"
    for old in audio_dir.glob("*.*"):  # files of an earlier run would otherwise linger
        old.unlink()
    words: dict[str, list[list[Any]] | None] = {}

    def voice_all(cfg: dict[str, Any]) -> None:
        def voice_beat(b: dict[str, Any]) -> None:
            speed = (cfg.get("speed_by_kind") or {}).get(b["kind"])
            words[b["id"]] = speak(b["narration"], {**cfg, "speed": speed} if speed else cfg,
                                   audio_dir / f"{b['id']}{ext}", cache_dir)
        with ThreadPoolExecutor(max_workers=WORKERS[engine_voice(cfg)[0]]) as pool:
            list(pool.map(voice_beat, beats))

    try:
        voice_all(tts)
    except VoiceError as e:  # one voice per video: Gemini failed somewhere, so Chirp voices all of it
        log.warning("%s; voicing the whole video with Chirp instead", e)
        tts = {**tts, "engine": "chirp"}
        voice_all(tts)
    engine, voice = engine_voice(tts)
    for b in beats:
        seconds[b["id"]] = probe_seconds(audio_dir / f"{b['id']}{ext}")
    pauses = tts.get("pause_by_kind") or {}
    kind = {b["id"]: b["kind"] for b in beats}
    default, t, scenes = float(tts.get("pause_seconds", 0.8)), 0.0, []
    for s in plan["scenes"]:
        # pause after the scene by what it was: longer after a result lands, shorter between steps
        pause = float(pauses.get(kind[s["beat_ids"][-1]], default))
        length = round(sum(seconds[b] for b in s["beat_ids"]) + pause, 2)
        starts = [round(sum(seconds[x] for x in s["beat_ids"][:i]), 2) for i in range(len(s["beat_ids"]))]
        scene = {"id": s["id"], "start": round(t, 2), "end": round(t + length, 2), "seconds": length,
                 "beat_starts": starts, "audio": [f"audio/{b}{ext}" for b in s["beat_ids"]]}
        if all(words.get(b) is not None for b in s["beat_ids"]):  # word times from the scene's start
            scene["words"] = [[w, round(st + a, 3), round(st + e, 3), sp]
                              for b, st in zip(s["beat_ids"], starts, strict=True) for w, a, e, sp in words[b]]
        scenes.append(scene)
        t += length
    return {"engine": engine, "voice": voice, "total_seconds": round(t, 2), "scenes": scenes}


def mux_scene(video: Path, audio: list[Path], out: Path) -> None:
    """Scene video + its beats' audio, padded with silence to the video's length."""
    inputs = [a for p in audio for a in ("-i", str(p))]
    joined = "".join(f"[{i + 1}:a]" for i in range(len(audio))) + f"concat=n={len(audio)}:v=0:a=1,apad[a]"
    out.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(video), *inputs, "-filter_complex", joined,
                    "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-ar", "44100", "-shortest",
                    str(out)], capture_output=True, text=True, check=True, timeout=120)
