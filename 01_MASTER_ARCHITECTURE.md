# JEE Explainer Video Pipeline: Master Architecture Document

Status: Draft v0.1 (planning reference, no code yet)
Scope: Phase-wise plan for turning one JEE question (with its explanation) into a short narrated explainer video (3 to 5 minutes, 16:9) using Manim for the visuals.
Origin: Planning discussions in this project. The old Animora repo (saniyacodes06/animora) was read for reusable technical choices only. This pipeline is a new repo built from scratch.

---

## 1. Purpose and non-goals

### 1.1 Purpose
- Take a JEE question that already has its answer and worked steps, and produce a narrated MP4 that explains it.
- Output includes: formulas, diagrams, step-by-step reasoning, narration, and synced subtitles.
- Run cost-conscious: two model configurations (budget and quality), chosen per question.
- Keep every run inspectable: each stage writes its input, output, cost and gate results to disk.

### 1.2 Non-goals (for now)
- No question extraction from PDFs in the main path. Extraction is an offline benchmark only (Section 9).
- No solver agent in the main path. The answer and steps come from the input JSON.
- No tagging agent in the main path. Difficulty comes from the input JSON.
- No web research, no user accounts, no web UI, no multi-tenant queue (those belong to the later Animora product).
- No Hindi narration in the first milestone. Language is a config value, added in a later phase.

### 1.3 Long-term product link
The pipeline is the engine for "Animora" (AI explainer video platform). The new repo is designed so the same stages can later run behind an API and queue. This is out of scope for now.

---

## 2. Glossary

| Term | Meaning |
|---|---|
| Question record | One JSON object per question: id, subject, text, options, answer, steps, difficulty, figure, etc. |
| Script | Narration text split into scenes/beats, each with a visual intent. Produced by the Script agent. |
| Scene plan | Machine-readable spec of each scene (what Manim draws, timing, on-screen text). Produced by the Scene plan agent. |
| Beat | One narration unit tied to one scene. |
| Config A (budget) | Cheap model set. Used for easy and medium questions. |
| Config B (quality) | Stronger model set. Used for hard questions. |
| Gate | A deterministic code check after an LLM stage. Returns pass or a list of issues. No LLM. |
| Repair | A second LLM call that fixes only the beats or scenes flagged by a gate. |
| Run | One execution of the pipeline for one question, stored in `runs/<question_id>/<run_id>/`. |
| Visual QC | A vision-model call that checks rendered frames against the scene plan. |

---

## 3. Inputs

### 3.1 Source of truth
The question set is stored as JSON. Source: the 15-question set (5 per subject: Maths, Physics, Chemistry) built from JEE Main 2nd April 2026 Shift 1 and JEE Advanced 2026 Paper 1.

Records live in `data/questions/` (one file per question, plus a combined `final.json`).

### 3.2 Question record schema (v1)

```json
{
  "id": "phy_main_32",
  "paper": "JEE Main 2026 (2 Apr, Shift 1)",
  "question_number": 32,
  "subject": "physics",
  "exam": "main",
  "difficulty": "easy | medium | hard",
  "difficulty_source": "human | tagger",
  "text": "Exact question text from the source paper.",
  "options": [ {"label": "A", "text": "..."}, {"label": "B", "text": "..."} ],
  "answer": {"label": "B", "value": null},
  "steps": [
    "Step 1 text (one idea per item)",
    "Step 2 text"
  ],
  "formulas": ["F = ma", "v^2 = u^2 + 2as"],
  "figure": {"present": true, "path": "data/figs/q32.png", "description": "Pulley with two masses"},
  "text_source": "source_pdf | rewritten",
  "notes": ""
}
```

Rules for the schema:
- `answer.label` is required for MCQ. `answer.value` is used for numerical-answer questions (with tolerance in `answer.tolerance`, optional).
- `steps` must contain the worked solution, not only the final answer.
- `difficulty` is set by a human for the first 15 records. The tagger is not in the main path.
- `text` must match the source wording. If a text is rewritten, `text_source` is `rewritten` and `notes` says why.

### 3.3 Validation of input
Before any LLM call, the loader checks:
- All required fields exist and have the right type.
- `answer.label` is one of the option labels.
- `steps` is non-empty.
- Figure path exists if `figure.present` is true.
- `id` is unique in the set.

A record that fails is rejected with a list of errors. The pipeline never sends a broken record to an LLM.

---

## 4. Pipeline flow (main path)

### 4.1 Overview

```
Question JSON
   |
   v
[0] Load + validate ----------------------------- (0 LLM)
   |
   v
[1] Config router (difficulty -> A or B) -------- (0 LLM)
   |
   v
[2] Script agent ------------------------------- (1 LLM call)
   |
   v
[G1] Script gate (answer, steps, formulas) ----- (0 LLM)
   |   fail -> [2R] Script repair (only flagged beats, 0 or 1 call)
   v
[3] Scene plan agent --------------------------- (1 LLM call)
   |
   v
[G2] Scene gate (schema, timing, Manim-safe) --- (0 LLM)
   |   fail -> [3R] Scene repair (only flagged scenes, 0 or 1 call)
   v
[4] Narration + TTS with word timestamps ------- (0 LLM, TTS service)
   |
   v
[5] Scene timing sync (audio length -> scene length) (0 LLM)
   |
   v
[6] Manim render per scene --------------------- (0 LLM)
   |   fail -> [6R] Re-render once with fixed code (0 or 1 LLM call per failed scene)
   v
[7] Visual QC (sample frames) ------------------ (1 vision LLM call)
   |   fail -> flagged scenes go to [6R] once
   v
[8] Assembler (FFmpeg: concat, mux audio, burn subtitles) (0 LLM)
   |
   v
Output: video.mp4 + subtitles.srt + run_summary.json
```

### 4.2 Decision points

| Decision | Yes | No |
|---|---|---|
| Is the record valid? (step 0) | Continue | Stop, write error report |
| Which config? (step 1) | Difficulty easy or medium: Config A. Hard: Config B. | (always decided) |
| Does the script gate pass? (G1) | Continue to scene plan | Repair flagged beats once, re-gate. If still failing, mark run `needs_review` and stop |
| Does the scene gate pass? (G2) | Continue to TTS | Repair flagged scenes once, re-gate. If still failing, `needs_review` |
| Does a scene render? (6) | Continue | Re-render once with fixed Manim code. If it fails again, `needs_review` |
| Does visual QC pass? (7) | Continue to assembly | Re-render flagged scenes once. If still failing, `needs_review` |

### 4.3 What the main path does not do
- No PDF parsing.
- No solver call (the answer is in the record).
- No tagging call (difficulty is in the record).
- No web search.

These three are removed from the main path. Extraction is kept as an offline benchmark (Section 9).

---

## 5. Stage specifications

Each stage has: input, output, LLM calls, gates, failure handling.

### 5.1 Stage 0: Load and validate
- Input: path to one question record, or the combined set.
- Output: validated record object, or error list.
- LLM calls: 0.
- Failure: stop before any cost is incurred.

### 5.2 Stage 1: Config router
- Input: validated record.
- Output: `config_name` (A or B) and the resolved model IDs for each stage.
- Rule: `difficulty` easy or medium goes to A; hard goes to B. The mapping lives in `config/models.yaml`, not in code.
- LLM calls: 0.

### 5.3 Stage 2: Script agent
- Input: the record's `text`, `options`, `answer`, `steps`, `formulas`, `figure.description`, and the target duration (default 180 seconds, range 180 to 300).
- Output: `script.json` (Section 8.1).
- Rules given to the model:
  - Narration follows `steps` in order. It may not add a step that is not in `steps`, except a one-line recap or hook.
  - Each formula in `formulas` must appear in the script at least once when it is used.
  - The final stated answer must equal `answer.label` (MCQ) or `answer.value` within tolerance.
  - Words per second target: 2.3 to 2.6 (for the TTS voice chosen).
  - Each beat has one visual intent from an allowed list (Section 8.3).
- LLM calls: 1 (structured JSON output).
- Gate G1 runs after this stage (Section 6.1).

### 5.4 Stage 3: Scene plan agent
- Input: `script.json` and the allowed scene catalogue (Section 8.3).
- Output: `scene_plan.json` (Section 8.2).
- Rules:
  - One scene per beat unless two beats share one visual.
  - Each scene has a fixed `template` from the catalogue, and only the allowed parameters for that template.
  - No free-form Manim code from the model. The model chooses templates and fills parameters. Manim code is generated from templates by our code.
- LLM calls: 1.
- Gate G2 runs after this stage.

### 5.5 Stage 4: Narration and TTS
- Input: `script.json` narration text per beat.
- Output per beat: `audio/beat_<n>.mp3` (or wav) and a word-timing list `timings/beat_<n>.json` with start and end time per word.
- TTS choice (to be confirmed in Phase 3): edge-tts (free, unofficial, has word boundary events) or a paid engine (Gemini TTS, ElevenLabs) if quality or licence needs it.
- Voice names for Hindi and Marathi must be verified before use.
- LLM calls: 0.
- Cache: keyed by SHA-256 of (text, voice, speed). Written atomically (temp file then rename).

### 5.6 Stage 5: Timing sync
- Input: scene plan and audio durations.
- Output: `timeline.json` with each scene's start, end, and the audio that plays in it.
- Rule: scene duration = audio duration of its beats + a fixed pause (default 0.8 seconds). Manim animation runs are then fitted to this duration (animation run_time set to the scene duration, or the scene waits at the end).
- LLM calls: 0.

### 5.7 Stage 6: Manim render
- Input: `scene_plan.json` and `timeline.json`.
- Code generation: `templates/*.py` in the repo. Each template is a Manim Scene class that takes parameters from the plan. Code is generated per scene, then rendered:
  `manim -qh scenes/<scene_id>.py <SceneClass> -o <scene_id>.mp4`
- Output: `renders/<scene_id>.mp4` (silent).
- LLM calls: 0 normally. On a failure, one repair call (6R) gets the traceback and the template parameters, and returns corrected parameters (not free code). Max one repair per scene.
- Requirements: LaTeX installed for MathTex; Manim version pinned in `pyproject.toml`.

### 5.8 Stage 7: Visual QC
- Input: 3 to 5 sampled frames per scene (first, middle, last), plus the scene plan entry for that scene.
- Question to the vision model: does the frame show the intended elements, with no overlapping text, no clipped text, and correct formulas.
- Output: `qc/<scene_id>.json` with pass or fail and reasons.
- LLM calls: 1 vision call per scene. To save cost, one call can cover a scene with all sampled frames as a grid image. Decision in Phase 4.

### 5.9 Stage 8: Assembler
- Input: rendered scene videos, beat audio, timeline.
- Steps (FFmpeg):
  1. Concatenate the scene videos in order (`-f concat`).
  2. Build one audio track from beat audio at the timeline offsets.
  3. Mux the video and the audio, using `-shortest` so lengths match.
  4. Build `subtitles.srt` from word timings and burn it in (`-vf subtitles=subtitles.srt`), or ship it as a separate track.
- Output: `final/<question_id>_<config>.mp4`, `subtitles.srt`, `run_summary.json`.

---

## 6. Gates (deterministic checks)

Gates run in code, never with an LLM. Each gate returns a list of issues with a `target` (beat or scene id), a `problem`, and a `fix_hint`.

### 6.1 Gate G1: Script gate
- Final answer matches `answer` (label or value within tolerance). This is the answer check.
- Every step in `steps` is covered, in order (matched by a keyword or ID mapping in the script).
- Every formula in `formulas` appears when relevant.
- No forbidden content: no links, emails, phone numbers, or leaked prompt text (old Animora `scrub` idea).
- Word count within the target range (+/- 8 percent).
- Each beat has a valid visual intent from the catalogue.
- Numbers in the script that are not in the record (`text`, `steps`) are flagged. Derived numbers must be shown in a step.

### 6.2 Gate G2: Scene gate
- Each scene uses an existing template and only allowed parameters.
- Text length fits the frame (estimated character count per line; limit set per template).
- No scene shorter than 2 seconds or longer than 25 seconds.
- Scene durations sum to the target within 5 percent.
- Every beat is covered by exactly one scene.

### 6.3 Gate G3: Output gate
- Final video duration within target range.
- Subtitle file has one cue per beat at least.
- Audio present and not silent.
- Answer shown on screen at least once (in the final scene).

---

## 7. Config A and Config B

### 7.1 Principle
Use the cheapest model set that passes gates. Harder questions get the stronger set from the start, to avoid paying for failed attempts.

### 7.2 Routing rule
| Difficulty | Config | Script agent | Scene plan agent | Visual QC |
|---|---|---|---|---|
| easy | A | Budget model | Budget model | Budget vision model |
| medium | A | Budget model | Budget model | Budget vision model |
| hard | B | Quality model | Quality model | Quality vision model |

Exact model IDs live in `config/models.yaml`. Candidate models (from the OpenRouter catalogue review, prices per million tokens input/output, to be re-checked on the day of use):
- Budget text: DeepSeek V4 Flash (about $0.046 / $0.27), Claude Haiku 5.5 ($0.10 / $0.50 as listed), GPT-6 Luna ($0.10 / $0.50).
- Quality text: Claude Sonnet 5.5 ($2 / $10).
- Vision: to be chosen in Phase 4 by a small test on 3 scenes.

Rupee conversion used in cost tables: 1 USD = Rs 95 (working assumption, re-check before any budget decision).

### 7.3 Config split for the 15 questions (proposal, not confirmed)
- Config B (hard): Maths Main Q17, Physics Adv Q3, Physics Main Q36, Physics Main Q41, Chemistry Adv Q2, Chemistry Adv Q9.
- Config A (easy and medium): Maths Main Q3, Maths Main Q10, Physics Main Q32, Physics Main Q39, Chemistry Main Q54, Chemistry Main Q55.
- Spares: Maths Adv Q2, Maths Main Q14, Chemistry Main Q74.

This split is a proposal and must be confirmed by the owner.

---

## 8. Data contracts

### 8.1 `script.json`

```json
{
  "question_id": "phy_main_32",
  "config": "A",
  "target_seconds": 180,
  "final_answer": {"label": "B", "value": null},
  "beats": [
    {
      "id": "b01",
      "kind": "hook | setup | step | formula | check | answer | recap",
      "narration": "Spoken text for this beat.",
      "on_screen": "Short text or formula to show",
      "visual": "diagram_free_body | equation_build | graph_line | text_card | ...",
      "step_ref": 1,
      "formula_refs": ["F = ma"],
      "word_count": 42
    }
  ]
}
```

### 8.2 `scene_plan.json`

```json
{
  "question_id": "phy_main_32",
  "scenes": [
    {
      "id": "s01",
      "beat_ids": ["b01"],
      "template": "text_card",
      "params": {"title": "...", "body": "..."},
      "duration_hint_seconds": 8
    }
  ]
}
```

### 8.3 Visual catalogue (v1, to grow in Phase 2)
- `text_card`: title and body text.
- `equation_build`: MathTex, built term by term.
- `diagram_free_body`: a box with labelled arrows (forces).
- `graph_line`: axes and one or two curves with labels.
- `number_line` (for ranges and inequalities).
- `grid_table` (for option comparisons).
- `answer_reveal`: options list with the correct one highlighted.

Each template has a parameter schema. The gate rejects anything outside it.

### 8.4 `timeline.json`

```json
{
  "question_id": "phy_main_32",
  "total_seconds": 176.4,
  "scenes": [
    {"id": "s01", "start": 0.0, "end": 8.1, "audio": "audio/beat_01.mp3"}
  ]
}
```

### 8.5 `run_summary.json`

```json
{
  "run_id": "2026-12-16T10-00-00_phy_main_32_A",
  "question_id": "phy_main_32",
  "config": "A",
  "status": "ok | needs_review | failed",
  "stages": [
    {"name": "script", "calls": 1, "tokens_in": 0, "tokens_out": 0, "cost_usd": 0.0, "seconds": 0.0, "gates": {"G1": "pass"}}
  ],
  "total_cost_usd": 0.0,
  "total_cost_inr": 0.0,
  "output": "final/phy_main_32_A.mp4",
  "issues": []
}
```

---

## 9. Extraction track (offline benchmark)

### 9.1 Why it exists
The owner wants to keep the option of pulling questions straight from a PDF. The question set is currently hand-built from the PDFs. The extraction track checks whether automatic extraction would be good enough, without adding a step to the main path.

### 9.2 Two extractors
- Docling (no LLM): layout parse, text and tables. Output compared to ground truth.
- Direct LLM (vision, one call per page): the model returns the question JSON directly.

### 9.3 Scoring (rule-based, no LLM judge)
Per question:
- Options count matches the ground truth.
- Answer key matches (where a key exists in the paper).
- Figure found when `figure.present` is true.
- Formula fidelity: normalised string match of formulas against ground truth.
- Text similarity (normalised, character level) against the source text.

The winner per question type is recorded in a benchmark report. Loser output is kept in logs.

### 9.4 Relation to main path
The main path does not depend on extraction. If the benchmark shows one extractor wins clearly, extraction can be added as an input option in a later phase. Until then, the human-validated JSON is the input.

---

## 10. Cost model

### 10.1 LLM calls per video
- Pre-made JSON, normal run: about 2 text calls (script, scene plan) plus 1 to 15 vision calls (QC, depending on whether QC is per scene or grid), plus 0 to 1 repair call per failed scene.
- New question without JSON (for reference only, not in main path): about 6 text calls plus about 1 per PDF page.

### 10.2 Cost tracking
Every LLM call writes tokens and cost to the run log. Cost figures in INR use the Rs 95 assumption (Section 7.2) until re-checked.

### 10.3 Targets (to validate in Phase 7)
- Config A video: aim under Rs 2 per video in LLM cost.
- Config B video: aim under Rs 15 per video in LLM cost.
These are targets, not promises. The run logs decide.

---

## 11. Logging, caching and failure handling

### 11.1 Run folder layout

```
runs/<question_id>/<run_id>/
  input.json
  script.json
  scene_plan.json
  timeline.json
  audio/
  timings/
  renders/
  qc/
  final/
  logs/
    llm/            (one file per call: prompt hash, request, response, usage)
    gates.json
  run_summary.json
```

### 11.2 Caching
- LLM call cache: keyed by SHA-256 of the full prompt plus model ID. A repeat with the same input returns the cached response, and the run log marks it `cache_hit`.
- TTS cache: keyed by SHA-256 of (text, voice, speed). Atomic write.
- Manim render cache: keyed by SHA-256 of the scene's generated code. Same code means same video.

### 11.3 Failure handling
- Every stage is idempotent: re-running a stage with the same input reuses the outputs.
- A failed stage never deletes earlier outputs.
- Status values: `ok`, `needs_review` (a gate still failing after repair), `failed` (a hard error).
- A `needs_review` run is never assembled into a final video automatically.

### 11.4 Reuse from Animora (technical ideas only)
- Gate after each LLM stage, repair only for flagged items (Animora `chain.py`, `gates.py`).
- Per-run summary with calls, cost and timings (Animora `summary.json`).
- Prompt-hash response cache, and atomic cache writes (Animora `cache.py`, `narration.py`).
- Scene spec as data with a schema check (Animora template `manifest.json` and scene JSON).
- Tests with a fake LLM and a fake TTS.
- Not reused: Remotion (we use Manim), Postgres queue (not needed until the product stage), web research, Clerk, GCS.

---

## 12. Proposed repo layout

```
jee-explainer/
  README.md
  pyproject.toml
  config/
    models.yaml          (Config A and B model IDs, prices, timeouts)
    pipeline.yaml        (target seconds, words-per-second, pauses, retry limits)
  data/
    questions/           (one JSON per question + final.json)
    figs/                (figure crops)
  src/jee_explainer/
    load.py              (Stage 0, validation)
    route.py             (Stage 1, config router)
    llm/                 (provider wrapper, cache, cost log)
    stages/
      script.py          (Stage 2)
      scene_plan.py      (Stage 3)
      tts.py             (Stage 4)
      timing.py          (Stage 5)
      render.py          (Stage 6)
      qc.py              (Stage 7)
      assemble.py        (Stage 8)
    gates/
      script_gate.py     (G1)
      scene_gate.py      (G2)
      output_gate.py     (G3)
    templates/           (Manim scene templates)
    prompts/             (versioned prompt text files)
    schemas/             (JSON schemas for every data contract)
  extraction/            (offline benchmark, Phase 6)
  tests/
  runs/                  (git-ignored)
```

Prompts are versioned text files. A prompt change means a new prompt version in the run summary.

---

## 13. Phases

Each phase has a goal, deliverables, and an exit criterion. A phase is done only when its exit criterion is met on at least 3 real questions (or all 15 where stated).

### Phase 0: Setup and decisions
- Goal: a working environment and the open decisions answered.
- Deliverables:
  - Repo created with the layout in Section 12.
  - Python environment, Manim installed, LaTeX installed, FFmpeg installed.
  - OpenRouter API key set in environment variables (never in code or in the repo).
  - Confirm the Config A and B split (Section 7.3).
  - Re-check the USD to INR rate.
  - Confirm the TTS engine for Phase 3.
- Exit criterion: `manim -qh` renders a sample scene with a formula, and one OpenRouter call returns JSON.

### Phase 1: Input contract, script agent, script gate
- Goal: from a question record to a validated `script.json`, with no video.
- Deliverables:
  - Loader and validator (Stage 0), with unit tests for bad records.
  - Config router (Stage 1) reading `config/models.yaml`.
  - Script agent (Stage 2) with versioned prompt.
  - Script gate G1, including the answer check.
  - Run folder and `run_summary.json` for this stage.
  - LLM cache and cost log.
  - Fake LLM for tests.
- Exit criterion: all 15 records produce a script that passes G1, or a `needs_review` status with a clear reason. Answer check passes on every record that passes G1.

### Phase 2: Scene plan agent, scene gate, Manim templates
- Goal: from `script.json` to a scene plan, and a first rendered silent scene.
- Deliverables:
  - Scene catalogue v1 (Section 8.3), with parameter schemas.
  - Scene plan agent (Stage 3) and gate G2.
  - Manim templates for the catalogue, one scene class per template.
  - Render stage (Stage 6) for one scene at a time, with the render cache.
- Exit criterion: 3 questions render all their scenes with no errors, and G2 passes.

### Phase 3: Narration, TTS and timing sync
- Goal: audio per beat with word timings, and a timeline.
- Deliverables:
  - TTS stage (Stage 4) with word timings and atomic cache.
  - Timing sync (Stage 5) producing `timeline.json`.
  - Narration pause and scene fitting rules.
- Exit criterion: audio length matches the timeline for 3 questions, and word timings line up with the spoken words in a manual check.

### Phase 4: Visual QC and assembly
- Goal: a complete MP4 with subtitles and a QC report.
- Deliverables:
  - Visual QC (Stage 7) with the chosen vision model.
  - Assembler (Stage 8) with FFmpeg concat, mux and subtitles.
  - Output gate G3.
  - Re-render path for QC-flagged scenes (once).
- Exit criterion: 3 full videos (one per subject) pass G3 and are watched through once with no overlapping text or clipped formulas.

### Phase 5: Batch run and config routing
- Goal: all 15 questions through the pipeline, with Config A and B.
- Deliverables:
  - Batch runner with a summary table (status, cost in USD and INR, duration per question).
  - Config routing verified on the 15 records.
- Exit criterion: 15 videos or `needs_review` reports, and a cost table from real runs.

### Phase 6: Extraction benchmark (offline)
- Goal: measure Docling against direct LLM extraction on the source PDFs.
- Deliverables:
  - Extraction runner for both methods.
  - Rule-based scorer (Section 9.3).
  - Benchmark report with a per-question table.
- Exit criterion: a written winner per question type, and a decision on whether extraction joins the main path.

### Phase 7: Quality, cost and packaging
- Goal: reliable and cost-known pipeline ready for the next product step.
- Deliverables:
  - Cost report against the targets in Section 10.3.
  - Tests for every gate and stage (fake LLM and fake TTS).
  - Runbook in README: how to run one question, a batch, and how to read `needs_review`.
  - Decision record: is Hindi narration the next step?
- Exit criterion: test suite green, runbook followed by a second person without help.

---

## 14. Testing approach
- Unit tests: loader, router, every gate (with good and bad fixtures), timing math, cache keys.
- Stage tests with a fake LLM that returns fixed JSON, and a fake TTS that returns silent audio of a known length.
- Integration test: one question end to end with real LLM and real TTS, marked as slow and skipped by default.
- Manual check after Phase 4: watch each final video.

---

## 15. Open decisions (to close in Phase 0)
1. Confirm Config A and B split for the 15 questions.
2. Choose the TTS engine (edge-tts, Gemini TTS, or ElevenLabs).
3. Choose the vision model for QC, and whether QC is per scene or per grid image.
4. Confirm target video length (3 to 5 minutes) and words-per-second.
5. Confirm the visual catalogue v1 (Section 8.3).
6. Language for narration in the first milestone (English recommended).
7. Confirm that the worked steps in the 15 records are verified against the answer keys before rendering. Some steps were written by hand and are checked only in part (Physics Adv Q4 key is ambiguous and is not in the set).

---

## 16. Risks

| Risk | Effect | Mitigation |
|---|---|---|
| Model writes a wrong final answer | Wrong video | G1 answer check, rule-based |
| Model adds steps not in the record | Wrong maths in video | G1 step coverage check; narration limited to record steps |
| Manim code breaks on a new template | Render fails | Templates tested in Phase 2; repair once; `needs_review` |
| LaTeX missing on a machine | MathTex fails | Phase 0 check |
| Formulas render badly | Unreadable video | Visual QC; template parameter limits |
| TTS voice unavailable for a language | No audio | Verify voice names in Phase 3 before use |
| Unofficial TTS endpoint changes | Stage 4 fails | Keep a paid fallback engine in config |
| OpenRouter prices change | Cost tables wrong | Re-check prices on run day; cost comes from response usage |
| Rs 95 rate wrong | INR costs wrong | Re-check in Phase 0 |
| Licence limits of other tools | Commercial use blocked | Use Manim (MIT) and FFmpeg; avoid licence-restricted template repos |

---

## 17. Glossary of files (quick reference)
- `config/models.yaml`: model IDs per config and stage.
- `config/pipeline.yaml`: durations, pauses, retry limits.
- `src/jee_explainer/prompts/script_v1.txt`: script prompt, version 1.
- `src/jee_explainer/schemas/script.schema.json`: script contract.
- `src/jee_explainer/gates/script_gate.py`: G1.
- `runs/`: all run outputs, git-ignored.

---

Document owner: project owner (to fill in)
Last changed: this draft. Update the status line and the phase table as phases close.
