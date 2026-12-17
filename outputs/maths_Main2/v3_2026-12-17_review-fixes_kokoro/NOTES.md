# maths_Main2 v3 (2026-12-17)

Fixes from the external review of v2b (frames + silence detection):
- Text cards show a short label or formula only ("One detail. One trap.", "a < b"), never the spoken sentence.
  New G2 check rejects a text_card body that repeats 6+ words in a row from its narration.
- Equations build line by line across the scene: newest line yellow, earlier lines dim, last line boxed.
  Short card text is shown big (64 pt).
- Pauses vary by beat kind (answer 1.2 s, check 1.0, hook 0.8, step 0.5, recap 0.4); recap spoken a bit faster.
- Narration has more contrast: questions, "Wait.", "See it?", "...negative!".
Review points checked and found wrong: no two consecutive scenes share a title (14 s scenes showed twice in
10 s frame samples); the ellipse is to scale (measured half-width 4.51 vs 4.47, latus rectum 5.83 vs 5.96).
Voice: Kokoro af_heart, speed 0.9 (recap 1.0). Length 4:32.
