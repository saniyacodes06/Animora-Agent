# Animora Batch Pipeline

One command takes raw JEE questions and does all the thinking work for them: tag, solve, write the script,
plan the scenes. Every model call goes through Anthropic's **Message Batches API**, which costs half the normal
price. After that, `make` renders the videos on the laptop as before.

Status: built and tested against a fake API. **It has never sent a real request.** It needs an
`ANTHROPIC_API_KEY` and `llm.locked: false` to do that (see "How to run").

## Why "pipeline" and not "agent"

An agent decides its own next step: it runs a tool, looks at the result, and chooses what to do next, in a
loop, until it thinks it's done. This isn't that. **Our code fixes the order** (tag, solve, script, plan), the
model fills in one step at a time, and our gates decide pass, repair or retry. That's an automated workflow.

Batching fits it for the same reason: a batch answer takes up to an hour, so it only works when the steps are
known in advance. A real agent goes back and forth many times and would take hours in batch mode.

If we ever add an agent, the best place is the solver: give it a Python/SymPy tool so it can check its own
answer and re-solve. That one would use the normal API, not batches.

## How we got here

1. We made 12 videos. The script and scene plan came from the LLM (Haiku for easy/medium, Sonnet for hard)
   through OpenRouter, but the **steps, answer, topics and difficulty were typed by hand** into each question.
2. We looked at the real cost in our logs: ₹64 for 58 calls. About ₹1.4 a question on Haiku, ₹21–24 on Sonnet,
   and ₹9.44 thrown away on Haiku calls that got cut off.
3. Question: what would 15 new questions (5 per subject, mixed difficulty) cost if the model did everything,
   including the hand-typed parts? And could we pay less?
4. Answer: add two steps in front (a **tagger** and a **solver**), and send everything as batches. Anthropic's
   batch API is 50% off. OpenRouter has no batch discount, so this talks to Anthropic directly.

## How it works

The pipeline has steps that depend on each other: you can't write the script before the solve is done. A
batch is one-shot (send a pile of requests, get a pile of answers back later). So the pipeline works in rounds:

```
round 1:  tag + solve for every question        -> one batch
round 2:  script for every question             -> one batch
round 3:  script repairs + scene plans          -> one batch
round 4:  scene plan repairs, retries           -> one batch (often empty, then we're done)
```

The trick that keeps this small: **the normal pipeline code runs unchanged.** It talks to a `ReplayClient`
instead of OpenRouter. If the answer to a call is already stored, it gets it back. If not, the call is written
down and that question stops for this round. All written-down calls go out as one batch, the answers get
stored, and everything runs again, one step further. Same gates (G1, G2), same repairs, same run folders.

Nice side effects:
- **Resumable.** Every answer is saved. Stop it, run the same job again, nothing is paid twice. If it stops
  while a batch is still running, it waits for that batch instead of sending a new one.
- **Questions don't wait for each other's failures.** A question that fails a gate gets a fresh try in the next
  round (up to `attempts`), while the others move on.

### The two new steps

| step | model | what it writes | how it's checked |
|---|---|---|---|
| tag | Haiku 5.5, thinking off | 2–4 topics (chapter first), difficulty, figure description | topics are 2–4 short names; difficulty is easy/medium/hard |
| solve | Sonnet 5.5, effort high | 3–8 steps, formulas, answer | the answer has the right form; **if there's an official key, it must match** |

The solver never sees the official key. When the two disagree after the retry, the question stops at "needs
review" instead of turning into a wrong video. Without a key the solver's answer is used, with a note in the
record. The solver is on Sonnet for every question, even easy ones: every later step trusts its steps.

Script and scene plan use the same routing as before (`config/models.yaml`). The difficulty now comes from the
tagger, unless a human already set one.

## Where things are

```
config/batch.yaml                       models, prices, step settings, poll time
data/inbox/<id>.json                    new questions go here (format: data/inbox/README.md)
data/inbox/done/                        moved here once their record is written
backend/src/jee_explainer/batch/
  batch_api.py                          submit / wait / results over HTTP (no SDK)
  replay.py                             the answer store, ReplayClient, request body, batch cost
  intake.py                             tag and solve: prompts, checks, building the question record
  runner.py                             the rounds, resume, moving finished runs, report.md
backend/src/jee_explainer/prompts/batch/ tag and solve prompts (system + user)
backend/tests/test_batch.py             end to end against a fake Anthropic server
runs/_batch/<job>/                      one folder per job: answers/, round_NN.jsonl, batches.json, report.md
```

Finished runs land in `runs/<id>/<run_id>/` like any other run, so `make` picks them up.

## How to run

```bash
cd backend
# 1. See what it would send and roughly what round 1 costs. Sends nothing.
.venv/Scripts/python.exe -m jee_explainer.cli batch --all --dry-run

# 2. For real: put ANTHROPIC_API_KEY=... in backend/.env (gitignored, never commit it),
#    set llm.locked: false in config/pipeline.yaml, then:
.venv/Scripts/python.exe -m jee_explainer.cli batch --all --job batch1

# 3. Stopped half way? Same command with the same --job continues.
# 4. Render what came out ok (report.md prints this line):
.venv/Scripts/python.exe -m jee_explainer.cli make <ids>
```

You can also give ids of questions already in `data/questions/`: then only script and plan are run. (For our
first 12, `make` still prefers the saved scripts in `data/scripts/<id>/`; delete those to use the pipeline's run.)

## What it costs

Token counts are averages from our own runs (`runs/*/logs/llm`, Dec 2026), with the cut-off calls left out.
Prices from Anthropic's pricing page (19 Dec 2026), batch = half. ₹95 per dollar. Repairs are counted as
happening half the time, which is about what we saw.

Batch price per million tokens: Haiku 5.5 $0.05 in / $0.25 out. Sonnet 5.5 $1 in / $5 out.

| step | tokens in / out | easy, medium (Haiku) | hard (Sonnet) |
|---|---|---|---|
| tag (always Haiku) | 1.2k / 0.3k | ₹0.01 | ₹0.01 |
| solve (always Sonnet) | 1.5k / 5k | ₹2.52 | ₹2.52 |
| script | 3.4k / 6k (Sonnet 12k) | ₹0.16 | ₹6.03 |
| scene plan | 8.9k / 4.2k (Sonnet 7.8k / 1.6k) | ₹0.14 | ₹1.50 |
| repairs, half the time | | ₹0.13 | ₹0.74 |
| **one question** | | **≈ ₹3** | **≈ ₹11** |

**15 questions, 5 per subject, 10 easy/medium + 5 hard: about ₹84 with batches, about ₹167 without.**

- Most of the money is the solver and Sonnet's script, and it's nearly all **output** tokens. Prompt caching
  (which the pipeline does turn on, 1 hour) only makes input cheaper, so it saves little here.
- A question with a picture adds ~1,600 input tokens to tag and solve: under ₹0.20.
- Voice (Kokoro) and render (Manim) run on the laptop: ₹0, about 3–4 minutes a video.
- The dry run prints its own estimate for round 1. Later rounds depend on what comes back.

## Time

Each round is one batch. Anthropic says most batches finish within an hour, and the limit is 24 hours. With
3–4 rounds, plan for **1 to 4 hours** for the whole set, versus ~10 minutes the old way (parallel calls). You
pay half and wait longer. The command polls every 60 s and can be stopped and restarted safely.

## Not done yet / watch out

- **Never run for real.** The request format follows Anthropic's docs from 19 Dec 2026 (model ids
  `claude-haiku-5-5`, `claude-sonnet-5-5`, `thinking`, `output_config.effort`, 1-hour cache). The first real
  job should be one or two questions, to check it before sending 15.
- `temperature` is only sent when thinking is off (Haiku). Sonnet 5.5 can't turn thinking off.
- The solver's math isn't checked by code yet (SymPy is on the to-do list). The official key is the safety net,
  so give it whenever you have it.
- Render is still a separate `make` command, run on the laptop.
