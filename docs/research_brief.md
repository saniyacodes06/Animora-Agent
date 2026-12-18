# Research brief: what already exists that could make our explainer videos better

Paste this whole file into Claude (claude.ai, with web search on). It explains what we built, shows the video
we like, and asks for a researched, honest comparison with existing open-source work.

---

## 1. What we are building

An automatic pipeline that turns one JEE (Indian engineering entrance exam) question into a ~5 minute
explainer video, for students aged 16 to 18.

1. **Script:** an LLM (Claude Sonnet 5.5 via OpenRouter) writes the narration as short beats: hook, setup,
   options, answer, steps, traps, recap. Deterministic gates check it (numbers must come from the question or
   the steps, word count, structure).
2. **Scene plan:** the LLM picks one template per scene from a fixed catalogue and fills its parameters
   (JSON, checked against a schema). It never writes code.
3. **Voice:** text-to-speech per beat: Kokoro-82M (local, free), Google Chirp 3 HD, or Gemini TTS. The audio
   length sets each scene's length.
4. **Render:** our code turns each scene into a Manim Community Edition (0.22) scene. Scenes render in
   parallel and are joined with ffmpeg (stream copy, so no re-encode).

Constraints:
- Cost matters: about ₹45 so far for two LLM-written videos. Rendering must not need any paid service.
- Machines: a Windows laptop (12 threads) and a Mac M5.
- Output is generated, not hand-animated: anything we adopt must work from JSON parameters with no human
  in the loop.

## 2. The video we like (our reference)

Question: a solid cylinder rolls on a block top towards a right-angled corner, pivots about the corner, and
leaves the surface. Find its speed then (answer √(5gR/7)). 5:17 long, 1080p60, 16 scenes.

What makes it good, in our view:
- **Theme:** dark navy background. Each role has one colour for the whole video: given values blue, the
  unknown or the line being said yellow, results green, wrong options red. Sans-serif font.
- **Drawn diagrams:** a `geometry` template draws a hatched surface, a circle with a spoke, and arrows,
  arcs and angles to scale. Motions: the cylinder rolls (the spoke turns), then rotates about the corner;
  θ, R cos θ, mg, mg cos θ and N = 0 appear in order.
- **Equations:**
  - They build line by line: the newest line is yellow, earlier lines dim, and the last line is boxed green.
  - The next equation scene starts with the previous scene's result, dimmed, so the derivation reads as one.
- **Pacing:**
  - Items appear across the narration beats.
  - Each scene fades to the background for 0.3 s at its end.
  - A progress bar runs along the bottom, and a "Step 3 of 6" chip sits in the corner.
- **Options:** shown once as a list. The right one turns green and the others dim when the answer is said.
- **Subtitles** come as an .srt file.

Known weak spots:
- Sync is per beat, not per word. Gemini and Chirp give no word timings.
- There are no sound cues and no music.
- The diagram for this video was hand-edited, because the LLM has not yet been shown the geometry template.
- Text cards are still static: plain lines that fade in.
- There is only one aspect ratio (16:9). We have no 9:16 for Reels or Shorts.

## 3. Ideas we already took from the web

From a Reddit post about an IDE built on top of Manim, the Manim docs' performance page, and a Stack Overflow
answer:
- Draft at low quality and render the final video once.
- Last-frame stills check the layout in seconds.
- Theme colours come from one token file, with a contrast check.
- A hash-stamped generated .py file per scene.
- A shared SVG cache for formulas and text.
- A safe-area layout.
- Sound cues tied to animation types.

## 4. What we want you to research

Search the web (GitHub, Manim Community docs and Discord, plugin lists, Reddit r/manim, YouTube creators who
publish their code, blog posts). For each item, find what really exists today, then judge it against our
pipeline.

Leads to check. Some may be outdated or wrong, so verify every one before you use it:
1. **Voice-synced animation:**
   - `manim-voiceover`: bookmarks inside the narration, and word timings from forced alignment.
   - Forced aligners that give word timestamps for any TTS output: WhisperX, stable-ts, aeneas, Montreal
     Forced Aligner.
   - Could these give us word-level highlights for free, on both Windows and Mac?
2. **Physics and diagram libraries:** `manim-physics` (rigid bodies, pendulums, fields), and any library of
   reusable mechanics drawings (inclines, pulleys, springs, circuits, ray optics). Which ones are maintained
   and work with Manim CE 0.22?
3. **Equation animation:**
   - `TransformMatchingTex` and `TransformMatchingShapes` between steps;
   - `set_color_by_tex` (colouring terms by role, e.g. the unknown always yellow);
   - how 3Blue1Brown-style videos and other creators animate derivations.
   - What is the best practice for "this term cancels" or "substitute this value" animations?
4. **Chemistry and maths add-ons:** `manim-chemistry`, ManimML, graphing helpers. These would cover the
   other two JEE subjects.
5. **Other renderers for the same JSON plan:**
   - Motion Canvas, Remotion, Manim's OpenGL renderer, manimgl (3b1b's version).
   - Is any of them meaningfully faster or better looking for generated (not hand-made) videos?
   - Would switching be worth it?
6. **Sound design:** open-licence UI or whoosh sound packs and background music that is safe for an
   educational product. Also how others time cues to animations, and loudness targets (e.g. −14 LUFS for
   YouTube).
7. **Vertical video:** how creators make 9:16 versions of Manim explainers (layout reflow, safe areas, captions
   burned in).
8. **Generated-video quality checks:** tools that catch overlapping labels, text off screen, or low contrast
   from frames automatically. Today we check stills by eye.
9. **Projects like ours:** open-source "LLM writes Manim explainer" pipelines, e.g. text-to-Manim agents and
   research papers on LLM-generated math animation. How do they keep the generated code from breaking? What
   failure rates do they report? What can we copy?

## 5. What to send back

For each item you verify:
- **What it is:** name, link, last release or commit date, licence, and whether it works with Manim CE 0.22.
- **How it would plug into our pipeline:** which stage (script, plan, voice, render, join), and whether the
  LLM must learn a new template parameter or our code can do it alone.
- **Quality gain:** what the viewer would notice, rated high, medium or low.
- **Cost:** effort (hours or days), runtime added per 5-minute video, money, and any risk (for example,
  unmaintained, GPL, or a heavy install).
- **Verdict:** adopt, copy the idea only, or skip, with one line of reasoning.

Then give a ranked top 5 to do next, judged by viewer-visible gain per hour of work. Point out anything in our
current design that the research suggests is a dead end.

Be honest:
- If something is unmaintained, broken, or only looks good in demos, say so.
- Cite a source for every claim.
- Mark anything you could not verify as unverified.
