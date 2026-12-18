import shutil

import pytest

from jee_explainer.gates.latex import as_text, compiles, fallback, sanitize


@pytest.mark.parametrize("raw, clean", [
    ("$v = \\sqrt{gR}$", "v = \\sqrt{gR}"),
    ("\\[ a+b \\]", "a+b"),
    ("v = √(5gR/7)", "v = \\sqrt{5gR/7}"),
    ("v₀² = gR/3", "v_{0}^{2} = gR/3"),
    ("cos θ = 5/7", "cos {\\theta} = 5/7"),
    ("a × b ≤ c − d", "a {\\times} b {\\leq} c - d"),
    ("\\frac{1}{2 = x", "\\frac{1}{2 = x}"),
    ("x} + y", "x + y"),
    ("50% off", "50\\% off"),
    ("\\left( x \\right] + \\left[", "( x ] + ["),
    ("x^2 + y_ ", "x^2 + y"),
    ("a = b \\\\", "a = b"),
    ("\\{x\\} = 1", "\\{x\\} = 1"),  # escaped braces are not counted
])
def test_sanitize(raw, clean):
    assert sanitize(raw) == clean


def test_sanitized_lines_pass_the_gate_brace_check():
    from jee_explainer.gates.scene_gate import check_scene
    scene = {"id": "s01", "template": "equation_build",
             "params": {"title": "T", "lines": [sanitize("$\\frac{3}{4 v^2$")]}}
    assert check_scene(scene) == []


@pytest.mark.skipif(not shutil.which("latex"), reason="needs LaTeX")
def test_fallback_shows_only_the_broken_line_as_text(tmp_path):
    scene = {"id": "s01", "template": "equation_build", "params": {"lines": ["a^2 + b^2", "\\notacommand{x}"]}}
    fixed, bad = fallback(scene, tmp_path)
    assert bad == [1] and fixed["params"]["lines"][0] == "a^2 + b^2"
    assert compiles(fixed["params"]["lines"][1], tmp_path)
    assert as_text("a_b") == "\\text{a\\_b}"
