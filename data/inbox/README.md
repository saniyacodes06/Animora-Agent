# Inbox: new questions for the batch pipeline

Put one JSON file per question here, named `<id>.json`. Then run `python -m jee_explainer.cli batch --all`
(from `backend/`). When a question is done, its full record goes to `data/questions/` and this file moves to
`done/`.

Only `id`, `subject`, `exam` and `text` are required:

```json
{
  "id": "physics_Adv12",
  "paper": "JEE Advanced 2026 Paper 1",
  "question_number": 12,
  "subject": "physics",
  "exam": "advanced",
  "text": "A block of mass m ...",
  "options": [{"label": "A", "text": "..."}, {"label": "B", "text": "..."}],
  "answer": {"label": "B"},
  "figure": {"present": true, "path": "data/figs/physics_Adv12.png"}
}
```

- `answer` is the official key. It is optional, but give it when you have it: the solver's answer is checked
  against it, and a wrong solve stops for review instead of becoming a wrong video.
- For a numerical question, leave out `options` and give `"answer": {"value": 2.5, "tolerance": 0.01}`.
- `difficulty`, `topics`, `steps` are filled by the pipeline. If you give them, that step is skipped (and not paid).
