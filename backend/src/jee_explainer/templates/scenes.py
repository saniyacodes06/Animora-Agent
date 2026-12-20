"""Manim scene templates, one class per catalogue entry (schemas/scene_catalogue.json).

A generated scene file subclasses one of these and sets `params` (already checked by gate G2) and
`seconds` (scene length; not `duration`, which Manim's Scene overwrites). Changing this file changes every render cache key.
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any

import manimpango
import numpy as np
import yaml
from manim import (
    BOLD,
    DOWN,
    LEFT,
    RIGHT,
    UP,
    UR,
    Arc,
    Arrow,
    Axes,
    Circle,
    DashedLine,
    DashedVMobject,
    Create,
    Dot,
    FadeIn,
    GrowArrow,
    Line,
    MathTex,
    Mobject,
    NumberLine,
    Scene,
    Square,
    ShowPassingFlash,
    SurroundingRectangle,
    Table,
    FadeOut,
    RoundedRectangle,
    Text,
    TransformFromCopy,
    UpdateFromAlphaFunc,
    VGroup,
    VMobject,
    Write,
    config,
)

from jee_explainer.gates.latex import note_lhs
from jee_explainer.gates.scene_gate import TEMPLATES, wrap_lines

THEME = yaml.safe_load((Path(__file__).parent / "theme.yaml").read_text(encoding="utf-8"))
ROLE = THEME["roles"]
TEXT, TITLE, MUTED, ACCENT = THEME["text"], THEME["title"], THEME["muted"], THEME["accent"]
_installed = set(manimpango.list_fonts())
FONT = next((f for f in THEME["fonts"] if f in _installed), "sans-serif")
config.background_color = THEME["background"]
CARD = THEME["card"]
COLOURS = [ROLE["given"], ROLE["unknown"], ROLE["wrong"]]  # curves, arrows, intervals, in order
AREA_W, AREA_H = 12.4, 5.4  # drawing area below the title; frame is 14.2 x 8
AREA_CENTRE = DOWN * 0.45
PANEL_W = 3.0  # the notebook panel on the left: results of earlier steps


_ELEMENTS = "Na|Mg|Al|Si|Cl|Ca|Cr|Mn|Fe|Co|Ni|Cu|Zn|Br|Ag|Xe|Pt|H|B|C|N|O|F|P|S|K|I"
_FORMULA = re.compile(rf"(?<![A-Za-z0-9])(?=[A-Za-z]*\d)(?:(?:{_ELEMENTS})\d{{0,2}}){{2,}}[+]?(?![A-Za-z0-9])")


def formulas(s: str) -> str:
    """BF3 and NH4+ as BF₃ and NH₄⁺."""
    return _FORMULA.sub(lambda m: m[0].translate(str.maketrans("0123456789+", "₀₁₂₃₄₅₆₇₈₉⁺")), s)


def txt(s: str, size: float, color: str = TEXT, **kw: Any) -> Text:
    """Text in the theme font and colour."""
    s = formulas(s)
    return Text(s, font=FONT, font_size=size, color=color, **kw)


def tex(s: str, size: float, color: str = TEXT) -> MathTex:
    return MathTex(s, font_size=size, color=color)


def label(s: str, size: float, color: str = TEXT) -> Mobject:
    """A figure label. E_A, v_0 or x^2 is typeset as maths (a real subscript, not an underscore); a plain word
    stays text. Falls back to text if the maths does not compile."""
    if re.search(r"[_^]", s) and re.fullmatch(r"[\w\s=+\-−.,()/'^{}]+", s):
        try:
            return tex(re.sub(r"(\w{2,}) (\w{2,})", r"\1\\ \2", s), size * 1.15, color)
        except Exception:  # noqa: BLE001 - LaTeX failed: show the text as written
            pass
    return txt(s, size, color)


def fit(m: Mobject, w: float = AREA_W, h: float = AREA_H) -> Mobject:
    """Scale down (never up) so nothing is clipped at the frame edge."""
    if m.width > w:
        m.scale_to_fit_width(w)
    if m.height > h:
        m.scale_to_fit_height(h)
    return m


def panel(m: Mobject, width: float, color: str) -> VGroup:
    """A content row on its own card with a coloured edge, `width` wide, the content at its left."""
    card = RoundedRectangle(corner_radius=0.14, width=width, height=m.height + 0.55, stroke_width=1.5,
                            stroke_color=MUTED, fill_color=CARD, fill_opacity=1)
    edge = Line(card.get_corner(UP + LEFT) + DOWN * 0.14, card.get_corner(DOWN + LEFT) + UP * 0.14, color=color,
                stroke_width=8)
    m.move_to(card.get_left() + RIGHT * 0.45, aligned_edge=LEFT)
    return VGroup(card, edge, m)


def num(v: float) -> str:
    return f"{v:g}"


FIRST_BY = 0.8  # the first item of a scene is on screen by then

_STOP = {"the", "an", "of", "is", "and", "or", "to", "in", "on", "at", "it", "we", "so", "not", "by", "for", "with",
         "as", "be", "this", "that", "are", "was", "its", "our", "you", "your", "over", "times", "plus", "minus",
         "equals", "then", "now", "here", "one", "first"}
_SPOKEN = {"sqrt": "root", "frac": "", "cdot": "", "times": "", "left": "", "right": "", "text": "", "mathrm": "",
           "quad": "", "qquad": ""}


def norm(word: str) -> str:
    return re.sub(r"[^0-9a-z]", "", word.lower())


def text_keys(s: str) -> set[str]:
    """Words a narrator would say for this on-screen text: numbers and words of 2+ letters, minus fillers."""
    keys = {norm(w) for w in re.split(r"[\s/=+\-−,:;()?!.√]+", s)}
    return {k for k in keys if k and k not in _STOP and (len(k) >= 2 or k.isdigit())}


def latex_keys(s: str) -> set[str]:
    """Same for a LaTeX line: \theta says theta, \sqrt says root, numbers stay, commands like \frac say nothing."""
    s = re.sub(r"\^\{?2\}?", " squared ", re.sub(r"\^\{?3\}?", " cubed ", s))  # x^2 is said "x squared"
    s = re.sub(r"(\d)([a-zA-Z])", r"\1 \2", s)  # 4y is said "4 y"
    names = {_SPOKEN.get(n, n) for n in re.findall(r"\\([a-zA-Z]+)", s)}
    rest = re.sub(r"\\[a-zA-Z]+", " ", s)
    return {n for n in names if n} | text_keys(re.sub(r"[{}^_\\]", " ", rest))


def said_at(words: list[list[Any]], keys: set[str], after: float) -> float | None:
    """When a key word is first said at or after `after` (scene seconds), from the voice's word timings."""
    return next((float(w[1]) for w in words if float(w[1]) >= after and norm(str(w[0])) in keys), None)


def word_times(words: list[list[Any]], keysets: list[set[str]], fallback: list[float], gap: float = 0.4,
               end: float = math.inf, step: float = 0.0) -> list[float]:
    """Each item appears just before the narration first says one of its new words; items with no match keep
    their beat-based time. Always in order and at least `gap` apart. A match so late that the items after it
    (each `step` seconds to animate) could not finish by `end` is moved earlier: a wrong match never squeezes
    the rest of the scene."""
    times: list[float] = []
    seen: set[str] = set()
    for keys, fb in zip(keysets, fallback, strict=True):
        new = keys - seen or keys
        seen |= keys
        t = said_at(words, new, times[-1] + gap if times else 0.0) if words else None
        t = max(t - 0.2, 0.0) if t is not None else fb
        t = min(t, end - (len(keysets) - len(times)) * step)
        times.append(max(t, times[-1] + gap) if times else t)
    if times:  # never a title over an empty screen while the narrator gets to the first item
        times[0] = min(times[0], FIRST_BY)
    return times


def _name(m: Mobject) -> str:
    s = getattr(m, "text", None) or getattr(m, "tex_string", "") or type(m).__name__
    return repr(s[:30])


def _curve_points(m: Mobject) -> np.ndarray:
    """Points along the drawn stroke (each cubic Bezier sampled), not just its control points."""
    p = m.points[: len(m.points) // 4 * 4].reshape(-1, 4, 3)
    t = np.linspace(0, 1, 33)[:, None, None]
    return ((1 - t) ** 3 * p[:, 0] + 3 * (1 - t) ** 2 * t * p[:, 1] + 3 * (1 - t) * t ** 2 * p[:, 2]
            + t ** 3 * p[:, 3]).reshape(-1, 3)


def _box(m: Mobject) -> tuple[float, float, float, float]:
    return m.get_left()[0], m.get_bottom()[1], m.get_right()[0], m.get_top()[1]


def _occupied(mobjects: list[Mobject]) -> tuple[list[Mobject], list[np.ndarray]]:
    """Texts on screen, and points along every other stroke."""
    texts = [m for top in mobjects for m in top.get_family() if isinstance(m, (Text, MathTex))]
    inside = {id(x) for t in texts for x in t.get_family()}
    strokes = [_curve_points(m) for top in mobjects for m in top.get_family()
               if id(m) not in inside and len(m.points) >= 4 and m.get_stroke_opacity() > 0]
    return texts, strokes


def free_spot(m: Mobject, mobjects: list[Mobject], tol: float = 0.04) -> None:
    """Move a label to the nearest place (rings of 0.3 units, 8 directions) where it touches no text and no
    stroke; left where it is if every place is taken. The same test as layout_problems, applied before drawing."""
    texts, strokes = _occupied(mobjects)
    texts = [t for t in texts if t is not m and t not in m.get_family()]

    def clash() -> bool:
        x0, y0, x1, y1 = _box(m)
        if any(min(x1, b[2]) - max(x0, b[0]) > tol and min(y1, b[3]) - max(y0, b[1]) > tol
               for b in map(_box, texts)):
            return True
        return any(np.any((p[:, 0] > x0 + tol) & (p[:, 0] < x1 - tol) & (p[:, 1] > y0 + tol) & (p[:, 1] < y1 - tol))
                   for p in strokes)

    base = m.get_center()
    for r in (0.0, 0.3, 0.6, 0.9, 1.2):
        for k in range(8 if r else 1):
            a = math.pi / 4 * k
            m.move_to(base + r * np.array([math.cos(a), math.sin(a), 0.0]))
            if not clash():
                return
    m.move_to(base)


def layout_problems(mobjects: list[Mobject], frame_w: float, frame_h: float, tol: float = 0.04) -> list[str]:
    """Bounding-box check of a settled frame: text on text, a stroke through text, anything past the frame edge.
    ponytail: boxes, not glyph outlines, so a stroke through the empty corner of a text box also counts."""
    texts = [m for top in mobjects for m in top.get_family() if isinstance(m, (Text, MathTex))]
    inside = {id(x) for t in texts for x in t.get_family()}
    shapes = [m for top in mobjects for m in top.get_family()
              if id(m) not in inside and len(m.points) >= 4 and m.get_stroke_opacity() > 0]
    box = lambda m: (m.get_left()[0], m.get_bottom()[1], m.get_right()[0], m.get_top()[1])  # noqa: E731
    problems = []
    for i, a in enumerate(texts):
        ax0, ay0, ax1, ay1 = box(a)
        for b in texts[i + 1:]:
            bx0, by0, bx1, by1 = box(b)
            if min(ax1, bx1) - max(ax0, bx0) > tol and min(ay1, by1) - max(ay0, by0) > tol:
                problems.append(f"text {_name(a)} overlaps text {_name(b)}")
        for s in shapes:
            p = _curve_points(s)
            if np.any((p[:, 0] > ax0 + tol) & (p[:, 0] < ax1 - tol) & (p[:, 1] > ay0 + tol) & (p[:, 1] < ay1 - tol)):
                problems.append(f"{type(s).__name__} crosses text {_name(a)}")
    for top in mobjects:
        x0, y0, x1, y1 = box(top)
        if x0 < -frame_w / 2 - tol or x1 > frame_w / 2 + tol or y0 < -frame_h / 2 - tol or y1 > frame_h / 2 + tol:
            problems.append(f"{_name(top)} goes past the frame edge")
    return list(dict.fromkeys(problems))


FADE = 0.3  # each scene dips to the background at its end; the progress bar stays, so the cut feels continuous


class Template(Scene):
    params: dict[str, Any] = {}
    seconds: float = 5.0
    beat_starts: list[float] = [0.0]  # when each narration beat starts, in seconds from the scene start
    context: dict[str, Any] = {}  # index, total, step, steps, carry_in (stages/render.py with_context)
    words: list[list[Any]] = []  # [word, start, end, space] from the scene start, when the voice gives timings
    area_w, area_c = AREA_W, AREA_CENTRE  # drawing area; narrower and to the right when the notebook shows

    def construct(self) -> None:
        bar = self.progress()
        title = self.params.get("title") or self.default_title
        intro = []
        if title:
            head = fit(txt(title, 38, TITLE, weight=BOLD), AREA_W - 3.2, 0.75).to_edge(UP, buff=0.45)
            rule = Line(LEFT, RIGHT, color=ACCENT, stroke_width=4).set_width(min(head.width, 3.0))
            rule.next_to(head, DOWN, buff=0.15)
            intro += [FadeIn(head), Create(rule)]
        if self.context.get("step"):  # "Step 3 of 6" in the corner while the solution runs
            label = txt(f"Step {self.context['step']} of {self.context['steps']}", 22, ACCENT)
            chip = VGroup(RoundedRectangle(corner_radius=0.18, width=label.width + 0.4, height=0.5, color=ACCENT,
                                           stroke_width=2), label).to_corner(UP + LEFT, buff=0.35)
            intro.append(FadeIn(chip))
        notes = self.context.get("notes") or []
        if self.context.get("step") and (notes or self.context.get("note_out")):
            intro.append(FadeIn(self.notebook(notes)))
        if intro:
            self.play(*intro, run_time=self.anim(0.6))
        self.draw()
        self.hold()
        # read by stages/render.py: overlaps in the settled frame
        try:
            found = layout_problems(self.mobjects, config.frame_width, config.frame_height)
        except Exception as e:  # noqa: BLE001 - a checker bug must never fail the render
            found = [f"layout check failed: {type(e).__name__}: {e}"]
        if self.time > self.seconds - FADE + 0.25:  # much longer than its narration (a few frames are normal)
            found.append(f"scene runs {self.time + FADE - self.seconds:.2f} s past its narration")
        print("LAYOUT " + json.dumps(found))
        if not config.save_last_frame:  # a still (-s) keeps the settled frame
            Scene.play(self, FadeOut(*[m for m in self.mobjects if m is not bar]), run_time=FADE)

    focus: list[Mobject] = []  # what a glint of light runs around while the narration goes on

    def hold(self) -> None:
        """Keep the last frame until the narration ends, with a glint every few seconds so it is never frozen."""
        end, i = self.seconds - FADE, 0
        while self.focus and end - self.time > 3.0:
            self.wait(1.6)
            ring = SurroundingRectangle(self.focus[i % len(self.focus)], color=TITLE, buff=0.02, corner_radius=0.14)
            self.play(ShowPassingFlash(ring, time_width=0.35), run_time=1.1)
            i += 1
        if end - self.time > 0.02:
            self.wait(end - self.time)

    def notebook(self, notes: list[str]) -> Mobject:
        """Left panel, "So far": the results of earlier steps that this step builds on, like a notebook margin."""
        self.area_w = AREA_W - PANEL_W - 0.3
        self.area_c = AREA_CENTRE + RIGHT * (PANEL_W + 0.3) / 2
        frame = RoundedRectangle(corner_radius=0.15, width=PANEL_W, height=AREA_H, color=MUTED, stroke_width=2,
                                 stroke_opacity=0.6)
        frame.move_to([-config.frame_width / 2 + 0.35 + PANEL_W / 2, AREA_CENTRE[1], 0])
        head = txt("So far", 24, MUTED).next_to(frame.get_corner(UP + LEFT), DOWN + RIGHT, buff=0.25)
        self.note_items = VGroup(*[self._note(n) for n in notes])
        for i, m in enumerate(self.note_items):
            self._slot(m, i, head)
        self.note_head = head
        return VGroup(frame, head, self.note_items)

    def _note(self, latex: str) -> Mobject:
        return fit(tex(latex, 40, TEXT), PANEL_W - 0.5, 0.75)

    def _slot(self, m: Mobject, i: int, head: Mobject) -> Mobject:
        return m.move_to(head.get_corner(DOWN + LEFT) + DOWN * (0.65 + i * 0.95), aligned_edge=LEFT)

    def progress(self) -> Mobject | None:
        """A thin bar along the bottom that fills across the whole video, scene by scene."""
        i, n = self.context.get("index"), self.context.get("total")
        if not (i and n):
            return None
        left, width = np.array([-6.6, -3.75, 0.0]), 13.2
        track = Line(left, left + RIGHT * width, color=MUTED, stroke_width=3, stroke_opacity=0.5)
        fill = Line(left, left + RIGHT * width * max((i - 1) / n, 0.001), color=ACCENT, stroke_width=3)

        def grow(m: Mobject) -> None:
            f = (i - 1 + min(self.time / max(self.seconds, 0.1), 1.0)) / n
            m.put_start_and_end_on(left, left + RIGHT * width * max(f, 0.001))

        fill.add_updater(grow)
        bar = VGroup(track, fill)
        self.add(bar)
        return bar

    def reveal_times(self, n: int, share: float = 0.75) -> list[float]:
        """When each of n items appears: spread over the scene's beats in order, so an item shows while its part
        is being said (no word timings yet, so evenly inside each beat)."""
        starts = list(self.beat_starts) + [self.seconds * share]
        beats = max(len(starts) - 1, 1)
        times = []
        for i in range(n):
            b = min(i * beats // n, beats - 1)
            mine = [j for j in range(n) if min(j * beats // n, beats - 1) == b]
            span = max(starts[b + 1] - starts[b], 0.5) if b + 1 < len(starts) else 0.5
            times.append(starts[b] + span * 0.8 * mine.index(i) / len(mine))
        return times

    def play(self, *args: Any, **kwargs: Any) -> None:
        """Every animation fits in the time the narration has left, so reveals said near the end speed up
        instead of making the scene longer than its audio (later subtitles would drift)."""
        if "run_time" in kwargs:  # Scene.wait() calls play() with the time inside its Wait: leave that alone
            left = self.seconds - FADE - self.time
            kwargs["run_time"] = max(min(kwargs["run_time"], left), 1 / config.frame_rate)
        super().play(*args, **kwargs)

    def wait_until(self, t: float) -> None:
        t = min(t, self.seconds - FADE - 1.0)  # a reveal said at the very end still finishes before the scene does
        if t - self.time > 0.02:
            self.wait(t - self.time)

    default_title = ""

    def anim(self, seconds: float) -> float:
        """Animation length, capped so a short scene still ends on time."""
        return min(seconds, max(self.seconds * 0.15, 0.1))

    def place(self, m: Mobject, grow: float = 1.0) -> Mobject:
        """Fit inside the drawing area and centre it. `grow` > 1 lets small content scale up to fill more of the
        area (at most that factor), so a short equation is not a small island in an empty frame."""
        if grow > 1 and m.width and m.height:
            m.scale(max(1.0, min(grow, 0.8 * self.area_w / m.width, 0.8 * AREA_H / m.height)))
        return fit(m, self.area_w).move_to(self.area_c)

    def draw(self) -> None:
        raise NotImplementedError


class TextCard(Template):
    def draw(self) -> None:
        body = self.params.get("body", "")
        if body.strip():
            cpl = TEMPLATES["text_card"]["text_limits"]["body"][0]
            size = 60 if len(body) <= 24 else 44  # a short label or formula is the point of the scene: show it big
            rows = [txt(line or " ", size) for line in wrap_lines(body, cpl)]
            width = max(max(r.width for r in rows) + 1.0, 0.75 * self.area_w)
            edges = [ROLE["given"], ROLE["unknown"], ROLE["result"], ROLE["wrong"]]
            lines = VGroup(*[panel(r, width, edges[i % 4]) for i, r in enumerate(rows)])
            lines.arrange(DOWN, buff=0.3)
            self.place(lines)
            self.focus = [x[0] for x in lines]
            plain = wrap_lines(body, cpl)
            times = word_times(self.words, [text_keys(x) for x in plain], self.reveal_times(len(lines), 0.6),
                               end=self.seconds - FADE, step=self.anim(0.6))
            for line, t in zip(lines, times, strict=True):  # each line shows as the narration reaches it
                self.wait_until(t)
                self.play(FadeIn(line, shift=RIGHT * 0.5), run_time=self.anim(0.5))


class EquationBuild(Template):
    """Lines appear one by one across the scene. The newest line is yellow; earlier ones fade back,
    so the eye follows what is being said. The last line ends boxed as the result."""

    def draw(self) -> None:
        src = list(self.params["lines"])
        carry = self.context.get("carry_in")
        if carry and carry != src[0]:
            src.insert(0, carry)  # the previous scene's result, so the derivation carries on from it
        lines = VGroup(*[tex(line, 46) for line in src])
        lines.arrange(DOWN, buff=0.45)  # centred: a derivation reads down the middle of the screen
        self.place(lines, grow=1.9)
        first = 1 if carry else 0
        if carry:  # already seen: shown at once, dimmed
            self.play(FadeIn(lines[0].set_color(TEXT).set_opacity(0.5)), run_time=self.anim(0.4))
        times = word_times(self.words, [latex_keys(x) for x in src[first:]], self.reveal_times(len(lines) - first),
                           end=self.seconds - FADE - self.anim(0.5) - self.anim(0.8),
                           step=self.anim(0.3) + self.anim(1.2))
        for i, t in zip(range(first, len(lines)), times, strict=True):
            self.wait_until(t)
            line = lines[i]
            if i:
                self.play(lines[i - 1].animate.set_color(ROLE["given"]).set_opacity(0.75), run_time=self.anim(0.3))
            line.set_color(ROLE["unknown"])  # the line being said now
            self.play(Write(line), run_time=self.anim(1.2))
        box = SurroundingRectangle(lines[-1], color=ROLE["result"], buff=0.18, corner_radius=0.08)
        self.play(lines[-1].animate.set_color(ROLE["result"]), Create(box), run_time=self.anim(0.5))
        self.focus = [box]
        note = self.context.get("note_out")
        if note and hasattr(self, "note_items"):  # the result is copied into the notebook for later steps
            same = [m for m, n in zip(self.note_items, self.context.get("notes") or [], strict=True)
                    if note_lhs(n) == note_lhs(note)]
            slot = list(self.note_items).index(same[0]) if same else len(self.note_items)
            new = self._slot(self._note(note).set_color(ROLE["result"]), slot, self.note_head)
            self.play(TransformFromCopy(lines[-1], new), *[FadeOut(m) for m in same], run_time=self.anim(0.8))


class FreeBody(Template):
    def draw(self) -> None:
        box = VGroup(Square(side_length=1.6, color=TEXT), txt(self.params["body_label"], 28))
        arrows, labels = VGroup(), VGroup()
        for i, force in enumerate(self.params["forces"]):
            a = math.radians(force["angle_deg"])
            d = np.array([math.cos(a), math.sin(a), 0.0])
            start = d * 0.8 / max(abs(d[0]), abs(d[1]))  # on the square's edge
            arrow = Arrow(start, start + d * 1.8, buff=0, color=COLOURS[i % len(COLOURS)])
            arrows.add(arrow)
            lb = label(force["label"], 32, COLOURS[i % len(COLOURS)])
            reach = abs(d[0]) * lb.width / 2 + abs(d[1]) * lb.height / 2  # past the tip by the label's own size
            labels.add(lb.move_to(start + d * (1.8 + 0.2 + reach)))
        group = self.place(VGroup(box, arrows, labels), grow=1.3)
        self.play(FadeIn(group[0]), run_time=self.anim(0.6))
        self.focus = [group[0][0]]
        for arrow, name, t in zip(group[1], group[2], self.reveal_times(len(arrows), 0.5), strict=True):
            self.wait_until(t)
            self.play(GrowArrow(arrow), FadeIn(name), run_time=self.anim(0.6))


class GraphLine(Template):
    def draw(self) -> None:
        p = self.params
        (x0, x1), (y0, y1) = p["x_range"], p["y_range"]
        x_len, y_len = 9.0, 4.6
        if p.get("equal_aspect"):  # one unit is the same length on both axes, so shapes are not stretched
            y_len = 5.0
            x_len = min(y_len * (x1 - x0) / (y1 - y0), 11.0)
            y_len = x_len * (y1 - y0) / (x1 - x0)
        axes = Axes(x_range=[x0, x1, (x1 - x0) / 5], y_range=[y0, y1, (y1 - y0) / 5], x_length=x_len, y_length=y_len,
                    tips=False, axis_config={"include_numbers": False, "color": MUTED})
        labels = axes.get_axis_labels(txt(p["x_label"], 26), txt(p["y_label"], 26))
        ends = VGroup(
            txt(num(x0), 22, MUTED).next_to(axes.c2p(x0, y0), DOWN),
            txt(num(x1), 22, MUTED).next_to(axes.c2p(x1, y0), DOWN),
            txt(num(y1), 22, MUTED).next_to(axes.c2p(x0, y1), LEFT),
        )
        curves = VGroup()
        for i, c in enumerate(p["curves"]):
            xs, ys = [pt[0] for pt in c["points"]], [pt[1] for pt in c["points"]]
            colour = COLOURS[i % len(COLOURS)]
            line = axes.plot_line_graph(xs, ys, line_color=colour, add_vertex_dots=False)
            tag = txt(c["label"], 24, colour).next_to(axes.c2p(xs[-1], ys[-1]), UR, buff=0.1)
            curves.add(VGroup(line, tag))
        group = self.place(VGroup(axes, labels, ends, curves))
        self.play(Create(group[0]), FadeIn(group[1]), FadeIn(group[2]), run_time=self.anim(1.0))
        for curve in group[3]:
            self.play(Create(curve[0]), FadeIn(curve[1]), run_time=self.anim(1.2))


class NumberLineScene(Template):
    def draw(self) -> None:
        p = self.params
        a, b = p["x_range"]
        line = NumberLine(x_range=[a, b, (b - a) / 10], length=11, include_tip=False, include_numbers=False,
                          color=MUTED)
        parts = VGroup(line, txt(num(a), 24, MUTED).next_to(line.n2p(a), DOWN),
                       txt(num(b), 24, MUTED).next_to(line.n2p(b), DOWN))
        marks = VGroup()
        for i, m in enumerate(p.get("marks", [])):
            colour = [ROLE["given"], ROLE["unknown"], ROLE["result"]][i % 3]
            dot = Dot(line.n2p(m["value"]), color=colour, radius=0.14)
            name = txt(m["label"], 36, colour).next_to(dot, UP, buff=0.95)
            value = txt(num(m["value"]), 30, colour).next_to(dot, DOWN, buff=0.35)
            if m["value"] in (a, b):  # the end of the line already shows its value
                value = VGroup()
            marks.add(VGroup(Line(name.get_bottom() + DOWN * 0.1, dot.get_top(), color=colour, stroke_width=3), dot, name,
                             value))
        for i, iv in enumerate(p.get("intervals", [])):
            colour, lift = COLOURS[i % len(COLOURS)], UP * (0.4 + 0.45 * i)
            seg = Line(line.n2p(iv["from"]), line.n2p(iv["to"]), stroke_width=8, color=colour).shift(lift)
            ends = VGroup(*[
                Dot(pt, color=colour) if closed else Circle(radius=0.09, color=colour).move_to(pt)
                for pt, closed in ((seg.get_start(), iv.get("include_from", True)),
                                   (seg.get_end(), iv.get("include_to", True)))
            ])
            parts.add(seg, ends)
            if iv.get("label"):
                parts.add(txt(iv["label"], 24, colour).next_to(seg, UP, buff=0.15))
        self.place(VGroup(parts, marks))
        self.play(FadeIn(parts), run_time=self.anim(1.0))
        names = [text_keys(formulas(m["label"])) | text_keys(m["label"]) for m in p.get("marks", [])]
        for mark, t in zip(marks, word_times(self.words, names, self.reveal_times(len(marks), 0.5),
                                             end=self.seconds - FADE, step=self.anim(0.7)), strict=True):
            self.wait_until(t)
            self.play(FadeIn(mark, shift=DOWN * 0.6), run_time=self.anim(0.7))
        self.focus = [m[2] for m in marks]


def ellipse_geometry(a2: float, b2: float) -> dict[str, Any]:
    """Everything an ellipse scene draws, computed from a² and b² only (never from points in the plan).
    Major axis along y when b > a. Latus rectum: the chord through a focus, perpendicular to the major axis."""
    a, b = math.sqrt(a2), math.sqrt(b2)
    tall = b > a
    c = math.sqrt(abs(b2 - a2))
    half = (a2 / b) if tall else (b2 / a)  # half the latus rectum
    latus = [(-half, c), (half, c)] if tall else [(c, -half), (c, half)]
    return {"a": a, "b": b, "c": c, "tall": tall, "range": 1.2 * max(a, b),
            "foci": [(0.0, c), (0.0, -c)] if tall else [(c, 0.0), (-c, 0.0)], "latus": latus,
            "latus_length": 2 * half}


def root_tex(v: float) -> str:
    """√v as LaTeX, or the plain number when v is a perfect square."""
    r = math.isqrt(round(v)) if float(v).is_integer() else None
    return num(r) if r is not None and r * r == v else rf"\sqrt{{{num(v)}}}"


def ellipse_mobjects(a2: float, b2: float) -> tuple[Axes, Mobject, dict[str, Any]]:
    """Equal-scale axes and the curve, so a drawing test can measure them without rendering."""
    g = ellipse_geometry(a2, b2)
    r, side = g["range"], 5.2
    axes = Axes(x_range=[-r, r, r], y_range=[-r, r, r], x_length=side, y_length=side, tips=False,
                axis_config={"include_ticks": False, "color": MUTED})
    curve = axes.plot_parametric_curve(lambda t: np.array([g["a"] * math.cos(t), g["b"] * math.sin(t), 0]),
                                       t_range=[0, 2 * math.pi], color=ROLE["unknown"])
    return axes, curve, g


class EllipseScene(Template):
    def draw(self) -> None:
        p = self.params
        axes, curve, g = ellipse_mobjects(p["a2"], p["b2"])
        ticks = VGroup()
        for x in (g["a"], -g["a"]):
            ticks.add(Dot(axes.c2p(x, 0), radius=0.04, color=TEXT),
                      tex(("-" if x < 0 else "") + root_tex(p["a2"]), 26).next_to(axes.c2p(x, 0), DOWN + (LEFT if x < 0 else UR) * 0.4, buff=0.1))
        for y in (g["b"], -g["b"]):
            ticks.add(Dot(axes.c2p(0, y), radius=0.04, color=TEXT),
                      tex(("-" if y < 0 else "") + root_tex(p["b2"]), 26).next_to(axes.c2p(0, y), LEFT + (DOWN if y < 0 else UP) * 0.4, buff=0.1))
        extras = VGroup()
        if p.get("show_foci"):
            for fx, fy in g["foci"]:
                extras.add(Dot(axes.c2p(fx, fy), color=COLOURS[2]))
        if p.get("show_latus_rectum"):
            (x0, y0), (x1, y1) = g["latus"]
            line = Line(axes.c2p(x0, y0), axes.c2p(x1, y1), color=COLOURS[1], stroke_width=6)
            extras.add(line, tex(rf"L=\frac{{2a^2}}{{b}}" if g["tall"] else rf"L=\frac{{2b^2}}{{a}}",
                                 30, COLOURS[1]).next_to(line, RIGHT, buff=0.25))
        group = self.place(VGroup(axes, curve, ticks, extras))
        self.play(Create(group[0]), run_time=self.anim(0.8))
        self.play(Create(group[1]), FadeIn(group[2]), run_time=self.anim(1.6))
        if len(group[3]):
            self.wait(max(self.seconds * 0.35 - self.time, 0))  # let the narration reach the chord first
            self.play(*[Create(m) if isinstance(m, Line) else FadeIn(m) for m in group[3]], run_time=self.anim(1.0))


def _shape_points(it: dict[str, Any]) -> list[tuple[float, float]]:
    """World points a shape covers, for fitting the figure to the screen."""
    k = it["kind"]
    if k in ("circle", "arc"):
        (x, y), r = it["center"], it["radius"]
        a, b = (math.radians(it["start_deg"]), math.radians(it["end_deg"])) if k == "arc" else (0, 2 * math.pi)
        return [(x + r * math.cos(a + (b - a) * i / 12), y + r * math.sin(a + (b - a) * i / 12)) for i in range(13)]
    if k in ("line", "arrow"):
        return [tuple(it["from"]), tuple(it["to"])]
    return [tuple(q) for q in it["points"]] if k == "surface" else \
        [tuple(it["at"] if k == "dot" else it["vertex"])] + ([tuple(it["label_at"])] if "label_at" in it else [])


def _turn(q: tuple[float, float], about: list[float], deg: float) -> tuple[float, float]:
    a, (x, y) = math.radians(deg), (q[0] - about[0], q[1] - about[1])
    return about[0] + x * math.cos(a) - y * math.sin(a), about[1] + x * math.sin(a) + y * math.cos(a)


def geometry_layout(items: list[dict[str, Any]], w: float = AREA_W * 0.82,
                    h: float = AREA_H * 0.82) -> tuple[float, tuple[float, float]]:
    """Scale (screen units per world unit) and world centre that fit every shape, at every motion's end, in w x h.
    ponytail: the arc a rotation sweeps through is not sampled, only its end; the 0.82 margin covers small turns."""
    where: dict[str, list[tuple[float, float]]] = {}
    seen: list[tuple[float, float]] = []
    for n, it in enumerate(items):
        if it["kind"] == "move":
            for t in it["targets"]:
                where[t] = [(x + it["by"][0], y + it["by"][1]) for x, y in where[t]]
        elif it["kind"] == "rotate":
            for t in it["targets"]:
                where[t] = [_turn(q, it["about"], it["degrees"]) for q in where[t]]
        else:
            where[it.get("id", f"#{n}")] = _shape_points(it)
        seen += [q for qs in where.values() for q in qs]
    xs, ys = [q[0] for q in seen], [q[1] for q in seen]
    span_x, span_y = max(xs) - min(xs) or 1.0, max(ys) - min(ys) or 1.0
    return min(w / span_x, h / span_y), ((max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2)


class GeometryScene(Template):
    """A figure drawn to scale from world coordinates, then moved (shift, roll, rotate about a point)."""

    def draw(self) -> None:
        items = self.params["items"]
        k, (cx, cy) = geometry_layout(items, w=self.area_w * 0.82)
        at = lambda q: self.area_c + np.array([(q[0] - cx) * k, (q[1] - cy) * k, 0.0])  # noqa: E731
        shapes: dict[str, tuple[Mobject, Mobject | None]] = {}
        spokes: dict[int, float] = {}  # id(body) -> radius on screen, for rolling
        # Items fill their beat evenly; at_beat starts a new group at that beat
        groups: list[tuple[float, list[dict[str, Any]]]] = [(0.0, [])]
        for it in items:
            b = it.get("at_beat")
            if b is not None and 0 < b < len(self.beat_starts):
                groups.append((self.beat_starts[b], []))
            groups[-1][1].append(it)
        ends = [g[0] for g in groups[1:]] + [self.seconds * 0.85]
        for (start, group), end in zip(groups, ends, strict=True):
            slot = max(end - start, 0.5) / max(len(group), 1)
            for n, it in enumerate(group):
                if start + n * slot - self.time > 0.02:
                    self.wait(start + n * slot - self.time)
                run = max(min(2.5 if it["kind"] in ("move", "rotate") else 0.8, slot * 0.8), 0.1)
                if it["kind"] in ("move", "rotate"):
                    self._motion(it, [shapes[t] for t in it["targets"]], spokes, k, at, run)
                    continue
                body, label = self._shape(it, k, at, spokes)
                shapes[it.get("id", str(len(shapes)))] = (body, label)
                anims = [GrowArrow(body) if isinstance(body, Arrow) else Create(body)]
                self.play(*anims, *([FadeIn(label)] if label else []), run_time=run)

    def _shape(self, it: dict[str, Any], k: float, at: Any, spokes: dict[int, float]) -> tuple[Mobject, Mobject | None]:
        kind, colour = it["kind"], ROLE.get(it.get("role", ""), TEXT)
        if kind == "surface":
            pts = [at(q) for q in it["points"]]
            body = VGroup(VMobject(color=TEXT, stroke_width=5).set_points_as_corners(pts))
            for a, b in zip(pts, pts[1:]):
                d = (b - a) / np.linalg.norm(b - a)
                hatch = np.array([d[1], -d[0], 0.0]) * 0.7 - d * 0.7  # material on the right of a -> b
                for i in range(int(np.linalg.norm(b - a) / 0.3)):
                    q = a + d * (0.15 + 0.3 * i)
                    body.add(Line(q, q + hatch * 0.3, color=MUTED, stroke_width=2))
        elif kind == "circle":
            c, r = at(it["center"]), it["radius"] * k
            body = VGroup(Circle(radius=r, color=colour, stroke_width=5).move_to(c))
            if it.get("spoke"):
                body.add(Line(c, c + DOWN * r, color=colour, stroke_width=3))
                spokes[id(body)] = r
        elif kind in ("line", "arrow"):
            a, b = at(it["from"]), at(it["to"])
            body = Arrow(a, b, buff=0, color=colour, stroke_width=6, max_tip_length_to_length_ratio=0.18) \
                if kind == "arrow" else (DashedLine if it.get("dashed") else Line)(a, b, color=colour, stroke_width=4)
        elif kind == "dot":
            body = Dot(at(it["at"]), radius=0.09, color=colour)
        elif kind == "arc":
            s, e = math.radians(it["start_deg"]), math.radians(it["end_deg"])
            body = Arc(radius=it["radius"] * k, start_angle=s, angle=e - s, arc_center=at(it["center"]), color=colour,
                       stroke_width=4)
            if it.get("dashed"):
                body = DashedVMobject(body, num_dashes=24)
        else:  # angle: the smaller turn from the ray vertex->from to the ray vertex->to
            v = it["vertex"]
            a1 = math.atan2(it["from"][1] - v[1], it["from"][0] - v[0])
            a2 = math.atan2(it["to"][1] - v[1], it["to"][0] - v[0])
            turn = (a2 - a1 + math.pi) % (2 * math.pi) - math.pi
            body = Arc(radius=0.55, start_angle=a1, angle=turn, arc_center=at(v), color=colour, stroke_width=4)
            mid = a1 + turn / 2
            it = {**it, "_label_pos": at(v) + np.array([math.cos(mid), math.sin(mid), 0.0]) * 0.95}
        if not it.get("label"):
            return body, None
        label = globals()["label"](it["label"], 28, colour)
        if "label_at" in it:
            label.move_to(at(it["label_at"]))
        elif "_label_pos" in it:
            label.move_to(it["_label_pos"])
        elif kind in ("line", "arrow"):
            a, b = at(it["from"]), at(it["to"])
            d = (b - a) / np.linalg.norm(b - a)
            n = np.array([-d[1], d[0], 0.0])  # left of a -> b
            reach = lambda v: abs(v[0]) * label.width / 2 + abs(v[1]) * label.height / 2  # noqa: E731
            label.move_to(b + d * (0.2 + reach(d)) if kind == "arrow" else (a + b) / 2 + n * (0.15 + reach(n)))
        elif kind == "arc":
            mid = math.radians((it["start_deg"] + it["end_deg"]) / 2)
            label.move_to(at(it["center"]) + np.array([math.cos(mid), math.sin(mid), 0.0]) * (it["radius"] * k + 0.45))
        elif kind == "circle":
            label.next_to(body, UP, buff=0.15)
        else:
            label.next_to(body, UR, buff=0.1)
        if "label_at" not in it:  # the model's own placement is kept; ours moves off anything in the way
            free_spot(label, [*self.mobjects, body])
        return body, label

    def _motion(self, it: dict[str, Any], parts: list[tuple[Mobject, Mobject | None]], spokes: dict[int, float],
                k: float, at: Any, run: float) -> None:
        """Move or rotate the target shapes together; labels follow their shape but stay upright."""
        bodies = [(b, b.copy()) for b, _ in parts]
        labels = [(lb, lb.get_center()) for _, lb in parts if lb is not None]
        if it["kind"] == "move":
            shift = np.array([it["by"][0] * k, it["by"][1] * k, 0.0])

            def place(m: Mobject, a: float, key: int) -> Mobject:
                m.shift(shift * a)
                if key in spokes:  # rolling without slipping: turn by distance / radius, clockwise when moving right
                    m[1].rotate(-shift[0] * a / spokes[key], about_point=m[0].get_center())
                return m

            point = lambda q, a: q + shift * a  # noqa: E731
        else:
            pivot, angle = at(it["about"]), math.radians(it["degrees"])
            place = lambda m, a, key: m.rotate(angle * a, about_point=pivot)  # noqa: E731
            point = lambda q, a: pivot + _rotate_vec(q - pivot, angle * a)  # noqa: E731

        def update(_: Mobject, a: float) -> None:
            for body, start in bodies:
                body.become(place(start.copy(), a, id(body)))
            for label, centre in labels:
                label.move_to(point(centre, a))

        self.play(UpdateFromAlphaFunc(VGroup(*[b for b, _ in bodies], *[lb for lb, _ in labels]), update),
                  run_time=run)


def _rotate_vec(v: np.ndarray, a: float) -> np.ndarray:
    return np.array([v[0] * math.cos(a) - v[1] * math.sin(a), v[0] * math.sin(a) + v[1] * math.cos(a), 0.0])


def label_said(words: list[list[Any]], label: str, after: float) -> float | None:
    """An option letter read out: the token is exactly the letter and punctuation follows ("B, root of...")."""
    for w, nxt in zip(words, [*words[1:], ["", 0, 0, ""]], strict=False):  # no words (stills): no match
        if float(w[1]) >= after and w[0] == label and (not str(nxt[0]).strip(".,:;)!?") or w[3] == ""):
            return float(w[1])
    return None


class GridTable(Template):
    def draw(self) -> None:
        p = self.params
        table = Table(p["rows"], col_labels=[txt(h, 28, TITLE, weight=BOLD) for h in p["header"]],
                      element_to_mobject=Text,
                      element_to_mobject_config={"font": FONT, "font_size": 28, "color": TEXT},
                      include_outer_lines=True, line_config={"color": MUTED})
        self.play(FadeIn(self.place(table)), run_time=self.anim(1.0))


def option_rows(options: list[dict[str, str]]) -> VGroup:
    """One row per option. Short options are single lines; if any is a long sentence, all go smaller and wrap,
    with the second line starting under the text, not under the label."""
    if all(len(o["text"]) <= 44 for o in options):
        rows = VGroup(*[txt(f"({o['label']})  {o['text']}", 40) for o in options])
    else:
        cpl = TEMPLATES["answer_reveal"]["text_limits"]["options[].text"][0]
        rows = VGroup()
        for o in options:
            # an interval such as (0, 1) stays on one line: non-breaking spaces inside short brackets
            text = re.sub(r"\([^()]{1,12}\)", lambda m: m[0].replace(" ", "\u00a0"), o["text"])
            lines = VGroup(*[txt(line, 32) for line in wrap_lines(text, cpl)])
            lines.arrange(DOWN, aligned_edge=LEFT, buff=0.15)
            tag = txt(f"({o['label']})", 32).next_to(lines[0], LEFT, buff=0.3)
            rows.add(VGroup(tag, lines))
    return rows.arrange(DOWN, aligned_edge=LEFT, buff=0.45)


class AnswerReveal(Template):
    default_title = "Answer"

    def _label_times(self, labels: list[str], after: float, fallback: list[float]) -> list[float]:
        times: list[float] = []
        for label, fb in zip(labels, fallback, strict=True):
            t = label_said(self.words, label, max(after, times[-1] + 0.3 if times else after))
            times.append(max(t - 0.2, 0.0) if t is not None else max(fb, times[-1] + 0.3 if times else fb))
        return times

    def draw(self) -> None:
        p = self.params
        if not p["options"]:
            answer = txt(f"Answer: {p['correct']}", 60, ROLE["result"])
            self.play(FadeIn(self.place(answer)), run_time=self.anim(0.8))
            self.play(Create(SurroundingRectangle(answer, color=ROLE["result"], buff=0.3, corner_radius=0.1)),
                      run_time=self.anim(0.6))
            return
        texts = option_rows(p["options"])
        width = max(texts.width + 1.0, 0.6 * self.area_w)
        rows = VGroup(*[panel(r, width, MUTED) for r in texts]).arrange(DOWN, buff=0.25)
        self.place(rows, grow=1.15)
        reading = self.beat_starts[1] if len(self.beat_starts) > 1 else self.seconds * 0.4
        fallback = [i * reading * 0.8 / len(rows) for i in range(len(rows))]
        for row, t in zip(rows, self._label_times([o["label"] for o in p["options"]], 0.0, fallback), strict=True):
            self.wait_until(t)  # each option appears as its letter is read out
            self.play(FadeIn(row, shift=LEFT * 0.3), run_time=self.anim(0.5))
        if len(self.beat_starts) > 1:  # options and answer share a scene: highlight when the answer is said
            self.wait_until(self._label_times([p["correct"]], self.beat_starts[-1], [self.beat_starts[-1]])[0])
        right = next(r for r, o in zip(rows, p["options"], strict=True) if o["label"] == p["correct"])
        others = [r for r in rows if r is not right]
        self.play(right[2].animate.set_color(ROLE["result"]), right[1].animate.set_color(ROLE["result"]),
                  right[0].animate.set_stroke(ROLE["result"], width=4),
                  *[r[2].animate.set_opacity(0.45) for r in others],  # the wrong options step back
                  run_time=self.anim(0.8))
        self.focus = [right[0]]


__all__ = ["TextCard", "EquationBuild", "FreeBody", "GraphLine", "NumberLineScene", "EllipseScene", "GeometryScene",
           "GridTable", "AnswerReveal"]
