"""Answer marking: a written exam answer marked out of the question's marks.

The student answers a past-paper question (or their own) by typing or by
photographing handwritten pages; photos are read verbatim first
(:func:`read_photos`) and the student corrects the transcript, so a misread word
never costs marks. :func:`mark` asks the model for a marking scheme built from
the student's own material - points that add up to the question's marks, each
made / partial / missing with the student's words that earned it - and then
applies the trust rules itself (docs/superpowers/specs/2026-11-21-answer-marking-design.md):

- the scheme is rescaled to the question's marks and rounded to half marks
  (largest remainder); each award keeps its share of its point; the total is
  the sum, never the model's arithmetic;
- a quote that is not in the answer is dropped;
- a source must be a passage that was in the prompt (mapped to document + page).

The score is mastery evidence (``Source.WRITTEN``) for the question's concepts.
"""

from __future__ import annotations

import json
import logging
import math
import re
from dataclasses import dataclass

from django.conf import settings
from django.db import transaction
from django.db.models import Q

from apps.ai_engine.exceptions import AIEngineError
from apps.ai_engine.gemini_client import GeminiClient
from apps.ai_engine.generation import GenerationService
from apps.ai_engine.ocr import ocr_available
from apps.ai_engine.prompts import ANSWER_PHOTO_PROMPT
from apps.ai_engine.schemas import MarkedAnswer, MarkedPoint  # noqa: F401 - re-exported for callers

from . import services
from .models import PastQuestion, WrittenAnswer

logger = logging.getLogger(__name__)

#: Photo types the model reads (HEIC: iPhone camera default).
PHOTO_TYPES = {"image/jpeg", "image/png", "image/webp", "image/heic", "image/heif"}
#: Marks a question may be worth.
MIN_MARKS, MAX_MARKS = 0.5, 100.0
#: Mastery weight of one marked answer (a long answer is strong evidence).
WEIGHT = 1.0


class MarkingFailed(Exception):
    """The model could not mark the answer (unavailable, over quota or an empty scheme)."""


class PhotosUnavailable(Exception):
    """Photos cannot be read here: no Gemini model (offline / local provider) or turned off."""


class PhotosUnreadable(Exception):
    """No handwriting could be read in the photos."""


# -- reading photos -----------------------------------------------------------
_READ_SCHEMA = {
    "type": "object",
    "properties": {"text": {"type": "string"}, "readable": {"type": "boolean"}},
    "required": ["text", "readable"],
}


def read_photos(photos: list[tuple[bytes, str]]) -> str:
    """The text of handwritten pages ``[(bytes, mime type), ...]``, in order, verbatim."""
    if not photos:
        return ""
    if not ocr_available():
        raise PhotosUnavailable()
    client = GeminiClient()
    pages = []
    for data, mime_type in photos:
        try:
            raw = client.read_file(
                data, ANSWER_PHOTO_PROMPT, mime_type=mime_type, response_schema=_READ_SCHEMA,
                max_output_tokens=4096, model=(getattr(settings, "OCR_MODEL", "") or "").strip() or None,
                timeout=float(settings.OCR_REQUEST_TIMEOUT), deadline=float(settings.OCR_CALL_DEADLINE),
            )
        except AIEngineError as exc:
            logger.warning("Answer photo could not be read: %s", exc)
            raise PhotosUnavailable() from exc
        try:
            reply = json.loads(raw or "{}")
        except ValueError:
            reply = {}
        text = str(reply.get("text") or "").strip() if isinstance(reply, dict) else ""
        if text and reply.get("readable", True) is not False:
            pages.append(text)
    if not pages:
        raise PhotosUnreadable()
    return "\n\n".join(pages)


# -- the trust rules ------------------------------------------------------------
def _halves(value: float) -> float:
    return math.floor(value * 2 + 0.5) / 2


def _scheme_marks(raw: list[float], total: float) -> list[float]:
    """``raw`` rescaled to ``total`` in half marks (largest remainder), each point at least half a mark."""
    raw = [max(0.0, float(m or 0)) for m in raw]
    if sum(raw) <= 0:
        raw = [1.0] * len(raw)
    scale = total / sum(raw)
    exact = [m * scale * 2 for m in raw]  # in half marks
    units = [max(1, math.floor(e)) for e in exact]
    wanted = round(total * 2)
    order = sorted(range(len(exact)), key=lambda i: exact[i] - math.floor(exact[i]), reverse=True)
    step = 0
    while sum(units) < wanted:
        units[order[step % len(order)]] += 1
        step += 1
    while sum(units) > wanted and any(u > 1 for u in units):
        i = max(range(len(units)), key=lambda k: (units[k] - exact[k], units[k]))
        if units[i] == 1:
            break
        units[i] -= 1
    return [u / 2 for u in units]


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", (text or "").casefold())).strip()


def _source(number, contexts: list[dict]) -> dict | None:
    if not isinstance(number, int) or not 1 <= number <= len(contexts):
        return None
    context = contexts[number - 1]
    return {
        "document": str(context.get("document_id") or "") or None,
        "title": context.get("document_title") or "",
        "page": context.get("page_number"),
    }


def payload(output: MarkedAnswer, *, marks: float, answer: str, contexts: list[dict]) -> dict:
    """The marked answer after the trust rules (see the module docstring)."""
    points = [p for p in output.points if (p.point or "").strip()][:8]
    if not points:
        raise MarkingFailed("The model returned no marking scheme.")
    scheme = _scheme_marks([p.marks for p in points], marks)
    answer_norm = _norm(answer)
    rows = []
    for point, worth in zip(points, scheme):
        share = min(1.0, max(0.0, (point.awarded or 0) / point.marks)) if point.marks and point.marks > 0 else 0.0
        awarded = min(worth, _halves(share * worth))
        status = "made" if awarded >= worth else "missing" if awarded <= 0 else "partial"
        quote = (point.quote or "").strip()
        if status == "missing" or not quote or _norm(quote) not in answer_norm:
            quote = ""
        rows.append({
            "point": point.point.strip(), "marks": worth, "awarded": awarded, "status": status,
            "quote": quote[:300], "source": _source(point.source, contexts),
        })
    return {
        "points": rows,
        "awarded": sum(r["awarded"] for r in rows),
        "errors": [e.strip() for e in output.errors if e.strip()][:6],
        "comment": output.comment.strip(),
        "model_answer": output.model_answer.strip(),
        "next_time": output.next_time.strip(),
    }


# -- marking ------------------------------------------------------------------
def _concepts(course, question: str, past_question: PastQuestion | None) -> list:
    if past_question is not None:
        linked = list(past_question.concepts.all())
        if linked:
            return linked
    return services.concepts_named(Q(course=course), text=question)


def mark(user, course, *, question: str, marks: float, answer: str,
         past_question: PastQuestion | None = None, source: str = WrittenAnswer.Source.TYPED) -> WrittenAnswer:
    """Mark ``answer`` to ``question`` out of ``marks`` (raises MarkingFailed, or QuotaExceeded)."""
    from apps.core.models import UsageEvent
    from apps.core.usage import GENERATION, enforce_quota, record_ai_usage, track_ai_usage

    enforce_quota(user, GENERATION)  # QuotaExceeded: the view answers 429 with the reset time
    service = GenerationService()
    try:
        with track_ai_usage() as collector:
            context = service.build_context(user_id=str(user.pk), course_id=str(course.pk), query=question,
                                            top_k=max(settings.RAG_TOP_K, 10))
            output = service.mark_written_answer(question=question, marks=marks, student_answer=answer,
                                                 contexts=context.contexts)
    except AIEngineError as exc:
        logger.info("Answer marking for course %s failed: %s", course.pk, exc)
        raise MarkingFailed(str(exc)) from exc
    result = payload(output, marks=marks, answer=answer, contexts=context.contexts)
    concepts = _concepts(course, question, past_question)
    result["concepts"] = [{"id": c.pk, "name": c.name} for c in concepts]
    with transaction.atomic():
        attempt = WrittenAnswer.objects.create(
            user=user, course=course, past_question=past_question, question=question, marks=marks,
            answer=answer, source=source, awarded=result["awarded"], result=result,
        )
        if concepts:
            evidence = [services.Evidence(c.pk, result["awarded"] / marks, WEIGHT, services.Source.WRITTEN)
                        for c in concepts]
            services.record(user, course, evidence)
    record_ai_usage(user, UsageEvent.EventType.ANSWER_FEEDBACK, collector=collector, course=course,
                    description=f"Marked a written answer ({result['awarded']:g}/{marks:g})"[:255],
                    metadata={"feature": "marking", "answer": attempt.pk, "source": source})
    return attempt


# -- presentation --------------------------------------------------------------
def question_label(question: PastQuestion) -> str:
    paper = question.paper
    term = f" {paper.term}" if paper.term else ""
    return f"{paper.year}{term} · Q{question.number}"


@dataclass
class Summary:
    """A row of the history."""

    attempt: WrittenAnswer

    def data(self, full: bool = False) -> dict:
        a = self.attempt
        row = {
            "id": a.pk, "course": str(a.course_id), "question": a.question, "marks": a.marks, "awarded": a.awarded,
            "source": a.source, "created_at": a.created_at.isoformat(),
            "past_question": a.past_question_id,
            "label": question_label(a.past_question) if a.past_question_id else "",
        }
        if full:
            row.update({"answer": a.answer, **{k: v for k, v in (a.result or {}).items() if k != "awarded"}})
        return row
