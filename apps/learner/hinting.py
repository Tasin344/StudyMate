"""Hint mode and the learner model.

When a student asks the tutor for a hint, the concepts the question is about
are looked up in the course's concept map:

* their mastery adapts the hint (:func:`hint_plan`): low mastery gets one
  small first step and a guiding question, high mastery a brief nudge;
* the request itself is weak evidence that the student is stuck
  (:func:`record_hint_request`, after the answer, so the first token of the
  hint is never delayed by it).
"""

from __future__ import annotations

import logging

from django.conf import settings
from django.db.models import Q

logger = logging.getLogger("studymate.learner")

#: Most concepts a hint is adapted to (the ones named in the question).
MAX_CONCEPTS = 3

GENTLE = "gentle"
NUDGE = "nudge"


def _thresholds() -> tuple[float, float]:
    low = float(getattr(settings, "LEARNER_HINT_LOW_MASTERY", 0.4))
    high = float(getattr(settings, "LEARNER_HINT_HIGH_MASTERY", 0.8))
    return low, max(low, high)


def hint_plan(user, course, text: str) -> dict:
    """The concepts a hint request is about, their mastery and the hint depth.

    Returns ``{"concepts": [names], "mastery": {name: p}, "depth": "gentle" |
    "nudge" | None}``.  The depth is ``None`` (standard hints) when the
    question names no concept, when the student has no evidence on them yet
    or when their mastery is in between.
    """
    from .models import Concept, ConceptMastery
    from .services import concepts_named, mastery_for

    plan: dict = {"concepts": [], "mastery": {}, "depth": None}
    if course is None or course.owner_id != user.pk or not (text or "").strip():
        return plan
    found = concepts_named(Q(course=course), text=text)
    if not found:
        return plan
    found.sort(key=lambda concept: (-concept.importance, concept.order, concept.name))
    names = []
    for concept in found:
        if concept.name not in names:
            names.append(concept.name)
    names = names[:MAX_CONCEPTS]
    mastery = mastery_for(user, course, concept_names=names)
    plan["concepts"] = names
    plan["mastery"] = {name: mastery[name] for name in names if name in mastery}
    observed = ConceptMastery.objects.filter(
        user=user, concept__in=Concept.objects.filter(course=course, name__in=names),
    ).filter(Q(evidence_count__gt=0) | Q(inferred_weight__gt=0)).exists()
    if not observed or not plan["mastery"]:
        return plan
    lowest = min(plan["mastery"].values())
    low, high = _thresholds()
    if lowest < low:
        plan["depth"] = GENTLE
    elif lowest >= high:
        plan["depth"] = NUDGE
    return plan


def record_hint_request(user, course, plan: dict | None) -> int:
    """Log a hint request on the plan's concepts (weak negative evidence); never raises."""
    from .services import record_hint

    if not plan or not plan.get("concepts"):
        return 0
    try:
        return record_hint(user, course, concept_names=plan["concepts"])
    except Exception:  # noqa: BLE001 - a hint must never fail because of the learner model
        logger.exception("Could not record a hint request in course %s", getattr(course, "pk", None))
        return 0
