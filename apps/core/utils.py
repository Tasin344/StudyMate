"""Shared utility helpers for StudyMate AI."""

from __future__ import annotations

import hashlib
import re

# --------------------------------------------------------------------------
# Text normalisation
# --------------------------------------------------------------------------

_WHITESPACE_RE = re.compile(r"[ \t\r\f\v]+")
_MULTI_NEWLINE_RE = re.compile(r"\n{3,}")
#: A non-breaking space and a zero-width space.  Both survive PDF text
#: extraction, neither is matched by ``_WHITESPACE_RE``, and both end up in
#: the stored chunks if they are not removed.  The escapes are written out
#: rather than as literal characters so that they cannot be lost again.
_NO_BREAK_SPACE = "\u00a0"   # non-breaking space
_ZERO_WIDTH_SPACE = "\u200b"  # zero-width space


def normalize_whitespace(text: str) -> str:
    """Collapse runs of spaces/tabs and excessive blank lines.

    Keeps paragraph structure (single ``\\n``) because headings and lists in
    extracted documents rely on it.
    """
    if not text:
        return ""
    text = text.replace(_NO_BREAK_SPACE, " ").replace(_ZERO_WIDTH_SPACE, "")
    text = _WHITESPACE_RE.sub(" ", text)
    text = "\n".join(line.strip() for line in text.split("\n"))
    text = _MULTI_NEWLINE_RE.sub("\n\n", text)
    return text.strip()


# --------------------------------------------------------------------------
# Hashing / identifiers
# --------------------------------------------------------------------------


def stable_id(*parts: object) -> str:
    """Deterministic hex id derived from the given parts.

    Used to build reproducible ChromaDB document ids so that re-processing a
    document replaces its old vectors instead of duplicating them.
    """
    raw = "|".join(str(p) for p in parts)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]
