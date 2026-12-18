# physics_Adv7 v2 (2026-12-18): new look, 1080p60, Kokoro voice ⭐ LIKED by the owner: the reference look

Same LLM script as v1 (no new LLM call; llm.locked: true). Changes are all in rendering (docs/render_plan.md section 6):
- Theme: navy background, one colour per role (given blue, unknown yellow, result green, wrong red), Segoe UI.
- Scenes s02, s06, s10 hand-edited from the free-body box to the new `geometry` template: the cylinder rolls to
  the corner and pivots about it; θ, R cos θ, mg, mg cos θ and N = 0 drawn to scale. scene_plan.json here is the edited plan.
- Equation scenes start from the previous scene's result; 0.3 s fade between scenes; progress bar; "Step k of 6" chip.
- Subtitles: video.srt (load it in the player).
- 1920x1080 at 60 fps, 5:17. Render 2 min 0 s with 6 scenes at once (voice from cache; Manim only).
