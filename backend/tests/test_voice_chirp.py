"""Chirp engine with a stand-in Google client: no network, no credentials."""
import io
import sys
import types
import wave

from jee_explainer.stages.voice import narrate


def _wav(seconds: float) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(24000)
        w.writeframes(b"\0\0" * int(24000 * seconds))
    return buf.getvalue()


def _fake_google(monkeypatch, calls):
    tts = types.ModuleType("google.cloud.texttospeech")

    class Client:
        def synthesize_speech(self, input, voice, audio_config):
            calls.append((input.text, voice.name, voice.language_code, audio_config.speaking_rate))
            return types.SimpleNamespace(audio_content=_wav(len(input.text.split()) / 2.5))

    tts.TextToSpeechClient = Client
    for name in ("SynthesisInput", "VoiceSelectionParams", "AudioConfig"):
        setattr(tts, name, lambda **kw: types.SimpleNamespace(**kw))
    tts.AudioEncoding = types.SimpleNamespace(LINEAR16="LINEAR16")
    cloud = types.ModuleType("google.cloud")
    cloud.texttospeech = tts
    google = types.ModuleType("google")
    google.cloud = cloud
    for name, mod in (("google", google), ("google.cloud", cloud), ("google.cloud.texttospeech", tts)):
        monkeypatch.setitem(sys.modules, name, mod)


def test_chirp_narrates_and_caches(tmp_path, monkeypatch):
    calls = []
    _fake_google(monkeypatch, calls)
    beats = [{"id": "b01", "kind": "hook", "narration": "one two three four five"},
             {"id": "b02", "kind": "step", "narration": "six seven eight nine ten"}]
    plan = {"scenes": [{"id": "s01", "beat_ids": ["b01", "b02"]}]}
    tts = {"engine": "chirp", "chirp_voice": "en-IN-Chirp3-HD-Charon", "chirp_rate": 1.0, "voice": "af_heart",
           "pause_seconds": 0.5}
    timeline = narrate(tmp_path / "run", beats, plan, tts, tmp_path / "cache")
    assert timeline["engine"] == "chirp" and timeline["voice"] == "en-IN-Chirp3-HD-Charon"
    assert sorted(c[0] for c in calls) == [b["narration"] for b in beats]
    assert {c[2] for c in calls} == {"en-IN"}
    assert abs(timeline["scenes"][0]["seconds"] - 4.5) < 0.05  # 2 s + 2 s of audio + 0.5 s pause
    narrate(tmp_path / "run2", beats, plan, tts, tmp_path / "cache")
    assert len(calls) == 2  # second time from the cache


def _fake_gemini(monkeypatch, calls, fail_with=None):
    """google.genai stand-in. fail_with: an error message every call raises (429)."""
    from jee_explainer.stages import voice
    genai = types.ModuleType("google.genai")
    errors = types.ModuleType("google.genai.errors")
    gtypes = types.ModuleType("google.genai.types")

    class ClientError(Exception):
        def __init__(self, code, message):
            super().__init__(message)
            self.code = code

    errors.ClientError = ClientError
    for name in ("GenerateContentConfig", "SpeechConfig", "VoiceConfig", "PrebuiltVoiceConfig", "HttpOptions"):
        setattr(gtypes, name, lambda **kw: types.SimpleNamespace(**kw))

    class Models:
        def __init__(self, key):
            self.key = key

        def generate_content(self, model, contents, config):
            calls.append((self.key, model, contents))
            if fail_with:
                raise ClientError(429, fail_with)
            pcm = b"\0\0" * int(24000 * len(contents.split()) / 2.5)
            part = types.SimpleNamespace(inline_data=types.SimpleNamespace(data=pcm, mime_type="audio/L16;rate=24000"))
            return types.SimpleNamespace(candidates=[types.SimpleNamespace(content=types.SimpleNamespace(parts=[part]))])

    genai.Client = lambda api_key, http_options=None: types.SimpleNamespace(models=Models(api_key))
    genai.errors, genai.types = errors, gtypes
    google = sys.modules["google"]
    google.genai = genai
    for name, mod in (("google.genai", genai), ("google.genai.errors", errors), ("google.genai.types", gtypes)):
        monkeypatch.setitem(sys.modules, name, mod)
    monkeypatch.setattr(voice, "_spent", set())
    monkeypatch.setattr(voice.time, "sleep", lambda s: None)
    monkeypatch.setenv("GEMINI_API_KEY", "k1")
    monkeypatch.setenv("GEMINI_API_KEY2", "k2")
    monkeypatch.delenv("GEMINI_API_KEY3", raising=False)


BEATS = [{"id": "b01", "kind": "hook", "narration": "one two three four five"},
         {"id": "b02", "kind": "step", "narration": "six seven eight nine ten"}]
PLAN = {"scenes": [{"id": "s01", "beat_ids": ["b01", "b02"]}]}
GEMINI_TTS = {"engine": "gemini", "gemini_voice": "Charon", "gemini_model": "m-tts", "chirp_voice": "en-IN-Chirp3-HD-Charon",
              "voice": "af_heart", "pause_seconds": 0.5}


def test_gemini_narrates(tmp_path, monkeypatch):
    chirp, gem = [], []
    _fake_google(monkeypatch, chirp)
    _fake_gemini(monkeypatch, gem)
    timeline = narrate(tmp_path / "run", BEATS, PLAN, GEMINI_TTS, tmp_path / "cache")
    assert timeline["engine"] == "gemini" and timeline["voice"] == "Charon"
    assert len(gem) == 2 and not chirp and {c[1] for c in gem} == {"m-tts"}
    assert abs(timeline["scenes"][0]["seconds"] - 4.5) < 0.05


def test_gemini_out_of_quota_falls_back_to_chirp_for_the_whole_video(tmp_path, monkeypatch):
    chirp, gem = [], []
    _fake_google(monkeypatch, chirp)
    _fake_gemini(monkeypatch, gem, fail_with="quota exceeded per day")
    timeline = narrate(tmp_path / "run", BEATS, PLAN, GEMINI_TTS, tmp_path / "cache")
    assert timeline["engine"] == "chirp" and len(chirp) == 2  # every beat by Chirp, not a mix
    assert {c[0] for c in gem} == {"k1", "k2"}  # each key tried, then dropped as spent


def test_kokoro_word_timings_reach_the_timeline(tmp_path, monkeypatch):
    import wave

    from jee_explainer.stages import voice

    def fake_kokoro(text, tts, tmp):
        with wave.open(tmp, "wb") as w:  # 1 s of silence
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(24000)
            w.writeframes(b"\0\0" * 24000)
        return [[text.split()[0], 0.1, 0.4, " "], [".", 0.9, 1.0, ""]]

    monkeypatch.setitem(voice.ENGINES, "kokoro", fake_kokoro)
    beats = [{"id": "b01", "kind": "step", "narration": "One."}, {"id": "b02", "kind": "step", "narration": "Two."}]
    plan = {"scenes": [{"id": "s01", "beat_ids": ["b01", "b02"]}]}
    tts = {"engine": "kokoro", "voice": "af_heart", "pause_seconds": 0.5}
    t = voice.narrate(tmp_path, beats, plan, tts, tmp_path / "cache")
    assert t["scenes"][0]["words"] == [["One.", 0.1, 0.4, " "], [".", 0.9, 1.0, ""],
                                       ["Two.", 1.1, 1.4, " "], [".", 1.9, 2.0, ""]]  # b02 starts at 1.0 s
    again = voice.narrate(tmp_path, beats, plan, tts, tmp_path / "cache")  # from the cache, timings included
    assert again["scenes"][0]["words"] == t["scenes"][0]["words"]
