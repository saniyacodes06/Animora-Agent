"""Fix D: the ellipse is drawn from a² and b², and the drawing matches the computed geometry within 5 percent."""

import math

import pytest

from jee_explainer.templates.scenes import ellipse_geometry, ellipse_mobjects


@pytest.mark.parametrize("a2, b2", [(4, 9), (20, 45)])
def test_drawn_ellipse_matches_computed(a2, b2):
    axes, curve, g = ellipse_mobjects(a2, b2)
    unit = axes.x_length / (2 * g["range"])  # scene units per maths unit (equal on both axes)
    assert math.isclose(curve.width / unit, 2 * math.sqrt(a2), rel_tol=0.05)
    assert math.isclose(curve.height / unit, 2 * math.sqrt(b2), rel_tol=0.05)


def test_question_geometry():
    g = ellipse_geometry(20, 45)  # maths_Main2: tall ellipse, c = 5, L = 8√5/3
    assert g["tall"] and math.isclose(g["c"], 5)
    assert math.isclose(g["latus_length"], 8 * math.sqrt(5) / 3)
    (x0, y0), (x1, y1) = g["latus"]
    assert y0 == y1 == g["c"] and math.isclose(x1, 20 / math.sqrt(45)) and x0 == -x1
