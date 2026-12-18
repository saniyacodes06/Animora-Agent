"""The theme (templates/theme.yaml) stays readable: contrast on the background, WCAG formula."""
from jee_explainer.templates.scenes import FONT, THEME


def _luminance(hex_colour: str) -> float:
    rgb = [int(hex_colour.lstrip("#")[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def contrast(a: str, b: str) -> float:
    hi, lo = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def test_text_and_roles_are_readable_on_the_background():
    bg = THEME["background"]
    assert contrast(THEME["text"], bg) >= 7 and contrast(THEME["title"], bg) >= 7  # body text: WCAG AAA
    for role, colour in THEME["roles"].items():
        assert contrast(colour, bg) >= 4.5, role  # coloured text and lines: WCAG AA
    assert contrast(THEME["muted"], bg) >= 3  # guides only, never body text


def test_a_theme_font_is_used():
    assert FONT in THEME["fonts"]  # not the fallback (old-style figures made 0 look like o)
