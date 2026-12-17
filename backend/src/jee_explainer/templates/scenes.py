"""Manim scene templates, one class per catalogue entry (schemas/scene_catalogue.json).

A generated scene file subclasses one of these and sets `params` (already checked by gate G2) and
`seconds` (scene length; not `duration`, which Manim's Scene overwrites). Changing this file changes every render cache key.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
from manim import (
    BOLD,
    DOWN,
    GREEN,
    LEFT,
    RIGHT,
    UP,
    UR,
    WHITE,
    YELLOW,
    Arrow,
    Axes,
    Circle,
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
    SurroundingRectangle,
    Table,
    Text,
    VGroup,
    Write,
)

from jee_explainer.gates.scene_gate import TEMPLATES, wrap_lines

COLOURS = [YELLOW, "#58C4DD", "#FC6255"]
AREA_W, AREA_H = 12.4, 5.4  # drawing area below the title; frame is 14.2 x 8
AREA_CENTRE = DOWN * 0.45


def fit(m: Mobject, w: float = AREA_W, h: float = AREA_H) -> Mobject:
    """Scale down (never up) so nothing is clipped at the frame edge."""
    if m.width > w:
        m.scale_to_fit_width(w)
    if m.height > h:
        m.scale_to_fit_height(h)
    return m


def num(v: float) -> str:
    return f"{v:g}"


class Template(Scene):
    params: dict[str, Any] = {}
    seconds: float = 5.0
    beat_starts: list[float] = [0.0]  # when each narration beat starts, in seconds from the scene start

    def construct(self) -> None:
        title = self.params.get("title") or self.default_title
        if title:
            self.play(FadeIn(fit(Text(title, font_size=40, weight=BOLD), AREA_W, 0.8).to_edge(UP)),
                      run_time=self.anim(0.6))
        self.draw()
        self.wait(max(self.seconds - self.time, 0.05))  # hold the last frame until the narration ends

    default_title = ""

    def anim(self, seconds: float) -> float:
        """Animation length, capped so a short scene still ends on time."""
        return min(seconds, max(self.seconds * 0.15, 0.1))

    def place(self, m: Mobject) -> Mobject:
        return fit(m).move_to(AREA_CENTRE)

    def draw(self) -> None:
        raise NotImplementedError


class TextCard(Template):
    def draw(self) -> None:
        body = self.params.get("body", "")
        if body.strip():
            cpl = TEMPLATES["text_card"]["text_limits"]["body"][0]
            size = 64 if len(body) <= 24 else 36  # a short label or formula is the point of the scene: show it big
            lines = VGroup(*[Text(line or " ", font_size=size) for line in wrap_lines(body, cpl)])
            lines.arrange(DOWN, aligned_edge=LEFT, buff=0.25)
            self.place(lines)
            gap = max(self.seconds * 0.5 / len(lines) - self.anim(0.6), 0)  # reveal across the narration
            for i, line in enumerate(lines):
                self.play(FadeIn(line, shift=UP * 0.2), run_time=self.anim(0.6))
                if i < len(lines) - 1:
                    self.wait(gap)


class EquationBuild(Template):
    """Lines appear one by one across the scene. The newest line is yellow; earlier ones fade back,
    so the eye follows what is being said. The last line ends boxed as the result."""

    def draw(self) -> None:
        lines = VGroup(*[MathTex(line, font_size=46) for line in self.params["lines"]])
        lines.arrange(DOWN, aligned_edge=LEFT, buff=0.4)
        self.place(lines)
        gap = max(self.seconds * 0.6 / len(lines) - self.anim(1.2), 0)  # spread the lines over the narration
        for i, line in enumerate(lines):
            if i:
                self.play(lines[i - 1].animate.set_color(WHITE).set_opacity(0.55), run_time=self.anim(0.3))
            line.set_color(YELLOW)
            self.play(Write(line), run_time=self.anim(1.2))
            if i < len(lines) - 1:
                self.wait(gap)
        self.play(Create(SurroundingRectangle(lines[-1], color=YELLOW, buff=0.15)), run_time=self.anim(0.5))


class FreeBody(Template):
    def draw(self) -> None:
        box = VGroup(Square(side_length=1.6, color=WHITE), Text(self.params["body_label"], font_size=30))
        arrows, labels = VGroup(), VGroup()
        for i, force in enumerate(self.params["forces"]):
            a = math.radians(force["angle_deg"])
            d = np.array([math.cos(a), math.sin(a), 0.0])
            start = d * 0.8 / max(abs(d[0]), abs(d[1]))  # on the square's edge
            arrow = Arrow(start, start + d * 1.8, buff=0, color=COLOURS[i % len(COLOURS)])
            arrows.add(arrow)
            labels.add(Text(force["label"], font_size=28).move_to(start + d * 2.35))
        group = self.place(VGroup(box, arrows, labels))
        self.play(FadeIn(group[0]), run_time=self.anim(0.6))
        for arrow, label in zip(group[1], group[2], strict=True):
            self.play(GrowArrow(arrow), FadeIn(label), run_time=self.anim(0.6))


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
                    tips=False, axis_config={"include_numbers": False})
        labels = axes.get_axis_labels(Text(p["x_label"], font_size=26), Text(p["y_label"], font_size=26))
        ends = VGroup(
            Text(num(x0), font_size=22).next_to(axes.c2p(x0, y0), DOWN),
            Text(num(x1), font_size=22).next_to(axes.c2p(x1, y0), DOWN),
            Text(num(y1), font_size=22).next_to(axes.c2p(x0, y1), LEFT),
        )
        curves = VGroup()
        for i, c in enumerate(p["curves"]):
            xs, ys = [pt[0] for pt in c["points"]], [pt[1] for pt in c["points"]]
            colour = COLOURS[i % len(COLOURS)]
            line = axes.plot_line_graph(xs, ys, line_color=colour, add_vertex_dots=False)
            tag = Text(c["label"], font_size=24, color=colour).next_to(axes.c2p(xs[-1], ys[-1]), UR, buff=0.1)
            curves.add(VGroup(line, tag))
        group = self.place(VGroup(axes, labels, ends, curves))
        self.play(Create(group[0]), FadeIn(group[1]), FadeIn(group[2]), run_time=self.anim(1.0))
        for curve in group[3]:
            self.play(Create(curve[0]), FadeIn(curve[1]), run_time=self.anim(1.2))


class NumberLineScene(Template):
    def draw(self) -> None:
        p = self.params
        a, b = p["x_range"]
        line = NumberLine(x_range=[a, b, (b - a) / 10], length=11, include_tip=False, include_numbers=False)
        parts = VGroup(line, Text(num(a), font_size=24).next_to(line.n2p(a), DOWN),
                       Text(num(b), font_size=24).next_to(line.n2p(b), DOWN))
        for m in p.get("marks", []):
            dot = Dot(line.n2p(m["value"]))
            parts.add(dot, Text(m["label"], font_size=26).next_to(dot, DOWN, buff=0.45))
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
                parts.add(Text(iv["label"], font_size=24, color=colour).next_to(seg, UP, buff=0.15))
        self.play(FadeIn(self.place(parts)), run_time=self.anim(1.0))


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
                axis_config={"include_ticks": False})
    curve = axes.plot_parametric_curve(lambda t: np.array([g["a"] * math.cos(t), g["b"] * math.sin(t), 0]),
                                       t_range=[0, 2 * math.pi], color=YELLOW)
    return axes, curve, g


class EllipseScene(Template):
    def draw(self) -> None:
        p = self.params
        axes, curve, g = ellipse_mobjects(p["a2"], p["b2"])
        ticks = VGroup()
        for x in (g["a"], -g["a"]):
            ticks.add(Dot(axes.c2p(x, 0), radius=0.04),
                      MathTex(("-" if x < 0 else "") + root_tex(p["a2"]), font_size=26).next_to(axes.c2p(x, 0), DOWN + (LEFT if x < 0 else UR) * 0.4, buff=0.1))
        for y in (g["b"], -g["b"]):
            ticks.add(Dot(axes.c2p(0, y), radius=0.04),
                      MathTex(("-" if y < 0 else "") + root_tex(p["b2"]), font_size=26).next_to(axes.c2p(0, y), LEFT + (DOWN if y < 0 else UP) * 0.4, buff=0.1))
        extras = VGroup()
        if p.get("show_foci"):
            for fx, fy in g["foci"]:
                extras.add(Dot(axes.c2p(fx, fy), color=COLOURS[2]))
        if p.get("show_latus_rectum"):
            (x0, y0), (x1, y1) = g["latus"]
            line = Line(axes.c2p(x0, y0), axes.c2p(x1, y1), color=COLOURS[1], stroke_width=6)
            extras.add(line, MathTex(rf"L=\frac{{2a^2}}{{b}}" if g["tall"] else rf"L=\frac{{2b^2}}{{a}}",
                                     font_size=30, color=COLOURS[1]).next_to(line, RIGHT, buff=0.25))
        group = self.place(VGroup(axes, curve, ticks, extras))
        self.play(Create(group[0]), run_time=self.anim(0.8))
        self.play(Create(group[1]), FadeIn(group[2]), run_time=self.anim(1.6))
        if len(group[3]):
            self.wait(max(self.seconds * 0.35 - self.time, 0))  # let the narration reach the chord first
            self.play(*[Create(m) if isinstance(m, Line) else FadeIn(m) for m in group[3]], run_time=self.anim(1.0))


class GridTable(Template):
    def draw(self) -> None:
        p = self.params
        table = Table(p["rows"], col_labels=[Text(h, font_size=28, weight=BOLD) for h in p["header"]],
                      element_to_mobject=Text, element_to_mobject_config={"font_size": 28},
                      include_outer_lines=True)
        self.play(FadeIn(self.place(table)), run_time=self.anim(1.0))


class AnswerReveal(Template):
    default_title = "Answer"

    def draw(self) -> None:
        p = self.params
        if not p["options"]:
            answer = Text(f"Answer: {p['correct']}", font_size=60, color=GREEN)
            self.play(FadeIn(self.place(answer)), run_time=self.anim(0.8))
            self.play(Create(SurroundingRectangle(answer, color=GREEN, buff=0.3)), run_time=self.anim(0.6))
            return
        rows = VGroup(*[Text(f"({o['label']})  {o['text']}", font_size=40) for o in p["options"]])
        rows.arrange(DOWN, aligned_edge=LEFT, buff=0.45)
        self.place(rows)
        reading = self.beat_starts[1] if len(self.beat_starts) > 1 else self.seconds * 0.4
        gap = max(reading * 0.8 / len(rows) - self.anim(0.5), 0)
        for row in rows:  # options appear one by one while they are read out
            self.play(FadeIn(row, shift=LEFT * 0.3), run_time=self.anim(0.5))
            self.wait(gap)
        if len(self.beat_starts) > 1:  # options and answer share a scene: highlight when the answer beat starts
            self.wait(max(self.beat_starts[-1] - self.time, 0))
        right = next(r for r, o in zip(rows, p["options"], strict=True) if o["label"] == p["correct"])
        self.play(right.animate.set_color(GREEN), Create(SurroundingRectangle(right, color=GREEN, buff=0.15)),
                  run_time=self.anim(0.8))


__all__ = ["TextCard", "EquationBuild", "FreeBody", "GraphLine", "NumberLineScene", "EllipseScene", "GridTable",
           "AnswerReveal"]
