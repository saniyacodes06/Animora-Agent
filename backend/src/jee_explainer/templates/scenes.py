"""Manim scene templates, one class per catalogue entry (schemas/scene_catalogue.json).

A generated scene file subclasses one of these and sets `params` (already checked by gate G2) and
`duration` (seconds). Changing this file changes every render cache key.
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
    duration: float = 5.0

    def construct(self) -> None:
        title = self.params.get("title") or self.default_title
        if title:
            self.play(FadeIn(fit(Text(title, font_size=40, weight=BOLD), AREA_W, 0.8).to_edge(UP)),
                      run_time=self.anim(0.6))
        self.draw()
        self.wait(max(self.duration - self.time, 0.05))  # hold the last frame until the narration ends

    default_title = ""

    def anim(self, seconds: float) -> float:
        """Animation length, capped so a short scene still ends on time."""
        return min(seconds, max(self.duration * 0.15, 0.1))

    def place(self, m: Mobject) -> Mobject:
        return fit(m).move_to(AREA_CENTRE)

    def draw(self) -> None:
        raise NotImplementedError


class TextCard(Template):
    def draw(self) -> None:
        body = self.params.get("body", "")
        if body.strip():
            cpl = TEMPLATES["text_card"]["text_limits"]["body"][0]
            text = Text("\n".join(wrap_lines(body, cpl)), font_size=36, line_spacing=1.1)
            self.play(FadeIn(self.place(text)), run_time=self.anim(0.8))


class EquationBuild(Template):
    def draw(self) -> None:
        lines = VGroup(*[MathTex(line, font_size=46) for line in self.params["lines"]])
        lines.arrange(DOWN, aligned_edge=LEFT, buff=0.4)
        self.place(lines)
        for line in lines:
            self.play(Write(line), run_time=self.anim(1.2))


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
        axes = Axes(x_range=[x0, x1, (x1 - x0) / 5], y_range=[y0, y1, (y1 - y0) / 5], x_length=9, y_length=4.6,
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
        rows = VGroup(*[Text(f"({o['label']})  {o['text']}", font_size=36) for o in p["options"]])
        rows.arrange(DOWN, aligned_edge=LEFT, buff=0.4)
        self.place(rows)
        self.play(FadeIn(rows), run_time=self.anim(0.8))
        right = next(r for r, o in zip(rows, p["options"], strict=True) if o["label"] == p["correct"])
        self.play(right.animate.set_color(GREEN), Create(SurroundingRectangle(right, color=GREEN, buff=0.15)),
                  run_time=self.anim(0.8))


__all__ = ["TextCard", "EquationBuild", "FreeBody", "GraphLine", "NumberLineScene", "GridTable", "AnswerReveal"]
