"""Pre- and post-tests: two parallel forms built from the same blueprint.

Every test covers the same concepts of the student's course (the most
important concepts with a definition in the material, fixed when they join).
Per concept the blueprint has ``items_per_concept`` slots:

* slot 1, *meaning* (multiple choice): form A asks which statement describes
  the concept (the options are definitions), form B quotes the definition and
  asks which concept it describes (the options are concept names);
* slot 2, *statement* (true / false): "this statement describes the concept",
  true on one form and false (another concept's definition) on the other.

So the pre- and post-test ask about the same knowledge with different
questions.  Which form is the pre-test is randomised per student
(``Enrollment.form_order``), which balances any difference in difficulty
between the forms across the arms.  A definition never contains its own
concept's name (it is blanked out), so no item gives its answer away.
Answers are graded with the quiz grader (``apps.quizzes.grading``).
"""

from __future__ import annotations

import random
import re

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.learner.models import Concept
from apps.quizzes.grading import grade_choice
from apps.quizzes.models import Question
from apps.quizzes.question_types import TRUE_FALSE_OPTIONS

from .models import Assessment, AssessmentItem, Enrollment

BLANK = "_____"
DISTRACTORS = 3


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip()).lower()


def mask(text: str, name: str) -> str:
    """``text`` with every mention of ``name`` replaced by a blank."""
    text = re.sub(r"\s+", " ", (text or "").strip())
    if not name.strip():
        return text
    pattern = re.compile(r"(?<!\w)" + re.escape(name.strip()) + r"(?!\w)", re.IGNORECASE)
    return pattern.sub(BLANK, text)


def described_concepts(course) -> list[Concept]:
    """Concepts of ``course`` with a usable, distinct definition, most important first."""
    seen: set[str] = set()
    rows = []
    for concept in Concept.objects.filter(course=course).exclude(description="").order_by("-importance", "order", "pk"):
        key = _norm(definition(concept))
        if len(key) < 12 or BLANK.lower() == key or key in seen:
            continue
        seen.add(key)
        rows.append(concept)
    return rows


def eligible(course) -> bool:
    return len(described_concepts(course)) >= int(settings.RESEARCH_MIN_CONCEPTS)


#: "_____ is ..." at the start of a blanked definition: the subject is dropped instead.
_LEADING_SUBJECT = re.compile(rf"^{re.escape(BLANK)}\s+(?:is|are|was|were|means|refers to)\s+", re.IGNORECASE)


def definition(concept: Concept) -> str:
    """The concept's definition without its own name: "ATP is the energy currency" -> "The energy currency"."""
    text = mask(concept.description, concept.name)
    text = _LEADING_SUBJECT.sub("", text)
    return text[:1].upper() + text[1:]


def _mentions(other: Concept, concept: Concept) -> bool:
    """``other``'s definition names ``concept`` (it would show a confusing blank or give the answer away)."""
    return BLANK in mask(definition(other), concept.name)


def _distractors(concept: Concept, pool: list[Concept], count: int, rng: random.Random,
                 avoid: frozenset = frozenset()) -> list[Concept]:
    """``count`` other concepts, preferring ones not in ``avoid`` whose definitions do not name ``concept``."""
    others = [c for c in pool if c.pk != concept.pk]
    tiers = [
        [c for c in others if c.pk not in avoid and not _mentions(c, concept)],
        [c for c in others if not _mentions(c, concept)],
        others,
    ]
    for tier in tiers:
        if len(tier) >= count:
            return rng.sample(tier, count)
    return rng.sample(others, count)


def _meaning_item(concept: Concept, pool: list[Concept], form: str, rng: random.Random) -> dict:
    others = _distractors(concept, pool, DISTRACTORS, rng)
    choices = [concept] + others
    rng.shuffle(choices)
    correct = choices.index(concept)
    if form == "A":
        return {"stem": AssessmentItem.Stem.DESCRIBE, "statement": "", "question_type": AssessmentItem.QuestionType.MCQ,
                "options": [definition(c) for c in choices], "correct_index": correct}
    return {"stem": AssessmentItem.Stem.IDENTIFY, "statement": definition(concept),
            "question_type": AssessmentItem.QuestionType.MCQ, "options": [c.name for c in choices],
            "correct_index": correct}


def _statement_item(concept: Concept, pool: list[Concept], truth: bool, rng: random.Random,
                    avoid: frozenset = frozenset()) -> tuple[dict, int]:
    """A true statement is the concept's definition; a false one is the definition of a concept
    that is not tested and not used yet (so no definition appears twice on a form) and does not
    name this one.  Returns the item and the concept whose definition it quotes."""
    source = concept if truth else _distractors(concept, pool, 1, rng, avoid)[0]
    statement = mask(definition(source), concept.name)
    return {"stem": AssessmentItem.Stem.STATEMENT, "statement": statement,
            "question_type": AssessmentItem.QuestionType.TRUE_FALSE, "options": list(TRUE_FALSE_OPTIONS),
            "correct_index": 0 if truth else 1}, source.pk


def tested_concepts(enrollment: Enrollment) -> list[Concept]:
    """The concepts both tests of ``enrollment`` cover (fixed by the pre-test)."""
    pre = enrollment.assessments.filter(kind=Assessment.Kind.PRE).first()
    if pre is not None:
        ids = list(dict.fromkeys(pre.items.exclude(concept=None).values_list("concept_id", flat=True)))
        by_id = Concept.objects.in_bulk(ids)
        return [by_id[i] for i in ids if i in by_id]
    return described_concepts(enrollment.course)[: enrollment.study.concepts_per_test]


def build(enrollment: Enrollment, kind: str) -> Assessment:
    """Create the ``kind`` (pre / post) test of ``enrollment`` on its form."""
    study = enrollment.study
    form = enrollment.form_order[0 if kind == Assessment.Kind.PRE else 1]
    pool = described_concepts(enrollment.course)
    concepts = tested_concepts(enrollment)
    slots = max(1, min(2, study.items_per_concept))
    used = {c.pk for c in concepts}
    rows = []
    for concept in concepts:
        base = f"{study.seed}:{enrollment.pk}:{concept.pk}"
        truth_on_a = random.Random(f"{base}:truth").random() < 0.5
        rng = random.Random(f"{base}:{form}")
        rows.append((concept, 1, _meaning_item(concept, pool, form, rng)))
        if slots == 2:
            truth = truth_on_a if form == "A" else not truth_on_a
            item, source = _statement_item(concept, pool, truth, rng, frozenset(used))
            used.add(source)
            rows.append((concept, 2, item))
    random.Random(f"{study.seed}:{enrollment.pk}:{kind}:order").shuffle(rows)
    with transaction.atomic():
        assessment = Assessment.objects.create(enrollment=enrollment, kind=kind, form=form)
        AssessmentItem.objects.bulk_create([
            AssessmentItem(assessment=assessment, order=order, concept=concept, concept_name=concept.name[:150],
                           slot=slot, **item)
            for order, (concept, slot, item) in enumerate(rows)
        ])
    return assessment


def _grade(item: AssessmentItem, raw) -> tuple[int | None, bool]:
    proxy = Question(question_type=item.question_type, options=item.options, correct_index=item.correct_index)
    grade = grade_choice(proxy, raw)
    return grade.answer, grade.is_correct


def grade(assessment: Assessment, answers: dict) -> Assessment:
    """Grade ``answers`` (item id -> option index) and store the score and per-concept correctness."""
    items = list(assessment.items.all())
    totals: dict[str, list[int]] = {}
    for item in items:
        item.answer, item.is_correct = _grade(item, answers.get(str(item.pk), answers.get(item.pk)))
        key = str(item.concept_id or item.concept_name)
        totals.setdefault(key, []).append(1 if item.is_correct else 0)
    AssessmentItem.objects.bulk_update(items, ["answer", "is_correct"])
    correct = sum(1 for item in items if item.is_correct)
    assessment.score = round(100.0 * correct / len(items), 2) if items else 0.0
    assessment.per_concept = {key: round(sum(v) / len(v), 4) for key, v in totals.items()}
    assessment.submitted_at = timezone.now()
    assessment.save(update_fields=["score", "per_concept", "submitted_at"])
    return assessment
