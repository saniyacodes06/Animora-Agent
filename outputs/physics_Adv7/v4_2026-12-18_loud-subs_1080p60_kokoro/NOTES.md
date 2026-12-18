# physics_Adv7 v4 (2026-12-18): v3 plus review fixes (branch enhance_v1)

Fixes from an outside review of v3. No LLM call.
- Loudness: two-pass loudnorm to -14 LUFS (YouTube level), true peak at most -1.5 dBTP. Before: about -25 LUFS.
  Measured: -14.5 LUFS, peak -1.4 dBTP. Video stream copied, not re-encoded.
- Subtitles: the .srt is now inside the mp4 as a soft track (English, can be switched on in the player).
  video.srt is still kept next to it.
- Title "Using v0²" now "Using v₀²", same as the maths. Also "Speed does not stay v₀".
- Recap: "Energy + N = 0" replaced by "At N = 0: v² = gR cos θ / so cos θ = 5/7".
Still open: someone should listen to the whole video with headphones.
Render 2 min 30 s at 1080p60 (voice from cache), plus 25 s for a rerun after a one-off file error.
