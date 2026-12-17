# maths_Main2 v4 (2026-12-17)

From the owner's fix plan and "options should be in list, use kokoro only":
- Options appear once, as a list, one by one while read out; the same scene highlights D when the
  "The answer is D" beat starts (scenes now know each beat's start time from the audio).
- Kokoro only (edge-tts removed). af_heart, speed 0.85 (recap 0.95): 2.42 words per second.
- Target 300 s; 730 words; video 5:01 (fix plan: 285 to 315 s).
- New gates: G1 on_screen at most 6 words and not repeating the narration; G2 no two consecutive
  scenes with the same title, no one-line text card held over 15 s. Text card lines reveal one by one.
- 23 scenes (options and answer share s04).
Not done here: term-by-term highlight synced to spoken words, QC frame sampling (Phase 4), G3 length
check (Phase 4), source data review (fix plan #10), listening sign-off (#8).
