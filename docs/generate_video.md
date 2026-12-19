# Generate video button

A student answers a question on the site. If that question has no video yet, the button after the answer is
**Generate video**. It runs the whole flow with LLM calls, then turns into **Learn with video**.

## What a new question needs

One file in `data/inbox/<id>.json` with the question, the official answer, the difficulty and the topics. No
solution steps: the solver writes those. Add `"set": "new-learning"` to list it on that page. Run `npm run dev` again in `web/` to show it on the site.

## Pages

- `#/library`: every question that has a video.
- `#/new-learning`: the new questions (6 easy, 2 hard from JEE Advanced 2026 Paper 2). When one gets its video it
  stays here and also appears in the library.

Cards are green for easy, yellow for medium and red for hard.

## What happens after the click

1. **Solve:** Sonnet solves it without seeing the official answer. If its answer does not match, the job stops.
2. **Script:** the narration, checked by gate G1.
3. **Scene plan:** the scenes, checked by gate G2.
4. **Voice and animation:** Kokoro and Manim on this machine, 1080p60.

The finished video goes to `outputs/<id>/` and the solved question to `data/questions/`.

The first three steps are the batch pipeline's live mode, one question per job (`docs/batch_pipeline.md`).
The button is `backend/src/jee_explainer/webjobs.py`; the page part is `Generate` in `web/src/App.tsx`.

## Run it

```sh
cd backend
python -m jee_explainer.cli serve --demo   # fake LLM: full flow, no network call to the LLM, no cost
python -m jee_explainer.cli serve          # real LLM calls
cd web
npm run dev                                # http://localhost:5174
```

Real calls also need `llm.locked: false` in `config/pipeline.yaml` and `OPENROUTER_API_KEY` in `backend/.env`.
While the lock is on, the button is disabled and says why.

Demo mode works in `runs/_demo/` and never touches `data/` or `outputs/`. Its video is short, low quality and has
placeholder text. It tests the flow, not the teaching.

## Money

- About Rs 3 for an easy or medium question and Rs 23 for a hard one (the 15 question run, 2026-12-19).
- One question can spend at most `web.max_usd_per_question` ($0.50), with all its retries.
- Paid answers are stored. If the render fails or the server stops, the next click goes on from there.
- A question that has a video is never generated again.

## Limits

- One video at a time; others wait in line.
- The server listens on this computer only. Before putting it online it needs login and a limit per student,
  because every click on a new question costs money.
