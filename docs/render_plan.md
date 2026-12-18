# Rendering plan: faster renders, better-looking videos

Status: plan, 2026-12-18. Nothing here needs an LLM call: all work runs on the scripts and scene plans the LLM
already wrote (data/scripts/physics_Adv7, maths_Adv1, and the hand-written maths_Main2). `llm.locked: true` in
config/pipeline.yaml makes sure of that.

## 1. Where we are (measured)

physics_Adv7 v1 (Sonnet script and plan, 16 scenes, 4:47):

- **Time.** The render took 3.7 min in total:
  - about 1.5 min was voice (Gemini free tier: 18 per-minute waits);
  - about 1.5 min was Manim, at -qm (720p, 30 fps).
- **Scenes run one after another.** Each one is a separate `manim` process with a fresh temporary media folder.
  That folder is thrown away afterwards, so every LaTeX formula is compiled again on every render.
- **Visual problems seen in the stills (outputs/physics_Adv7/v1_*/stills):**
  - s02 "Pivot about the corner" shows a labelled box with N and mg arrows. The question is about a cylinder
    turning over a corner, but the only diagram template we have is a free-body box, so the picture is wrong.
  - Text uses a serif font with old-style figures, so "N = 0" reads as "N = o".
  - The background is pure black and every scene has the same plain layout. Content is small, leaving large
    empty areas. Equations sit to the left of centre.
  - Each scene starts on a blank screen: hard cuts, and nothing carries over from the scene before.

## 2. What the references say

- **Manim docs, performance page.** This is the only one of the three links that loaded: Reddit and Stack
  Overflow block automated reading, so those two come from the text pasted into the chat. Manim is "still very
  unoptimized". To find what is slow, profile one scene:
  `with tempconfig({"quality": "medium_quality", "disable_caching": True}): SceneName().render()`, then run
  `python -m cProfile -o out.txt file.py` and view it with `snakeviz out.txt`.
- **Stack Overflow** (slow scene with many text lines). The answer is to preview at low quality. Our version
  of that: draft at `-ql` while iterating, and render at `-qh` only for the final video.
- **Reddit, "IDE on top of Manim".** Ideas that fit a pipeline, not only an IDE:
  - **Bake once at low resolution, keep the frames.** For us that means last-frame stills (`manim -s`) and
    draft clips to check layout, so the full render runs only once things look right.
  - **Themes as tokens.** Every colour comes from one theme file, and a check fails on low contrast.
    Restyling a whole series means changing one file.
  - **The timeline is the source of truth; the .py file is generated from it and hash-stamped.** We already
    work this way: scene_plan.json generates the scene code, and the render cache key is a hash of that code.
  - **Safe area.** Scenes are laid out inside a safe area, so one plan can produce 16:9 and 9:16 (Reels).
  - **Per-beat clips, and sound cues tied to animation types.**
  - **A shared SVG cache for text and formulas** (their `texts/<hash>.svg`).

## 3. Plan

The order is by value for effort. Every step is checked on the same three saved videos: physics_Adv7,
maths_Adv1 and maths_Main2.

### Speed

| # | Change | Why | Expected |
|---|---|---|---|
| S1 | Render scenes in parallel (process pool, workers = CPU cores - 2, config `render.workers`) | Each scene is already its own process; the scenes don't depend on each other | Manim time ~1.5 min down to ~25-30 s |
| S2 | Shared LaTeX and text cache: give every render the same `tex_dir` / `text_dir` (under runs/_cache/manim) instead of a fresh temp folder | Formulas are compiled once and reused across scenes, renders and questions | Equation-heavy scenes several times faster on re-render |
| S3 | `render --draft`: `-ql` (480p, 15 fps), plus `--stills`, which renders the last frame only (`manim -s`) | Check layout and text on all scenes in seconds, then do one final render | Stills for a whole video in ~10 s |
| S4 | Final quality `-qh` (1080p, 60 fps), made affordable by S1 and S2 | Sharper text and smoother motion | Same wall time as today's -qm |
| S5 | Profile the slowest template with the docs' tempconfig + cProfile recipe, and fix what it shows | Measure before optimizing | — |

Not doing: the OpenGL renderer (incomplete in Community 0.22, risky for a production pipeline) and a live
canvas or IDE (we generate videos, we don't hand-edit them).

### Look

| # | Change | Why |
|---|---|---|
| L1 | Theme file (`config/theme.yaml`): background (dark navy, not pure black), text, accent and role colours (given = blue, unknown = yellow, result = green, wrong = red), fonts. Every template reads it. A test checks contrast | One place to restyle; the same colour means the same role in every video |
| L2 | A sans-serif font with lining figures for Text (no more "o" for zero). Numbers and symbols inside text are drawn as math where they appear | Readability |
| L3 | Layout: a safe area, content scaled to fill it, equations centred, bigger type for short bodies | Today content is small, with empty areas |
| L4 | Continuity: an equation_build that continues the previous scene starts from the previous line (TransformMatchingTex). Short cross-fades between scenes (ffmpeg `xfade`, 0.3 s) instead of hard cuts | Feels like one explanation, not 16 slides |
| L5 | Sync to the voice: highlight each equation line, option or label when the narration reaches it. Kokoro gives word timings; for Gemini and Chirp, estimate them from word length (as animora does) | The eye follows the voice |
| L6 | New `geometry` template: drawing primitives the LLM fills in as params (points, segments, circles, arcs, angle marks, arrows, labels, hatched surfaces) and simple motions (rotate about a point, move along a path). G2 checks it like the others. Add it to the catalogue so future scene plans can use it | Fixes the box-for-a-cylinder problem; covers mechanics and coordinate geometry |
| L7 | Progress chip ("Step 3 of 6") and a thin progress bar on every scene | Orientation in a 5-minute video |
| L8 | Optional: subtitles (SRT, or burned in), soft sound cues on reveals, quiet background music | Engagement; music off by default |

L6 changes the catalogue. The saved scene plans don't use it, so for the saved videos we hand-edit only the
scenes that need it (physics_Adv7 s02, s06, s10) in data/scripts/. That edit is a plan change, not an LLM call.

### Voices on the saved scripts (no LLM)

| Voice | Command | Cost |
|---|---|---|
| Kokoro af_heart | `cli render physics_Adv7 --run 20261218T114225_B --voice kokoro` | Free, local |
| Chirp 3 HD Charon | `--voice chirp` | Free tier |
| Gemini TTS Charon | `--voice gemini` | Free tier: ~10 requests a day per key, 3 keys |

Each version goes to `outputs/<question>/v<N>_<date>_<what>/`, with notes.

## 4. Order of work

1. S1 + S2 + S3: faster renders first, so every later change is quick to check.
2. L1 + L2 + L3: theme, font, layout. Re-render the three videos and compare the stills.
3. L6: the geometry template, and the physics_Adv7 diagram scenes redone with it.
4. L4 + L5: continuity and voice sync.
5. S4: final renders at 1080p60, archived as new versions.
6. L7 and L8 if time allows.

## 5. Verification

- `pytest`, with new tests for:
  - the parallel render (same output as serial, using a fake runner);
  - the theme contrast check;
  - the geometry template drawing (shape within 5% of the intended size, like test_ellipse).
- For each step: render stills (S3) for the three saved videos and compare them with the previous version's
  stills; full render; archive in outputs/ with NOTES.md (time taken, what changed).
- `llm.locked: true` stays on the whole time. A render repair that would need the model ends as needs_review,
  and nothing is sent.

## 6. Status (2026-12-18)

| Item | Status | Where |
|---|---|---|
| S1 parallel scenes | Done. `render.workers: 6` in pipeline.yaml | `runs.py` execute_render |
| S2 shared LaTeX/text cache | Done. One folder per pool worker under `runs/_cache/manim/` | `stages/render.py` _shared_dirs_cfg |
| S3 stills and draft | Done. `render --stills` (last frame of every scene in about 10 s), `render --quality l` | `cli.py`, `runs.py` execute_stills |
| S4 final 1080p60 | Done. `render --quality h` | |
| L1 theme | Done. Navy background, role colours, contrast test | `templates/theme.yaml`, `tests/test_theme.py` |
| L2 font | Done. Segoe UI on this laptop (Inter first if installed); 0 no longer looks like o | theme.yaml `fonts` |
| L3 layout | Done. Equations centred and scaled up to fill the area | `Template.place(grow=)` |
| L4 continuity | Done, simpler than planned. The previous scene's last equation starts the next equation scene (dimmed). Scenes dip to the background for 0.3 s; the progress bar stays. No ffmpeg xfade: it would re-encode the video and shift the audio | `with_context`, `Template.construct` |
| L5 sync | Partly. Lines and text appear across the scene's beats (beat start times from the audio). Word-level sync needs word timings, which Gemini and Chirp do not give | `Template.reveal_times` |
| L6 geometry template | Done. Surfaces, circles (rolling spoke), lines, arrows, dots, arcs, angles; move and rotate. physics_Adv7 s02, s06 and s10 hand-edited to use it (no LLM) | `GeometryScene`, catalogue, G2 checks |
| L7 progress | Done. Bar along the bottom, "Step k of N" chip | `Template.progress` |
| L8 subtitles | Done as `renders/preview.srt` next to the video (players load it). Not burned in | `runs.py` subtitles |
| L8 sound cues, music | Not done. Needs licensed audio files; say which, and they can be mixed in with ffmpeg | |
