# maths_Adv1 v1 (2026-12-18): first real LLM run, Sonnet 5.5, v3 prompts

No video yet: script and scene plan only.

- Script (llm_logs/01): G1 passed first try. 21 beats, 756 words (range 698 to 772). In 3298 tokens,
  out 11887 (mostly reasoning, effort medium): $0.126.
- Scene plan, round 1 (llm_logs/02, 03), before the fixes: G2 failed, and the repair failed too.
  - s20 was 26 s, over the 25 s limit then in force.
  - s18 was a second answer_reveal, used for step 3's result.
  - The repair returned changed scenes by id only, so it could not split a scene, and it dropped beat b21.
- Fixes, the same day:
  - a scene may be 45 s (beats are still split at 25 s);
  - the v3 plan repair returns the whole plan;
  - the prompt says answer_reveal only holds the options and the answer beat.
- Scene plan, round 2 (llm_logs/04, 05): the first try still had a second answer_reveal (s17) and a text card
  repeating its narration (s18). The whole-plan repair fixed both and G2 passed. Final plan:
  scene_plan_repair.json, 18 scenes, 309 s.
- Cost: script ₹12, plan round 1 ₹4.6, plan round 2 ₹7.2.
- gates.json holds round 2 only; round 1's issues are in llm_logs/03 (request.prompt, <problems>).
