# Technical notes

Detailed notes from the first two phases: setup without Docker, commands, checks and run folders. Some details are older
than the current pipeline. Start with the [README](../README.md) for the overview.

Phase 1 of the pipeline in `01_MASTER_ARCHITECTURE.md`. It loads a question record, routes it to a model config, writes a narration script with one LLM call, checks the script with gate G1, and runs at most one repair round. There is no video, TTS or Manim in this phase.

```
config/            models.yaml (model IDs, prices, difficulty -> config), pipeline.yaml (target seconds, word rate)
data/questions/    final.json (list of records), or one JSON file per record
data/figs/         figure images referenced by records
backend/           Python package jee_explainer: CLI, FastAPI app, tests
frontend/          React + TypeScript run viewer (Vite)
runs/              run folders and LLM cache (git-ignored, created at runtime)
```

## Setup

Backend (Python 3.11+):

```sh
cd backend
python3.11 -m venv .venv
.venv/bin/pip install -e ".[dev]"
.venv/bin/ruff check . && .venv/bin/pytest      # offline; tests block all network access
```

Frontend (Node 20+):

```sh
cd frontend
npm install
npm run build                                   # type-checks, then builds
```

## Environment

Only one variable is used: `OPENROUTER_API_KEY`. Set it in your shell. Do not put it in a committed file. `.env.example` shows the name only.

```sh
export OPENROUTER_API_KEY=...                   # needed for real runs only; --fake needs no key
```

Before the first real run, check the model IDs in `config/models.yaml` against the live OpenRouter model list. Only then set `verified: true`. While it is `false`, every run summary is marked `models_verified: false`, and the UI and `phase1_summary.md` show UNVERIFIED.

## Question data

The working set is **12 questions** in `data/questions/final.json`: 4 JEE Advanced + 8 JEE Main, 6 per config (A: easy/medium, B: hard), 4 per subject.

- `final.json` is what the pipeline loads: `{"set": {...}, "questions": [...]}`. The `set` block records the name, counts, the Config A/B lists and the 3 questions dropped from the original 15.
- `data/questions/<id>.json` holds one record per file (same content as in `final.json`).
- `data/questions_archive/final_15.json` is the original 15-question set, kept unchanged.

`cli validate` checks every record, that `set.configs` matches the routing in `config/models.yaml`, and that each per-record file equals its record in `final.json`. To change the set, edit `final.json` (and the matching `<id>.json`), then run `validate`.

If there is no `final.json`, every `*.json` file in the folder is loaded instead (a plain list in `final.json` also works). The record schema is master document Section 3.2. Figure paths are relative to the repository root.

## CLI (run from `backend/`)

```sh
.venv/bin/python -m jee_explainer.cli validate              # validate all records, print a table
.venv/bin/python -m jee_explainer.cli route <id>            # print config and models
.venv/bin/python -m jee_explainer.cli script <id> [--fake]  # load, route, script, G1 (+ one repair) for one record
.venv/bin/python -m jee_explainer.cli script --all [--fake] # all records; also writes runs/phase1_summary.md
```

The exit code is 0 only when every requested run is `ok`. `--fake` uses a built-in fake LLM with no network or cost. It checks the plumbing, not script quality.

## UI

```sh
cd backend  && .venv/bin/uvicorn jee_explainer.api:app --reload --port 8000
cd frontend && npm run dev                      # http://localhost:5173 (proxies /api to :8000)
```

- **Questions**: every record, with its config, last run status and a Run button. Tick "Fake LLM" to run without a key.
- **Runs**: all runs, newest first. The list refreshes every 3 seconds while a run is `running`. Click a row to open it.
- **Run detail**: status, final answer, cost, remaining issues, G1 before and after repair, and the script beats.

## Run folder

```
runs/<question_id>/<run_id>/          run_id = YYYYMMDDTHHMMSS_<config>
  input.json                          record, route decision and settings used
  script.json                         first script from the model
  script_repair.json                  script after the repair round (only if repair ran); this is the final script
  logs/llm/<seq>_<stage>.json         model, prompt name/version/hash, request, response, usage, cache_hit
  gates.json                          {"G1": {"before": [issues], "after": [issues] | null}}
  run_summary.json                    status, models_verified, prompts, per-stage calls/tokens/cost/seconds, issues
```

LLM responses are cached in `runs/_cache/llm/`, keyed by SHA-256 of the model, prompt and schema version. A repeat run with the same input costs nothing and is logged with `cache_hit: true`. To force a fresh call, delete that cache folder.

## Reading `needs_review`

`needs_review` means gate G1 still found problems after the one allowed repair round. The pipeline never makes a second repair. For each issue in `run_summary.json` (and in the Run detail panel):

- `target` is the beat id (`b03`), `final_answer`, or `script`.
- `problem` names the failing check: answer, step coverage, formula coverage, word count, kind/visual enums, forbidden content, unsupported number, or beat ids.
- `fix_hint` says what would make it pass.

Check the record first. Hand-written `steps` are only partly verified. A wrong or ambiguous step, answer or formula in the record often causes the failure, and the script is not at fault. Fix the record by hand if needed, then run again. A `failed` status is different: it means a hard error (network, bad JSON from the model, bad config), and the summary issues carry the error text.

## Rendering setup (Phase 2)

Manim needs FFmpeg, cairo and pango (`brew install ffmpeg cairo pango`) and LaTeX for formulas:

```bash
brew install --cask basictex
eval "$(/usr/libexec/path_helper)"
sudo tlmgr update --self
sudo tlmgr install standalone preview doublestroke relsize fundus-calligra wasysym physics dvisvgm rsfs wasy cm-super babel-english
cd backend && .venv/bin/pip install -e ".[dev,render]"   # Manim, pinned
```

Check: `manim -qh` must render a scene that uses `MathTex`.

## Phase 2: scene plan, gate G2, Manim render

Phase 2 continues an existing run whose script passed G1. Nothing new is created; files are added to that run folder.

```sh
.venv/bin/python -m jee_explainer.cli plan <id> [--run RUN_ID] [--fake]     # scene plan agent + G2 (+ one repair)
.venv/bin/python -m jee_explainer.cli render <id> [--run RUN_ID] [--fake]   # Manim, one silent mp4 per scene
.venv/bin/python -m jee_explainer.cli plan --all                             # every question (newest passing run)
```

Without `--run`, the newest run of the question whose script passed G1 is used (a fake one with `--fake`).
In the UI, a run whose script passed shows **Plan scenes** and, once G2 passes, **Render scenes**, with the videos inline.

How it works:

1. **Beat split (code, no LLM).** A beat longer than 25 s of speech (61 words at 2.45 words/s) is cut at sentence
   ends into `b03a`, `b03b`, ... The words are kept exactly. Result: `beats.json`.
2. **Scene plan agent (1 call).** The model picks a template from the catalogue
   (`backend/src/jee_explainer/schemas/scene_catalogue.json`) and fills its parameters. It never writes code.
   Our code then sets each scene's duration (from word count) and fills `answer_reveal` from the record's answer.
3. **Gate G2.** Template exists; parameters match its schema; text fits the frame; LaTeX braces balance; graph and
   number-line points sit inside their ranges; every beat in exactly one scene, in order; each scene 2 to 25 s;
   scenes sum to the target within 8 percent. One repair round (only flagged scenes, or the whole plan for
   plan-level issues), then `needs_review`.
4. **Render (Stage 6).** For each scene our code writes `scenes/<sid>.py` (a subclass of the template with the
   parameters as JSON data) and runs `manim render -qh`. The video goes to `renders/<sid>.mp4`. Same code, template
   source, Manim version and quality means the cached video in `runs/_cache/render/` is reused. On a failure, one
   repair call (6R) gets the error and returns corrected parameters only; they are checked by G2 before the second
   render. A scene that still fails makes the run `needs_review`.

Settings are in `config/pipeline.yaml` (`scenes:`, `render:`). The scene plan model per config is
`scene_plan` in `config/models.yaml`.

Run folder additions:

```
  beats.json                 script beats after the split, with word counts
  scene_plan.json            first plan from the model (durations and answer filled by code)
  scene_plan_repair.json     plan after the repair round (only if it ran); this is the final plan
  scenes/<sid>.py            generated Manim code per scene
  renders/<sid>.mp4          silent scene video
  renders.json               per scene: ok, cache_hit, seconds, error, repaired; plus render_fixes
  logs/render/<sid>.log      Manim command and output
  gates.json                 now also {"G2": {"before": [...], "after": [...] | null}}
```

Known limits in Phase 2: scene durations are estimated from word count (2.45 words/s) until Phase 3 measures real
audio; the G2 sum check uses 8 percent instead of the master document's 5 percent until then.
