"""LaTeX in text a student reads, as plain text with Unicode symbols.

The model that reads scanned (and garbled-Bangla) PDF pages writes formulas in
LaTeX: the re-read model question paper came back as ``(ক) \\frac{\\vec{a} +
\\vec{b}}{2}`` and ``3\\hat{i} + 2\\hat{j}``, which past-paper questions, quiz
questions, citations and the viva show to students as code. :func:`latex_to_text`
turns the common forms into what a textbook prints: ``(a⃗ + b⃗)/2``,
``3î + 2ĵ``, ``x²``, ``√(16 − x²)``, ``log₂ 8``. The SPA applies the same rules
to model answers (frontend/src/lib/mathText.js).

Text without LaTeX is returned unchanged, except ``x^2`` -> ``x²``.
"""

from __future__ import annotations

import re

SUPERSCRIPT = dict(zip("0123456789+-=()nixyabcdekmrt−", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁿⁱˣʸᵃᵇᶜᵈᵉᵏᵐʳᵗ⁻"))
SUBSCRIPT = dict(zip("0123456789+-=()aeoxhklmnpstij", "₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎ₐₑₒₓₕₖₗₘₙₚₛₜᵢⱼ"))

SYMBOLS = {
    "times": "×", "cdot": "·", "div": "÷", "pm": "±", "mp": "∓", "leq": "≤", "le": "≤", "geq": "≥", "ge": "≥",
    "neq": "≠", "ne": "≠", "approx": "≈", "equiv": "≡", "infty": "∞", "pi": "π", "theta": "θ", "alpha": "α",
    "beta": "β", "gamma": "γ", "delta": "δ", "Delta": "Δ", "lambda": "λ", "mu": "μ", "sigma": "σ", "Sigma": "Σ",
    "omega": "ω", "Omega": "Ω", "phi": "φ", "epsilon": "ε", "rho": "ρ", "tau": "τ", "rightarrow": "→", "to": "→",
    "Rightarrow": "⇒", "leftarrow": "←", "Leftrightarrow": "⇔", "in": "∈", "notin": "∉", "subset": "⊂",
    "subseteq": "⊆", "cup": "∪", "cap": "∩", "emptyset": "∅", "therefore": "∴", "because": "∵", "angle": "∠",
    "triangle": "△", "circ": "°", "degree": "°", "sum": "Σ", "int": "∫", "partial": "∂", "nabla": "∇",
    "forall": "∀", "exists": "∃", "perp": "⊥", "parallel": "∥", "cdots": "⋯", "ldots": "…", "dots": "…",
    "log": "log", "ln": "ln", "sin": "sin", "cos": "cos", "tan": "tan", "cot": "cot", "sec": "sec", "csc": "cosec",
    "lim": "lim", "max": "max", "min": "min", "exp": "exp",
}
BLACKBOARD = {"R": "ℝ", "N": "ℕ", "Z": "ℤ", "Q": "ℚ", "C": "ℂ"}
_GROUP = r"\{([^{}]*)\}"
#: Text is LaTeX only with a real LaTeX command, a braced script or a $...$ holding LaTeX: code in a
#: CS course ("printf(\"\\n\")", "arr_1"), file paths and "$5 and $10" are not.
_LATEX_RE = re.compile(
    r"\\(?:[dt]?frac|sqrt|vec|hat|widehat|bar|overline|times|cdot|div|pm|leq?|geq?|neq?|approx|infty|pi|theta"
    r"|alpha|beta|gamma|delta|lambda|sigma|omega|log|ln|sin|cos|tan|left|right|mathbb|mathrm|text|rightarrow"
    r"|Rightarrow|circ|angle|triangle|therefore|sum|int|lim)(?![A-Za-z])|[\^_]\{|\$[^$\n]*[\\^_{][^$\n]*\$"
)


def _simple(text: str) -> bool:
    """One term needs no brackets: "a", "12", "x²", "a⃗" - not "a + b"."""
    return bool(re.fullmatch(r"[\w\u0300-\u036f\u0980-\u09ff\u20d0-\u20ff²³¹⁰-⁹ⁿ·.]+", text.strip()))


def _wrap(text: str) -> str:
    text = text.strip()
    return text if _simple(text) else f"({text})"


def _script(text: str, table: dict, mark: str) -> str:
    text = text.strip()
    if text and all(ch in table for ch in text):
        return "".join(table[ch] for ch in text)
    return f"{mark}{_wrap(text)}"


def _fraction(match: re.Match) -> str:
    """``a/b``; ``(1/2)BC⃗`` when a term follows or precedes it ("1/2BC⃗" reads as 1/(2BC))."""
    text = f"{_wrap(match.group(1))}/{_wrap(match.group(2))}"
    after = match.string[match.end():match.end() + 1]
    before = match.string[match.start() - 1:match.start()] if match.start() else ""
    touching = (after and (after.isalnum() or after in "(\\")) or (before and before.isalnum())
    return f"({text})" if touching else text


def _accent(letters: str, combining: str) -> str:
    letters = letters.strip()
    if letters in ("i", "j") and combining == "\u0302":
        return {"i": "î", "j": "ĵ"}[letters]
    return f"{letters}{combining}"


def latex_to_text(text: str) -> str:
    """``text`` with its LaTeX written as plain text (see the module docstring)."""
    if not text:
        return text
    if not _LATEX_RE.search(text):
        return re.sub(r"(?<=[\w)])\^(\d+)\b", lambda m: _script(m.group(1), SUPERSCRIPT, "^"), text)
    out = text
    out = re.sub(r"\$\$(.+?)\$\$|\$([^$\n]*[\\^_{][^$\n]*)\$", lambda m: m.group(1) or m.group(2), out, flags=re.S)
    out = re.sub(r"\\[()\[\]]", "", out)
    out = re.sub(r"\\(?:left|right|big|Big|bigg|Bigg)(?=[()\[\]|.\\])\.?", "", out)
    out = re.sub(r"\\(?:text|mathrm|mathbf|mathit|operatorname|textbf|textit|mbox)" + _GROUP, r"\1", out)
    out = re.sub(r"\\mathbb\{([A-Z])\}", lambda m: BLACKBOARD.get(m.group(1), m.group(1)), out)
    out = re.sub(r"\\(?:quad|qquad|,|;|:|!|\s)", " ", out)
    out = out.replace("\\{", "{").replace("\\}", "}").replace("\\%", "%")
    for _ in range(6):  # innermost groups first, then the ones around them
        before = out
        out = re.sub(r"\\vec" + _GROUP, lambda m: _accent(m.group(1), "\u20d7"), out)
        out = re.sub(r"\\(?:hat|widehat)" + _GROUP, lambda m: _accent(m.group(1), "\u0302"), out)
        out = re.sub(r"\\(?:bar|overline)" + _GROUP, lambda m: _accent(m.group(1), "\u0305"), out)
        out = re.sub(r"\\[dt]?frac" + _GROUP + _GROUP, _fraction, out)
        out = re.sub(r"\\sqrt\[([^\]]+)\]" + _GROUP,
                     lambda m: f"{_script(m.group(1), SUPERSCRIPT, '')}√{_wrap(m.group(2))}", out)
        out = re.sub(r"\\sqrt" + _GROUP, lambda m: f"√{_wrap(m.group(1))}", out)
        out = re.sub(r"\\sqrt\s*([0-9A-Za-z])", r"√\1", out)  # "\\sqrt3", "\\sqrt x"
        out = re.sub(r"\^\{\\circ\}|\^\\circ", "°", out)
        out = re.sub(r"\^" + _GROUP, lambda m: _script(m.group(1), SUPERSCRIPT, "^"), out)
        out = re.sub(r"_" + _GROUP, lambda m: _script(m.group(1), SUBSCRIPT, "_"), out)
        if out == before:
            break
    # Known commands only: "\\nelse" or "\\total" in a code sample stays as it is.
    out = re.sub(r"\\([A-Za-z]+)", lambda m: SYMBOLS.get(m.group(1), m.group(0)), out)
    # Subscripts first: "\\log_n^m" is log base n of m to the m-th power -> "logₙᵐ".
    out = re.sub(r"(?<=[A-Za-z)])_([0-9a-z])(?!\w)", lambda m: _script(m.group(1), SUBSCRIPT, "_"), out)
    out = re.sub(r"(?<=[\w)])\^([0-9a-z])", lambda m: _script(m.group(1), SUPERSCRIPT, "^"), out)
    return re.sub(r"[ \t]{2,}", " ", out)
