"""LaTeX clean-up for equation lines the LLM writes. Deterministic, never an LLM.

sanitize(): string fixes run when a plan is finalised, before gate G2 (delimiters, Unicode, braces, specials).
fallback(): at render time, if an equation scene still fails, compile each line and show a failing one as plain text.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

_SYMBOLS = {
    "θ": r"\theta", "π": r"\pi", "ω": r"\omega", "α": r"\alpha", "β": r"\beta", "γ": r"\gamma", "δ": r"\delta",
    "λ": r"\lambda", "μ": r"\mu", "ρ": r"\rho", "σ": r"\sigma", "φ": r"\phi", "τ": r"\tau", "Δ": r"\Delta",
    "Ω": r"\Omega", "×": r"\times", "·": r"\cdot", "÷": r"\div", "≤": r"\leq", "≥": r"\geq", "≠": r"\neq",
    "≈": r"\approx", "∞": r"\infty", "→": r"\to", "±": r"\pm", "°": r"^{\circ}", "∫": r"\int", "∑": r"\sum",
    "−": "-", "–": "-", "’": "'",
}
_SUPER = dict(zip("⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻", "0123456789+-"))
_SUB = dict(zip("₀₁₂₃₄₅₆₇₈₉", "0123456789"))


def _balance(s: str) -> str:
    """Drop a closing brace with no opener; close what is left open. Escaped braces do not count."""
    out, depth, i = [], 0, 0
    while i < len(s):
        if s[i] == "\\" and i + 1 < len(s):
            out.append(s[i:i + 2])
            i += 2
            continue
        if s[i] == "{":
            depth += 1
        elif s[i] == "}":
            if depth == 0:
                i += 1
                continue
            depth -= 1
        out.append(s[i])
        i += 1
    return "".join(out) + "}" * depth


def sanitize(line: str) -> str:
    s = line.strip()
    s = re.sub(r"^\$\$?|\$\$?$", "", s).strip()  # $...$ or $$...$$ around the line
    s = re.sub(r"^\\[(\[]|\\[)\]]$", "", s).strip()  # \( ... \) or \[ ... \]
    s = s.replace("$", "")
    s = re.sub(r"√\s*\(([^()]*)\)", r"\\sqrt{\1}", s)  # √(5gR/7)
    s = re.sub(r"√\s*([\w.]+)", r"\\sqrt{\1}", s)  # √2, √gR
    s = re.sub("[⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻]+", lambda m: "^{" + "".join(_SUPER[c] for c in m.group()) + "}", s)
    s = re.sub("[₀₁₂₃₄₅₆₇₈₉]+", lambda m: "_{" + "".join(_SUB[c] for c in m.group()) + "}", s)
    s = "".join("{" + _SYMBOLS[c] + "}" if c in _SYMBOLS and _SYMBOLS[c].startswith("\\") else _SYMBOLS.get(c, c)
                for c in s)
    s = re.sub(r"(?<!\\)([%#])", r"\\\1", s)  # % starts a comment, # is a macro parameter
    s = re.sub(r"(\\\\\s*)+$", "", s)  # a trailing line break
    s = re.sub(r"[\^_]\s*$", "", s)  # a dangling ^ or _
    if s.count(r"\left") != s.count(r"\right"):  # unmatched pairs are an error; plain brackets are not
        s = re.sub(r"\\(left|right)(?![a-zA-Z])", "", s)
    return _balance(s).strip()


def sanitize_scene(scene: Any) -> Any:
    if isinstance(scene, dict) and scene.get("template") == "equation_build" and isinstance(scene.get("params"), dict) \
            and isinstance(scene["params"].get("lines"), list):
        scene["params"]["lines"] = [sanitize(x) if isinstance(x, str) else x for x in scene["params"]["lines"]]
    return scene


def as_text(line: str) -> str:
    """The line as plain text inside math mode, every special character escaped."""
    special = {"\\": r"\textbackslash{}", "{": r"\{", "}": r"\}", "_": r"\_", "^": r"\^{}", "&": r"\&",
               "%": r"\%", "#": r"\#", "$": r"\$", "~": r"\~{}"}
    return r"\text{" + "".join(special.get(c, c) for c in line) + "}"


def compiles(line: str, tex_dir: Path) -> bool:
    """Compile the line the way MathTex does (needs LaTeX; render extra)."""
    from manim import MathTex, tempconfig
    try:
        with tempconfig({"tex_dir": str(tex_dir)}):
            MathTex(line)
        return True
    except Exception:  # noqa: BLE001 - any LaTeX failure means the same thing here
        return False


def fallback(scene: dict[str, Any], tex_dir: Path) -> tuple[dict[str, Any], list[int]]:
    """The scene with each line that does not compile shown as plain text, and the indexes replaced."""
    lines = scene["params"]["lines"]
    bad = [i for i, line in enumerate(lines) if not compiles(line, tex_dir)]
    fixed = [as_text(line) if i in bad else line for i, line in enumerate(lines)]
    return {**scene, "params": {**scene["params"], "lines": fixed}}, bad
