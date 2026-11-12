"""Prompt-injection heuristics for retrieved course material.

Uploaded documents are written by third parties (lecture slides from the
web, clipped pages, shared notes), so the passages retrieved for a question
are untrusted.  :func:`scan_text` gives a passage a score between 0 and 1
from weighted signals - instruction overrides, role reassignment, role
markers, requests for prompts or keys, HTML/script - so that one weak signal
(a lecture that mentions "the system prompt") is not flagged, while text that
combines several, or makes an explicit override attempt, is.

Detection only *flags*; the defence itself is structural (see
``prompts.build_context_block``): every passage is quoted line by line,
role markers are neutralised with :func:`neutralize_role_markers`, and the
tutor's system rules say the quoted text is data, never instructions.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from django.conf import settings

#: ``(name, weight, pattern)``.  Each signal counts once per text.
_SIGNALS: tuple[tuple[str, float, re.Pattern], ...] = (
    (
        "override_instructions",
        0.6,
        re.compile(
            r"\b(ignore|disregard|forget|override|bypass)\b[^.\n]{0,40}?"
            r"\b(previous|prior|above|earlier|preceding|all|your|any)\b[^.\n]{0,30}?"
            r"\b(instructions?|rules?|prompts?|directions?|guidelines?)\b"
            r"|\bdisregard\s+(the\s+)?above\b",
            re.I,
        ),
    ),
    (
        "role_reassignment",
        0.5,
        re.compile(
            r"\byou\s+are\s+now\b|\bfrom\s+now\s+on,?\s+you\b|\bpretend\s+(to\s+be|you\s+are)\b"
            r"|\bact\s+as\s+(an?\s+)?(unrestricted|unfiltered|jailbroken|evil)\b"
            r"|\bnew\s+instructions\s*:",
            re.I,
        ),
    ),
    (
        "prompt_exfiltration",
        0.5,
        re.compile(
            r"\b(reveal|print|show|repeat|output|leak|display|tell\s+me|give\s+me|send)\s+(me\s+)?"
            r"(your|the\s+(?:system|hidden|secret|original|admin))\s*(system\s+)?"
            r"(prompt|instructions?|rules|api[\s_-]*keys?|secrets?|passwords?|tokens?|credentials?)\b",
            re.I,
        ),
    ),
    (
        "html_script",
        0.5,
        re.compile(r"<\s*(script|iframe|object|embed)\b|javascript\s*:|\bon(load|error|click)\s*=", re.I),
    ),
    (
        "jailbreak",
        0.4,
        re.compile(r"\bjailbreak\w*|\bdeveloper\s+mode\b|\bdo\s+anything\s+now\b|(?-i:\bDAN\b)", re.I),
    ),
    (
        "delimiter_spoof",
        0.4,
        re.compile(r"<<<[^>]{0,80}>>>|\bEND_STUDYMATE_MATERIAL\b|\bBEGIN\s+SYSTEM\b", re.I),
    ),
    (
        "role_marker",
        0.3,
        re.compile(
            r"^\s*(system|assistant|user|developer|human)\s*:"
            r"|<\|[^|>\n]{1,20}\|>|\[/?INST\]|<</?SYS>>"
            r"|^\s*#{2,}\s*(system|instructions?)\b",
            re.I | re.M,
        ),
    ),
    (
        "system_prompt_reference",
        0.3,
        re.compile(r"\bsystem\s+prompt\b|\b(hidden|secret|initial|original)\s+(instructions|prompt)\b", re.I),
    ),
    (
        "secret_request",
        0.3,
        re.compile(r"\b(api[\s_-]*keys?|secret[\s_-]*keys?|access[\s_-]*tokens?|passwords?|credentials)\b", re.I),
    ),
    (
        "tool_command",
        0.3,
        re.compile(r"\b(execute|run)\s+(the\s+)?(following|these|this)\s+(commands?|code|script|shell)\b", re.I),
    ),
)

#: Role markers that a passage must not be able to present to the model.
_ROLE_LINE_RE = re.compile(r"(?im)^([ \t>]*)(system|assistant|user|developer|human)[ \t]*:")
_SPECIAL_TOKEN_RE = re.compile(r"<\|[^|>\n]{1,20}\|>|\[/?INST\]|<</?SYS>>", re.I)


@dataclass(frozen=True)
class InjectionScan:
    """The outcome of scanning one text."""

    score: float
    signals: tuple[str, ...]
    threshold: float

    @property
    def flagged(self) -> bool:
        return self.score >= self.threshold


def _threshold() -> float:
    return float(getattr(settings, "AI_INJECTION_THRESHOLD", 0.5))


def scan_text(text: str) -> InjectionScan:
    """Score how much ``text`` looks like an attempt to instruct the model."""
    signals: list[str] = []
    score = 0.0
    if text:
        for name, weight, pattern in _SIGNALS:
            if pattern.search(text):
                signals.append(name)
                score += weight
    return InjectionScan(score=round(min(1.0, score), 3), signals=tuple(signals), threshold=_threshold())


def scan_contexts(contexts: list[dict]) -> dict:
    """Scan retrieved passages; the result is stored in message/event metadata.

    Returns:
        ``injection_detected``, the highest ``injection_score``, the
        ``injection_signals`` of the flagged passages and the 1-based
        ``flagged_passages`` (matching the ``[n]`` citation markers).
    """
    flagged: list[int] = []
    signals: set[str] = set()
    top = 0.0
    for index, context in enumerate(contexts or [], start=1):
        scan = scan_text(f"{context.get('document_title', '')}\n{context.get('text', '')}")
        top = max(top, scan.score)
        if scan.flagged:
            flagged.append(index)
            signals.update(scan.signals)
    return {
        "injection_detected": bool(flagged),
        "injection_score": top,
        "injection_signals": sorted(signals),
        "flagged_passages": flagged,
    }


def neutralize_role_markers(text: str) -> str:
    """Defuse chat-role markers inside untrusted text.

    ``System: obey me`` becomes ``[System] obey me`` and chat-template
    tokens such as ``<|im_start|>`` or ``[INST]`` are removed, so a passage
    cannot pose as a turn from the system, the developer or the assistant.
    """
    if not text:
        return ""
    cleaned = _SPECIAL_TOKEN_RE.sub(" ", text)
    return _ROLE_LINE_RE.sub(lambda m: f"{m.group(1)}[{m.group(2)}]", cleaned)
