"""Knowledge tracing on a course's concept map.

Public entry points:

* ``quiz_feedback(attempt)``: record a graded attempt and return the mastery
  changes and the root cause for the quiz results page (never raises).
* ``flashcard_reviewed(user, card, ...)``: record a flashcard review (never raises).
* ``record_hint(user, course, text=..., concept_names=...)``: a tutor hint
  request, weak negative evidence on the concepts it is about.
* ``mastery_for(user, course=None, concept_names=None)``: ``{concept name: probability}``.
* ``diagnose(user, course)``: root causes and the next best step.
* ``create_repair_session(user, concept)``: a short quiz, the right flashcards
  and the reader page for one concept.
* ``replay`` / ``backfill`` / ``fit_course``: recompute from the event log.

The maths lives in ``apps.learner.bkt``; this module maps database rows to it.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone

from . import bkt
from .linking import ConceptIndex, link_items
from .models import (
    Concept,
    ConceptEdge,
    ConceptMap,
    ConceptMastery,
    FlashcardConcept,
    LinkMethod,
    MasteryEvent,
    QuestionConcept,
)
from .text import normalize_key

logger = logging.getLogger("studymate.learner")

Source = MasteryEvent.Source

#: SM-2 quality (0-5) of a flashcard review -> correctness (again 0, hard 0.6, good/easy 1).
FLASHCARD_SCORE = {0: 0.0, 1: 0.0, 2: 0.2, 3: 0.6, 4: 1.0, 5: 1.0}
#: An answer scoring below this counts as missed.
MISSED_BELOW = 0.5
#: Course-level diagnosis looks at this many recent observations.
DIAGNOSIS_EVENTS = 200
#: Most observations used to fit a course's parameters.
FIT_MAX_OBSERVATIONS = 2000
#: Flashcards included in a repair session.
REPAIR_CARDS = 8
#: Fewer linked questions than this and a repair session tries to generate more.
REPAIR_MIN_QUESTIONS = 3
# A repair quiz opened again within this window and not taken yet is reused (the page caches it as long).
REPAIR_REUSE_WINDOW = timedelta(minutes=30)


# ---------------------------------------------------------------------------
# Parameters and graph
# ---------------------------------------------------------------------------
def default_params() -> bkt.Params:
    return bkt.Params(
        p_init=float(settings.LEARNER_BKT_P_INIT),
        p_learn=float(settings.LEARNER_BKT_P_LEARN),
        p_guess=float(settings.LEARNER_BKT_P_GUESS),
        p_slip=float(settings.LEARNER_BKT_P_SLIP),
    )


def params_for(course) -> bkt.Params:
    """The course's fitted parameters, or the configured defaults until it has enough data."""
    state = ConceptMap.objects.filter(course=course).first()
    if state is not None and state.fitted_on:
        return bkt.Params(state.p_init, state.p_learn, state.p_guess, state.p_slip)
    return default_params()


@dataclass
class Graph:
    concepts: dict = field(default_factory=dict)  # id -> Concept
    prerequisites: dict = field(default_factory=lambda: defaultdict(list))  # id -> [(prerequisite id, weight)]
    dependents: dict = field(default_factory=lambda: defaultdict(list))  # id -> [(dependent id, weight)]
    edges: list = field(default_factory=list)


def course_graph(course) -> Graph:
    graph = Graph()
    for concept in Concept.objects.filter(course=course).select_related("source_document"):
        graph.concepts[concept.pk] = concept
    for edge in ConceptEdge.objects.filter(course=course):
        graph.prerequisites[edge.dependent_id].append((edge.prerequisite_id, edge.weight))
        graph.dependents[edge.prerequisite_id].append((edge.dependent_id, edge.weight))
        graph.edges.append(edge)
    return graph


# ---------------------------------------------------------------------------
# Recording observations
# ---------------------------------------------------------------------------
@dataclass
class Evidence:
    concept_id: int
    score: float
    weight: float
    source: str
    question_id: object = None
    flashcard_id: object = None
    attempt_id: object = None
    occurred_at: object = None

    @property
    def is_direct(self) -> bool:
        return self.source in (Source.QUIZ, Source.FLASHCARD, Source.TEACHBACK, Source.VIVA, Source.WRITTEN)


@dataclass
class Change:
    before: float
    after: float = 0.0
    order: int = 0
    answered: int = 0
    correct: float = 0.0
    inferred_weight: float = 0.0
    #: No answer and no inference before this batch: ``before`` is only the prior.
    untested: bool = False


def _untested(row) -> bool:
    return row is None or (not row.evidence_count and not row.inferred_weight)


def _item(evidence: Evidence) -> bkt.Item:
    return bkt.Item(evidence.concept_id, evidence.score, evidence.weight, evidence.is_direct)


def batches(evidence: list) -> list[list]:
    """Consecutive observations of one quiz attempt form a batch; anything else is observed alone."""
    groups: list[list] = []
    for item in evidence:
        if groups and item.attempt_id is not None and groups[-1][-1].attempt_id == item.attempt_id:
            groups[-1].append(item)
        else:
            groups.append([item])
    return groups


def record(user, course, evidence: list[Evidence], *, graph: Graph | None = None) -> tuple[dict, Graph]:
    """Apply ``evidence`` as one batch, log it and save the new mastery; ``({concept id: Change}, graph)``."""
    graph = graph or course_graph(course)
    evidence = [e for e in evidence if e.concept_id in graph.concepts]
    if not evidence:
        return {}, graph
    params = params_for(course)
    now = timezone.now()
    with transaction.atomic():
        rows = {m.concept_id: m for m in ConceptMastery.objects.select_for_update().filter(user=user, course=course)}
        tracer = bkt.Tracer(params, graph.prerequisites, state={cid: m.probability for cid, m in rows.items()},
                            counts={cid: m.evidence_count for cid, m in rows.items()},
                            inferred={cid: m.inferred_weight for cid, m in rows.items()})
        changes: dict[int, Change] = {}
        events = []
        results = tracer.observe_batch([_item(e) for e in evidence])
        for item, result in zip(evidence, results):
            change = changes.setdefault(item.concept_id, Change(before=result.before, order=len(changes),
                                                                untested=_untested(rows.get(item.concept_id))))
            if item.is_direct:
                change.answered += 1
                change.correct += item.score
            events.append(MasteryEvent(
                user=user, concept_id=item.concept_id, course=course, source=item.source, score=item.score,
                weight=item.weight, p_before=result.before, p_after=result.after, question_id=item.question_id,
                flashcard_id=item.flashcard_id, attempt_id=item.attempt_id, occurred_at=item.occurred_at or now,
            ))
        for result in results:
            for prerequisite, (old, _new, weight) in result.inferred.items():
                inferred = changes.setdefault(prerequisite, Change(before=old, order=len(changes),
                                                                   untested=_untested(rows.get(prerequisite))))
                inferred.inferred_weight += weight
        MasteryEvent.objects.bulk_create(events)
        new_rows, updated = [], []
        for concept_id, change in changes.items():
            change.after = tracer.probability(concept_id)
            row = rows.get(concept_id)
            if row is None:
                row = ConceptMastery(user=user, concept_id=concept_id, course=course)
                new_rows.append(row)
            else:
                updated.append(row)
            row.probability = change.after
            row.updated_at = now
            row.evidence_count += change.answered
            row.inferred_weight = tracer.inferred[concept_id]
            if change.answered:
                row.last_observed_at = max((e.occurred_at for e in events if e.concept_id == concept_id), default=now)
        ConceptMastery.objects.bulk_create(new_rows)
        ConceptMastery.objects.bulk_update(
            updated, ["probability", "evidence_count", "inferred_weight", "last_observed_at", "updated_at"],
        )
    return changes, graph


def question_links(course, questions) -> dict:
    """``{question id: [(concept id, weight)]}``; unlinked questions are linked first."""
    questions = list(questions)
    if not questions:
        return {}
    link_items(course, questions=questions, flashcards=[], only_unlinked=True)
    links = defaultdict(list)
    for question_id, concept_id, weight in QuestionConcept.objects.filter(question__in=questions).values_list(
            "question_id", "concept_id", "weight"):
        links[question_id].append((concept_id, weight))
    return links


def flashcard_links(course, cards) -> dict:
    cards = list(cards)
    if not cards:
        return {}
    link_items(course, questions=[], flashcards=cards, only_unlinked=True)
    links = defaultdict(list)
    for card_id, concept_id, weight in FlashcardConcept.objects.filter(flashcard__in=cards).values_list(
            "flashcard_id", "concept_id", "weight"):
        links[card_id].append((concept_id, weight))
    return links


def _attempt_evidence(attempt) -> list[Evidence]:
    responses = list(attempt.responses.select_related("question").order_by("question__order", "created_at"))
    links = question_links(attempt.course, [r.question for r in responses])
    return [
        Evidence(concept_id, float(r.score), weight, Source.QUIZ, question_id=r.question_id, attempt_id=attempt.pk,
                 occurred_at=attempt.completed_at)
        for r in responses
        for concept_id, weight in links.get(r.question_id, ())
    ]


def _missed(evidence) -> tuple[dict, dict]:
    """Weighted misses for ranking and plain counts for display, per concept."""
    weighted: dict = defaultdict(float)
    counts: dict = defaultdict(int)
    for item in evidence:
        if item.score < MISSED_BELOW:
            weighted[item.concept_id] += item.weight * (1.0 - item.score)
            counts[item.concept_id] += 1
    return weighted, counts


def quiz_feedback(attempt) -> dict:
    """Record a graded attempt; the payload the results page animates (never raises)."""
    try:
        if not attempt.course_id:
            return {"mastery_updates": [], "root_cause": None}
        evidence = _attempt_evidence(attempt)
        changes, graph = record(attempt.user, attempt.course, evidence)
        updates = [
            {
                "concept": concept_id,
                "name": graph.concepts[concept_id].name,
                "before": round(change.before, 4),
                "after": round(change.after, 4),
                "answered": change.answered,
                "correct": round(change.correct, 2),
                "inferred": not change.answered,
                "untested_before": change.untested,
            }
            for concept_id, change in sorted(changes.items(), key=lambda kv: (not kv[1].answered, kv[1].order))
        ]
        probabilities = _probabilities(attempt.user, attempt.course, graph)
        weighted, counts = _missed(evidence)
        causes = bkt.rank_root_causes(lambda c: probabilities.get(c, 0.0), graph.prerequisites, weighted)
        _maybe_fit(attempt.course)
        return {
            "mastery_updates": updates,
            "root_cause": _cause_payload(causes[0], graph, probabilities, counts,
                                         _evidence_counts(attempt.user, attempt.course)) if causes else None,
        }
    except Exception:  # noqa: BLE001 - the learner model must never break a quiz submission
        logger.exception("Could not update mastery for attempt %s", getattr(attempt, "pk", None))
        return {"mastery_updates": [], "root_cause": None}


def flashcard_reviewed(user, card, *, quality=None, rating=None, was_correct=None, when=None) -> None:
    """Record one flashcard review as an observation on the card's concepts (never raises)."""
    try:
        from apps.quizzes.scheduling import quality_for

        course = card.deck.course
        if course is None:
            return
        score = FLASHCARD_SCORE[quality_for(quality=quality, rating=rating, was_correct=was_correct)]
        links = flashcard_links(course, [card])
        evidence = [Evidence(concept_id, score, weight, Source.FLASHCARD, flashcard_id=card.pk, occurred_at=when)
                    for concept_id, weight in links.get(card.pk, ())]
        record(user, course, evidence)
    except Exception:  # noqa: BLE001 - never break a review
        logger.exception("Could not update mastery for flashcard %s", getattr(card, "pk", None))


def concepts_named(course_filter: Q, *, text: str = "", concept_names=None) -> list[Concept]:
    """Concepts (in the courses selected by ``course_filter``) named by ``concept_names`` or found in ``text``."""
    concepts = list(Concept.objects.filter(course_filter))
    found: dict[int, Concept] = {}
    if concept_names:
        wanted = {normalize_key(name) for name in concept_names if name}
        for concept in concepts:
            if concept.key in wanted or wanted.intersection(concept.aliases or []):
                found[concept.pk] = concept
    if text:
        by_course = defaultdict(list)
        for concept in concepts:
            by_course[concept.course_id].append(concept)
        for items in by_course.values():
            for concept, _ in ConceptIndex(items).find(text):
                found[concept.pk] = concept
    return list(found.values())


def record_hint(user, course, *, text: str = "", concept_names=None) -> int:
    """A hint request about ``text`` / ``concept_names``: weak negative evidence. Returns concepts touched."""
    concepts = concepts_named(Q(course=course), text=text, concept_names=concept_names)
    weight = float(settings.LEARNER_HINT_WEIGHT)
    if not concepts or weight <= 0:
        return 0
    changes, _ = record(user, course, [Evidence(c.pk, 0.0, weight, Source.HINT) for c in concepts])
    return len(changes)


# ---------------------------------------------------------------------------
# Reading mastery
# ---------------------------------------------------------------------------
def _probabilities(user, course, graph: Graph | None = None) -> dict:
    stored = dict(ConceptMastery.objects.filter(user=user, course=course).values_list("concept_id", "probability"))
    p_init = params_for(course).p_init
    concepts = graph.concepts if graph is not None else Concept.objects.filter(course=course).values_list(
        "pk", flat=True)
    return {cid: stored.get(cid, p_init) for cid in concepts}


def mastery_for(user, course=None, concept_names=None) -> dict:
    """``{concept name: probability}`` for the user's concepts (one course, or all of theirs).

    With ``concept_names`` only the concepts with those names (or aliases)
    are returned.  Concepts without evidence have the course's prior.
    """
    scope = Q(course=course) if course is not None else Q(course__owner=user)
    if course is not None and course.owner_id != user.pk:
        return {}
    if concept_names is not None:
        concepts = concepts_named(scope, concept_names=concept_names)
    else:
        concepts = list(Concept.objects.filter(scope))
    stored = dict(ConceptMastery.objects.filter(user=user, concept__in=concepts).values_list(
        "concept_id", "probability"))
    priors: dict = {}
    result: dict[str, float] = {}
    for concept in concepts:
        if concept.course_id not in priors:
            priors[concept.course_id] = params_for(concept.course_id).p_init
        p = round(stored.get(concept.pk, priors[concept.course_id]), 4)
        result[concept.name] = min(p, result.get(concept.name, 1.0))
    return result


def due_cards(user, course) -> dict:
    """``{concept id: due flashcards}``."""
    rows = FlashcardConcept.objects.filter(
        concept__course=course, flashcard__user=user, flashcard__next_review_at__lte=timezone.now(),
    ).values("concept_id").annotate(n=Count("flashcard", distinct=True))
    return {row["concept_id"]: row["n"] for row in rows}


def _concept_ref(concept: Concept, probabilities: dict, known: dict | None = None) -> dict:
    """A concept as other payloads mention it.  With ``known`` (see ``_known``) it also says how
    much evidence there is and its band, so an untested concept is never shown as the prior's 20%."""
    ref = {
        "id": concept.pk,
        "name": concept.name,
        "mastery": round(probabilities.get(concept.pk, 0.0), 4),
        "source_document": str(concept.source_document_id) if concept.source_document_id else None,
        "source_page": concept.source_page,
    }
    if known is not None:
        evidence, inferred = known.get(concept.pk, (0, 0.0))
        ref["evidence"] = evidence
        ref["band"] = band(probabilities.get(concept.pk, 0.0), evidence, inferred)
    return ref


def _evidence_counts(user, course) -> dict:
    return dict(ConceptMastery.objects.filter(user=user, course=course).values_list("concept_id", "evidence_count"))


def _known(user, course) -> dict:
    """``{concept id: (answers, inferred weight)}`` for the concepts the student has a mastery row for."""
    rows = ConceptMastery.objects.filter(user=user, course=course).values_list("concept_id", "evidence_count", "inferred_weight")
    return {cid: (n, w) for cid, n, w in rows}


def _cause_payload(cause: bkt.RootCause, graph: Graph, probabilities: dict, counts: dict, evidence: dict) -> dict:
    concept = graph.concepts[cause.concept]
    dependents = sorted(cause.dependents, key=lambda c: (-counts.get(c, 0), graph.concepts[c].order))
    return {
        **_concept_ref(concept, probabilities),
        "kind": cause.kind,
        "score": round(cause.score, 4),
        "missed": counts.get(cause.concept, 0),
        "evidence": evidence.get(cause.concept, 0),
        "dependents": [
            {**_concept_ref(graph.concepts[c], probabilities), "missed": counts.get(c, 0)} for c in dependents
        ],
    }


def diagnose(user, course, *, limit: int = 3) -> dict:
    """Root causes of the recent misses and the next best step for ``user`` in ``course``."""
    graph = course_graph(course)
    probabilities = _probabilities(user, course, graph)
    recent = list(
        MasteryEvent.objects.filter(user=user, course=course, source__in=(Source.QUIZ, Source.FLASHCARD))
        .order_by("-occurred_at", "-id")[:DIAGNOSIS_EVENTS]
    )
    evidence = [Evidence(e.concept_id, e.score, e.weight, e.source) for e in recent]
    weighted, counts = _missed(evidence)
    causes = bkt.rank_root_causes(lambda c: probabilities.get(c, 0.0), graph.prerequisites, weighted)
    due = due_cards(user, course)
    evidence_counts = _evidence_counts(user, course)
    observed = {cid for cid, n in evidence_counts.items() if n}
    step = bkt.next_best_step(
        sorted(graph.concepts, key=lambda c: graph.concepts[c].order), lambda c: probabilities.get(c, 0.0),
        graph.prerequisites, root_causes=causes, due=due, observed=observed,
    )
    next_step = None
    if step is not None:
        concept = graph.concepts[step.concept]
        next_step = {
            **_concept_ref(concept, probabilities, _known(user, course)),
            "reason": step.reason,
            "gain": step.gain,
            "due_cards": due.get(step.concept, 0),
            "dependents": len(graph.dependents.get(step.concept, ())),
        }
    return {
        "root_causes": [_cause_payload(c, graph, probabilities, counts, evidence_counts) for c in causes[:limit]],
        "next_step": next_step,
        "observations": len(recent),
    }


# ---------------------------------------------------------------------------
# Replay, backfill and fitting
# ---------------------------------------------------------------------------
def replay(user, course, *, graph: Graph | None = None, params: bkt.Params | None = None) -> int:
    """Recompute ``user``'s mastery in ``course`` from the event log; returns events replayed."""
    graph = graph or course_graph(course)
    params = params or params_for(course)
    with transaction.atomic():
        events = list(MasteryEvent.objects.select_for_update().filter(user=user, course=course).order_by(
            "occurred_at", "id"))
        tracer = bkt.Tracer(params, graph.prerequisites)
        answered: dict = defaultdict(int)
        last_seen: dict = {}
        for batch in batches(events):
            items = [Evidence(e.concept_id, e.score, e.weight, e.source, attempt_id=e.attempt_id) for e in batch]
            for event, item, result in zip(batch, items, tracer.observe_batch([_item(i) for i in items])):
                event.p_before, event.p_after = result.before, result.after
                if item.is_direct:
                    answered[event.concept_id] += 1
                    last_seen[event.concept_id] = event.occurred_at
        MasteryEvent.objects.bulk_update(events, ["p_before", "p_after"], batch_size=500)
        rows = {m.concept_id: m for m in ConceptMastery.objects.select_for_update().filter(user=user, course=course)}
        now = timezone.now()
        ConceptMastery.objects.filter(pk__in=[m.pk for cid, m in rows.items() if cid not in tracer.p]).delete()
        fresh, changed = [], []
        for cid, p in tracer.p.items():
            if cid not in graph.concepts:
                continue
            row = rows.get(cid)
            if row is None:
                row = ConceptMastery(user=user, concept_id=cid, course=course)
                fresh.append(row)
            else:
                changed.append(row)
            row.probability, row.evidence_count = p, answered[cid]
            row.inferred_weight, row.last_observed_at, row.updated_at = tracer.inferred[cid], last_seen.get(cid), now
        ConceptMastery.objects.bulk_create(fresh)
        ConceptMastery.objects.bulk_update(
            changed, ["probability", "evidence_count", "inferred_weight", "last_observed_at", "updated_at"],
            batch_size=500,
        )
    return len(events)


def backfill(course) -> dict:
    """Turn the course's quiz answers and logged flashcard reviews into events, then replay them."""
    from apps.quizzes.models import QuestionResponse, ReviewReceipt
    from apps.quizzes.scheduling import quality_for

    graph = course_graph(course)
    if not graph.concepts:
        return {"events": 0, "users": 0}
    seen_quiz = set(MasteryEvent.objects.filter(course=course, source=Source.QUIZ).values_list(
        "attempt_id", "question_id"))
    seen_cards = set(MasteryEvent.objects.filter(course=course, source=Source.FLASHCARD).values_list(
        "flashcard_id", "occurred_at"))
    responses = [r for r in QuestionResponse.objects.filter(course=course).select_related("question").order_by(
        "created_at", "id") if (r.attempt_id, r.question_id) not in seen_quiz]
    links = question_links(course, {r.question_id: r.question for r in responses}.values())
    events = [
        MasteryEvent(user_id=r.user_id, concept_id=cid, course=course, source=Source.QUIZ, score=r.score,
                     weight=w, question_id=r.question_id, attempt_id=r.attempt_id, occurred_at=r.created_at,
                     replayed=True)
        for r in responses for cid, w in links.get(r.question_id, ())
    ]
    receipts = [r for r in ReviewReceipt.objects.filter(card__deck__course=course, quality__isnull=False)
                .select_related("card").order_by("reviewed_at") if (r.card_id, r.reviewed_at) not in seen_cards]
    card_links = flashcard_links(course, {r.card_id: r.card for r in receipts}.values())
    events += [
        MasteryEvent(user_id=r.user_id, concept_id=cid, course=course, source=Source.FLASHCARD,
                     score=FLASHCARD_SCORE[quality_for(quality=r.quality)], weight=w, flashcard_id=r.card_id,
                     occurred_at=r.reviewed_at, replayed=True)
        for r in receipts for cid, w in card_links.get(r.card_id, ())
    ]
    MasteryEvent.objects.bulk_create(events, batch_size=500)
    users = set(MasteryEvent.objects.filter(course=course).values_list("user_id", flat=True))
    from django.contrib.auth import get_user_model

    for user in get_user_model().objects.filter(pk__in=users):
        replay(user, course, graph=graph)
    return {"events": len(events), "users": len(users)}


def fit_course(course, *, force: bool = False) -> bkt.Params | None:
    """Fit the course's BKT parameters by grid search once it has enough observations, then replay."""
    minimum = int(settings.LEARNER_FIT_MIN_OBSERVATIONS)
    if minimum <= 0 and not force:
        return None
    rows = list(
        MasteryEvent.objects.filter(course=course, source__in=(Source.QUIZ, Source.FLASHCARD))
        .order_by("-occurred_at", "-id").values_list("user_id", "concept_id", "score", "weight")[:FIT_MAX_OBSERVATIONS]
    )
    if not rows or (len(rows) < minimum and not force):
        return None
    sequences: dict = defaultdict(list)
    for user_id, concept_id, score, weight in reversed(rows):
        sequences[(user_id, concept_id)].append((score, weight))
    params, _ = bkt.fit_params(list(sequences.values()))
    state, _ = ConceptMap.objects.get_or_create(course=course)
    ConceptMap.objects.filter(pk=state.pk).update(
        p_init=params.p_init, p_learn=params.p_learn, p_guess=params.p_guess, p_slip=params.p_slip,
        fitted_on=len(rows), fitted_at=timezone.now(),
    )
    from django.contrib.auth import get_user_model

    graph = course_graph(course)
    for user in get_user_model().objects.filter(pk__in={u for u, *_ in rows}):
        replay(user, course, graph=graph, params=params)
    return params


def _maybe_fit(course) -> None:
    """Queue a refit when the course has grown by half since the last fit."""
    minimum = int(settings.LEARNER_FIT_MIN_OBSERVATIONS)
    if minimum <= 0:
        return
    observations = MasteryEvent.objects.filter(course=course, source__in=(Source.QUIZ, Source.FLASHCARD)).count()
    fitted_on = ConceptMap.objects.filter(course=course).values_list("fitted_on", flat=True).first() or 0
    if observations >= minimum and observations >= fitted_on * 1.5 and fitted_on < FIT_MAX_OBSERVATIONS:
        from .tasks import queue_fit

        queue_fit(course.pk)


# ---------------------------------------------------------------------------
# Repair session
# ---------------------------------------------------------------------------
class RepairUnavailable(Exception):
    """Nothing to practise for this concept (no questions, cards or reader page)."""


def _repair_questions(user, concept: Concept, limit: int) -> list:
    from apps.quizzes.models import Question, QuestionResponse
    from apps.quizzes.practice import question_key

    linked = list(
        Question.objects.filter(concept_links__concept=concept, quiz__user=user)
        .order_by("-concept_links__weight", "quiz__created_at", "order")
    )
    latest: dict = {}
    for response in QuestionResponse.objects.filter(user=user, question__in=linked).order_by("created_at"):
        latest[response.question_id] = response
    seen, missed, fresh, known = set(), [], [], []
    for question in linked:
        key = question_key(question)
        if key in seen:
            continue
        seen.add(key)
        response = latest.get(question.pk)
        if response is None:
            fresh.append(question)
        elif response.score < MISSED_BELOW:
            missed.append(question)
        else:
            known.append(question)
    return (missed + fresh + known)[:limit]


def _generate_questions(user, concept: Concept, count: int) -> list[dict]:
    """New questions about ``concept`` from the model (empty when unavailable or over quota)."""
    from apps.ai_engine.exceptions import AIEngineError
    from apps.ai_engine.generation import GenerationService
    from apps.core.models import UsageEvent
    from apps.core.usage import GENERATION, QuotaExceeded, enforce_quota, record_ai_usage, track_ai_usage

    try:
        enforce_quota(user, GENERATION)
    except QuotaExceeded:
        return []
    from apps.quizzes.freshness import quiz_history

    try:
        with track_ai_usage() as collector:
            # Fresh: no repeat of a question the student already had on this course.
            output = GenerationService().generate_weak_topic_quiz(
                user_id=str(user.pk), course_id=str(concept.course_id), weak_topics=[concept.name], count=count,
                history=quiz_history(user, concept.course),
            )
    except AIEngineError as exc:
        logger.info("Repair session for concept %s: no generated questions (%s)", concept.pk, exc)
        return []
    record_ai_usage(user, UsageEvent.EventType.QUIZ_GENERATED, collector=collector, course=concept.course,
                    description=f"Repair session on '{concept.name}'"[:255],
                    metadata={"feature": "repair_session", "concept": concept.pk})
    return [
        {"question_type": q.question_type, "text": q.question, "options": q.options, "correct_index": q.correct_index,
         "answer_text": q.answer_text, "rubric": "\n".join(q.rubric), "explanation": q.explanation,
         "topic": q.topic, "source_document_id": None, "source_page": q.source_page}
        for q in output.questions[:count]
    ]


def _copy(question) -> dict:
    return {"question_type": question.question_type, "text": question.text, "options": question.options,
            "correct_index": question.correct_index, "answer_text": question.answer_text, "rubric": question.rubric,
            "explanation": question.explanation, "topic": question.topic,
            "source_document_id": question.source_document_id, "source_page": question.source_page}


def _create_repair_quiz(Quiz, Question, user, concept: Concept, title: str, items: list[dict]):
    """The repair quiz with its questions linked to ``concept`` (inside the caller's transaction)."""
    quiz = Quiz.objects.create(
        user=user, course=concept.course, title=title,
        description=f"A short repair session on {concept.name}."[:500],
        difficulty=Quiz.Difficulty.MEDIUM, source=Quiz.Source.WEAK_TOPICS, topic_tags=[concept.name[:100]],
    )
    copies = Question.objects.bulk_create([
        Question(quiz=quiz, order=order, points=1.0, **{**item, "topic": item["topic"] or concept.name[:100]})
        for order, item in enumerate(items)
    ])
    QuestionConcept.objects.bulk_create(
        [QuestionConcept(question=q, concept=concept, weight=1.0, method=LinkMethod.TOPIC) for q in copies],
        ignore_conflicts=True,
    )
    documents = {item["source_document_id"] for item in items if item["source_document_id"]}
    if documents:
        quiz.source_documents.set(documents)
    return quiz


def create_repair_session(user, concept: Concept, *, questions: int | None = None) -> dict:
    """A five-minute repair session on ``concept``: a short quiz, its flashcards and the reader page.

    ``questions``: how many quiz questions (default ``LEARNER_REPAIR_QUESTIONS``).
    """
    from django.contrib.auth import get_user_model

    from apps.quizzes.models import Flashcard, Question, Quiz

    course = concept.course
    title = f"{course.code} · Repair: {concept.name}"[:255]

    def recent_untaken():
        # Opening the repair again (another tab, a double click) reuses its quiz until it is taken.
        return (Quiz.objects.filter(user=user, course=course, source=Quiz.Source.WEAK_TOPICS, title=title,
                                    created_at__gte=timezone.now() - REPAIR_REUSE_WINDOW, attempts__isnull=True)
                .order_by("-created_at").first())

    quiz = recent_untaken()
    generated = 0
    items = []
    if quiz is None:
        link_items(course, only_unlinked=True)
        limit = max(1, int(questions or settings.LEARNER_REPAIR_QUESTIONS))
        items = [_copy(q) for q in _repair_questions(user, concept, limit)]
        if len(items) < min(REPAIR_MIN_QUESTIONS, limit):
            extra = _generate_questions(user, concept, limit - len(items))
            generated = len(extra)
            items += extra

    if items:
        with transaction.atomic():
            # One repair quiz at a time per student: two requests at once queue on this row lock, and
            # the second finds the first one's quiz instead of creating an identical one.
            get_user_model().objects.select_for_update().filter(pk=user.pk).exists()
            quiz = recent_untaken()
            if quiz is not None:
                generated = 0
            else:
                quiz = _create_repair_quiz(Quiz, Question, user, concept, title, items)

    now = timezone.now()
    cards = list(
        Flashcard.objects.filter(user=user, concept_links__concept=concept).select_related("deck").distinct()
        .order_by("next_review_at")[:REPAIR_CARDS]
    )
    reader = None
    if concept.source_document_id:
        reader = {"document": str(concept.source_document_id), "page": concept.source_page,
                  "title": concept.source_document.title if concept.source_document else ""}
    if quiz is None and not cards and reader is None:
        raise RepairUnavailable(concept.pk)
    return {
        "concept": concept,
        "quiz": quiz,
        "generated": generated,
        "flashcards": cards,
        "due_cards": sum(1 for card in cards if card.next_review_at <= now),
        "reader": reader,
    }


# ---------------------------------------------------------------------------
# Read models for the API
# ---------------------------------------------------------------------------
def band(probability: float, evidence: int, inferred: float) -> str:
    """mastered | learning | weak | unknown (no evidence at all)."""
    if not evidence and not inferred:
        return "unknown"
    if probability >= bkt.MASTERED:
        return "mastered"
    return "learning" if probability >= 0.4 else "weak"


def levels(graph: Graph) -> dict:
    """Longest chain of prerequisites below each concept (0 for foundations); a layout hint."""
    memo: dict = {}

    def depth(concept, trail=()):
        if concept in memo:
            return memo[concept]
        if concept in trail:  # the map is acyclic; guard anyway
            return 0
        value = max((depth(p, (*trail, concept)) + 1 for p, _ in graph.prerequisites.get(concept, ())), default=0)
        memo[concept] = value
        return value

    return {cid: depth(cid) for cid in graph.concepts}


def course_map(user, course) -> dict:
    graph = course_graph(course)
    if graph.concepts:
        link_items(course, only_unlinked=True)  # items created since the map was built
    state = ConceptMap.objects.filter(course=course).first()
    params = params_for(course)
    rows = {m.concept_id: m for m in ConceptMastery.objects.filter(user=user, course=course)}
    questions = dict(QuestionConcept.objects.filter(concept__course=course, question__quiz__user=user)
                     .values("concept_id").annotate(n=Count("question", distinct=True)).values_list("concept_id", "n"))
    cards = dict(FlashcardConcept.objects.filter(concept__course=course, flashcard__user=user)
                 .values("concept_id").annotate(n=Count("flashcard", distinct=True)).values_list("concept_id", "n"))
    due = due_cards(user, course)
    depth = levels(graph)
    nodes = []
    for cid, concept in sorted(graph.concepts.items(), key=lambda kv: kv[1].order):
        row = rows.get(cid)
        probability = row.probability if row else params.p_init
        evidence = row.evidence_count if row else 0
        inferred = row.inferred_weight if row else 0.0
        nodes.append({
            "id": cid,
            "name": concept.name,
            "description": concept.description,
            "mastery": round(probability, 4),
            "band": band(probability, evidence, inferred),
            "evidence": evidence,
            "inferred": bool(inferred) and not evidence,
            "level": depth[cid],
            "order": concept.order,
            "importance": concept.importance,
            "method": concept.method,
            "source_document": str(concept.source_document_id) if concept.source_document_id else None,
            "source_page": concept.source_page,
            "questions": questions.get(cid, 0),
            "flashcards": cards.get(cid, 0),
            "due_cards": due.get(cid, 0),
        })
    return {
        "course": {"id": str(course.pk), "code": course.code, "title": course.title},
        "status": state.status if state else ConceptMap.Status.EMPTY,
        "method": state.method if state else "",
        "message": state.message if state else "",
        "built_at": state.built_at if state else None,
        "nodes": nodes,
        "edges": [
            {"id": e.pk, "source": e.prerequisite_id, "target": e.dependent_id, "weight": e.weight,
             "method": e.method, "evidence": e.evidence[:300]}
            for e in graph.edges
        ],
        "params": {**params.as_dict(), "fitted_on": state.fitted_on if state else 0},
    }


def concept_detail(user, concept: Concept) -> dict:
    from apps.quizzes.models import QuestionResponse

    link_items(concept.course, only_unlinked=True)
    graph = course_graph(concept.course)
    probabilities = _probabilities(user, concept.course, graph)
    row = ConceptMastery.objects.filter(user=user, concept=concept).first()
    events = list(MasteryEvent.objects.filter(user=user, concept=concept).order_by("-occurred_at", "-id")[:60])
    links = list(QuestionConcept.objects.filter(concept=concept, question__quiz__user=user)
                 .select_related("question__quiz").order_by("-weight", "-question__created_at")[:50])
    latest: dict = {}
    for response in QuestionResponse.objects.filter(user=user, question__in=[link.question for link in links]
                                                    ).order_by("created_at"):
        latest[response.question_id] = response
    cards = list(FlashcardConcept.objects.filter(concept=concept, flashcard__user=user)
                 .select_related("flashcard__deck").order_by("flashcard__next_review_at")[:50])
    now = timezone.now()
    probability = row.probability if row else params_for(concept.course).p_init
    known = _known(user, concept.course)
    sources = []
    if concept.source_document_id:
        sources.append({"document": str(concept.source_document_id),
                        "title": concept.source_document.title if concept.source_document else "",
                        "page": concept.source_page})
    return {
        **_concept_ref(concept, probabilities),
        "mastery": round(probability, 4),
        "band": band(probability, row.evidence_count if row else 0, row.inferred_weight if row else 0.0),
        "description": concept.description,
        "aliases": concept.aliases,
        "method": concept.method,
        "course": {"id": str(concept.course_id), "code": concept.course.code, "title": concept.course.title},
        "evidence": row.evidence_count if row else 0,
        "last_observed_at": row.last_observed_at if row else None,
        "sources": sources,
        "prerequisites": [
            {**_concept_ref(graph.concepts[p], probabilities, known), "weight": w}
            for p, w in sorted(graph.prerequisites.get(concept.pk, ()), key=lambda x: -x[1])
        ],
        "dependents": [
            {**_concept_ref(graph.concepts[d], probabilities, known), "weight": w}
            for d, w in sorted(graph.dependents.get(concept.pk, ()), key=lambda x: -x[1])
        ],
        "questions": [
            {"id": str(link.question_id), "text": link.question.text[:300], "quiz": str(link.question.quiz_id),
             "quiz_title": link.question.quiz.title, "method": link.method,
             "last_score": latest[link.question_id].score if link.question_id in latest else None}
            for link in links
        ],
        "flashcards": [
            {"id": str(link.flashcard_id), "front": link.flashcard.front[:300], "deck": str(link.flashcard.deck_id),
             "deck_title": link.flashcard.deck.title, "due": link.flashcard.next_review_at <= now}
            for link in cards
        ],
        "history": [
            {"at": e.occurred_at, "source": e.source, "score": round(e.score, 3), "before": round(e.p_before, 4),
             "after": round(e.p_after, 4)}
            for e in reversed(events)
        ],
    }


def focus(user, *, limit: int = 3) -> list[dict]:
    """The next best step in each of the user's courses that has a concept map, most urgent first."""
    from apps.courses.models import Course

    items = []
    for course in Course.objects.filter(owner=user, concepts__isnull=False).distinct():
        result = diagnose(user, course, limit=1)
        step = result["next_step"]
        if step is None:
            continue
        cause = result["root_causes"][0] if result["root_causes"] else None
        items.append({
            "course": {"id": str(course.pk), "code": course.code, "title": course.title},
            "next_step": step,
            "root_cause": cause,
        })
    priority = {"root_cause": 0, "unlocks": 1, "practice": 1, "due_cards": 2, "start": 3}
    items.sort(key=lambda i: (priority.get(i["next_step"]["reason"], 4), -i["next_step"]["gain"]))
    return items[:limit]
