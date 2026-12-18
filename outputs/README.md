# outputs

One folder per question, one subfolder per iteration: `<question>/v<N>_<date>_<what changed>/`.
Each has NOTES.md (what changed and why), and some of: script.json, scene_plan.json (with
scene_plan_repair.json when a repair ran), beats.json, gates.json, run_summary.json, timeline.json, llm_logs/
(every model call: prompt, raw reply, tokens, cost), stills/ (the last frame of each scene) and video.mp4.
Videos are git-ignored (see .gitignore); everything else is tracked.

| Folder | What |
|---|---|
| maths_Main2/v1 to v5 (2026-12-17) | Hand-written script (no LLM): first voice, then the not-boring structure, Kokoro voice, review fixes, computed ellipse |
| maths_Adv1/v1 (2026-12-18) | First real LLM run (Sonnet, v3 prompts): script and plan, no video yet |
| physics_Adv7/v1 (2026-12-18) | First video written by the LLM, Gemini voice |
| physics_Adv7/v1b (2026-12-18) | The same video, Chirp voice |
| physics_Adv7/v1c (2026-12-18) | The same video, Kokoro voice |
| physics_Adv7/v2 (2026-12-18) ⭐ Liked | New look, drawn diagrams, 1080p60, Kokoro voice, subtitles |
| _pilot/2026-12-18_v3_sonnet | Prompt pilot table and notes |
