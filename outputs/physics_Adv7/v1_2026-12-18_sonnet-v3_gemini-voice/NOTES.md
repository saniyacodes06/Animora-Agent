# physics_Adv7 v1 (2026-12-18): first video fully written by the LLM

Sonnet 5.5 with the v3 prompts. Voice: Gemini TTS (Charon, gemini-3.8-flash-tts). Length 4:47 (287.1 s).
The Chirp version of the same video is in ../v1b_2026-12-18_sonnet-v3_chirp-voice.

- Script (llm_logs/01): G1 passed first try. 21 beats, 756 words. In 3745 tokens, out 12129: $0.130.
- Scene plan, round 1 (llm_logs/02, 03): G2 failed, 8 issues, and the repair failed too.
  - Seven scenes were 25.7 to 31.8 s long, over the 25 s limit then in force.
  - A text card repeated its narration.
  - The repair could not split scenes: it replaced scenes by id only.
- After the fixes (a scene may be 45 s, whole-plan repair, the answer_reveal rule), round 2 (llm_logs/04) passed
  G2 first try. 16 scenes, one answer_reveal (s03), 309 s estimated.
- Voice: 21 beats by Gemini. 18 per-minute rate limits (429) were waited out; no daily quota ran out.
  Two earlier render attempts fell back to Chirp because of bugs in our Gemini call, now fixed: the client
  object was dropped, and api_version v1beta was missing.
- Cost: script ₹12.3, plan ₹8.9 (both rounds). The voice was on the free tier.
- stills/: the last frame of every scene, for checking the visuals.
- gates.json holds round 2 only; round 1's issues are in llm_logs/03 (request.prompt, <problems>).
