# Every video made so far, with its setup, cost and time

## What the project does

Each video explains one JEE question in about 5 minutes. A script is written (the spoken narration, split into
short "beats"), and a scene plan decides what is shown on screen for each beat. Code then turns the narration
into speech (text-to-speech, "TTS"), draws the scenes with Manim (a Python animation library), and joins
everything into one video.

## Terms used below

- **Hand-written:** Claude Code wrote the script and scene plan directly, as a stand-in for the LLM, so no API
  was called.
- **LLM-written:** Claude Sonnet 5.5 wrote them through the OpenRouter API, using our "v3" prompts.
- **Voices:**
  - **edge-tts:** Microsoft's free online voices.
  - **Kokoro:** a free voice model that runs on this laptop, offline.
  - **Chirp 3 HD:** Google Cloud's voice; free tier.
  - **Gemini TTS:** Google's newest voice; free tier of about 10 requests a day per API key.
- **Render:** drawing the scenes and joining the final video. Every video so far is 720p at 30 frames per
  second (Manim's "-qm" setting), except #11: 1080p at 60 frames per second with the new look (navy theme,
  drawn diagrams, progress bar, subtitles).
- **Cost** is in Indian rupees, at 95 rupees per US dollar.

## The videos

| # | Question | Version | Script and scene plan | Voice | Length | LLM cost | Voice cost | Render time |
|---|---|---|---|---|---|---|---|---|
| 1 | maths_Main2 (ellipse) | v1 | Hand-written; first draft | edge-tts, Prabhat (Indian male), 8% faster | 4:46 | ₹0 | ₹0 | Not recorded |
| 2 | maths_Main2 | v2 | Hand-written; rewritten to be engaging: hook, early answer, common mistake. 680 words | edge-tts, Prabhat | 5:02 | ₹0 | ₹0 | Not recorded |
| 3 | maths_Main2 | v2b | Same as v2 | edge-tts, Neerja (Indian female), 15% faster | 4:50 | ₹0 | ₹0 | Not recorded |
| 4 | maths_Main2 | v2c | Same as v2 | Kokoro, af_heart (US female), speed 0.9 | 4:29 | ₹0 | ₹0 | 2 min 50 s (voice 1.3 min, scenes 1.5 min) |
| 5 | maths_Main2 | v3 | Hand-written; fixes from an outside review (short on-screen labels, equations built line by line) | Kokoro, af_heart | 4:32 | ₹0 | ₹0 | About 3 min |
| 6 | maths_Main2 | v4 | Hand-written; options shown once as a list, answer highlighted when spoken. 730 words | Kokoro, af_heart, speed 0.85 | 5:01 | ₹0 | ₹0 | About 3 min |
| 7 | maths_Main2 | v5 | Same as v4; the ellipse is now drawn to exact scale by code | Kokoro, af_heart, speed 0.85 | 5:01 | ₹0 | ₹0 | About 3 min |
| 8 | physics_Adv7 (cylinder rolling over a corner) | v1 | **LLM-written** (Sonnet 5.5, v3 prompts). 756 words, 16 scenes | Gemini TTS, Charon (male) | 4:46 | ₹21.2 (script ₹12.3 + scene plan ₹8.9 over two attempts) | ₹0 | 3 min 43 s (voice about 1.5 min because of free-tier rate limits) |
| 9 | physics_Adv7 | v1b | Same as v1 | Chirp 3 HD, Charon, Indian English | 4:41 | ₹0 extra | ₹0 | About 2 min |
| 10 | physics_Adv7 | v1c | Same as v1 | Kokoro, af_heart, speed 0.85 | 5:16 | ₹0 extra | ₹0 | 2 min 48 s |
| 11 | physics_Adv7 | v2 ⭐ **Liked** | Same as v1; 3 diagram scenes hand-edited to the new geometry template (no LLM) | Kokoro, af_heart, speed 0.85 | 5:17 | ₹0 extra | ₹0 | 2 min 0 s at 1080p60 (6 scenes at once; voice from cache) |
| 12 | physics_Adv7 | v3 | Same as v2; items appear on the spoken word, word-timed subtitles (branch enhance_v1) | Kokoro, af_heart, speed 0.85 | 5:17 | ₹0 extra | ₹0 | 4 min 16 s (2 min of it re-voicing once for word timings) |
| 13 | physics_Adv7 | v4 | v3 plus review fixes: audio at -14 LUFS, subtitles inside the mp4, v₀ in titles, clearer recap | Kokoro, af_heart, speed 0.85 | 5:17 | ₹0 extra | ₹0 | 2 min 30 s |
| 14 | maths_Adv1 (circle through 3 points on curves) | v2 | **LLM-written** in v1 (Sonnet 5.5, v3 prompts); first video, new look, word sync | Kokoro, af_heart, speed 0.85 | 5:16 | ₹19.2 (script ₹12.0 + plan ₹3.1 + one repair ₹4.1) | ₹0 | 2 min 11 s at 1080p60 |
| 15 | maths_Adv1 | v3 | Same as v2; "So far" notebook panel on the left with earlier results; timing fixes | Kokoro, af_heart, speed 0.85 | 5:16 | ₹0 extra | ₹0 | 2 min 49 s |
| 16 | physics_Adv7 | v5 | Same as v4; "So far" notebook panel on the left with earlier results; timing fixes | Kokoro, af_heart, speed 0.85 | 5:17 | ₹0 extra | ₹0 | 2 min 8 s |
| — | maths_Adv1 (circle through three points) | v1 | **LLM-written** (Sonnet 5.5, v3 prompts). 756 words, 18 scenes. No video yet | — | — | ₹23.8 (script ₹12 + scene plan ₹11.8 over two attempts) | — | — |

**Total spent on the LLM so far: about ₹45.** All voices used free options.

## Notes

- **"Not recorded":** those render times were not written down at the time. Every render now saves its time in
  the run's `run_summary.json`.
- **Two attempts at the scene plan:** for the LLM-written questions, the first scene plan failed our automatic
  checks. We fixed the checks and the prompt, then planned again. Both attempts are paid for and included in
  the cost.
- **Length differences:** Kokoro at speed 0.85 speaks a little slower than the Google voices, so the same
  script gives a longer video.
- **Where everything is:** each version's files are in `outputs/<question>/<version>/`. That folder holds the
  video, the script, the scene plan, the timing and a NOTES.md, plus the full LLM call logs for the
  LLM-written ones.
- **LLM calls are now switched off** (`llm.locked: true` in `config/pipeline.yaml`). New videos reuse the
  scripts and plans the LLM already wrote, so they cost nothing.
- **⭐ Liked (owner, 2026-12-18): physics_Adv7 v2.** This is the reference look for every new video: navy theme,
  drawn diagrams, equations carried between scenes, progress bar, step chip, 1080p60.
