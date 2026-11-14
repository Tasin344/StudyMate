"""Simulated participants: run the whole study pipeline before real students join.

Every simulated student gets a course with a concept map, joins through
``services.enroll``, answers the real pre-test items, is randomised by
``assignment.assign``, generates exposure events through
``services.record_event``, may withdraw or skip the post-test, and answers
the real post-test.  Answers follow a simple item-response model with a
*known* true effect:

    P(correct) = guess + (1 - guess) * logistic(ability - difficulty)

with ability ~ N(0, 1) per student, difficulty ~ N(1, 0.6) per concept (new material is hard before studying),
guess = 1/4 for multiple choice and 1/2 for true/false.  Between the tests
every student's ability grows by ``base_gain`` logits plus ``effect`` logits
in the repair arm (plus N(0, 0.3) noise), so the analysis should recover a
positive difference when ``effect`` > 0 and none when it is 0.

The caller runs ``simulate`` inside a transaction it rolls back (see the
``analyse_study`` command), so nothing simulated stays in the database.
"""

from __future__ import annotations

import math
import random
from dataclasses import asdict, dataclass

from django.contrib.auth import get_user_model

from apps.courses.models import Course
from apps.learner.models import Concept, ConceptMap

from . import consent, services
from .models import Assessment, AssessmentItem, Enrollment, Study, StudyEvent

SIM_CODE = "SIM 101"
SIM_CONCEPTS = [
    ("Light energy", "Light energy is the energy carried by sunlight."),
    ("Chlorophyll", "A green pigment that absorbs light energy in the chloroplast."),
    ("Chloroplast", "The organelle where photosynthesis happens."),
    ("Light reactions", "The first stage of photosynthesis: it splits water and makes ATP and NADPH."),
    ("ATP", "The energy currency of the cell."),
    ("Calvin cycle", "The second stage of photosynthesis: it fixes carbon dioxide into sugar."),
    ("Carbon fixation", "The step where carbon dioxide is attached to RuBP."),
    ("Glucose", "A sugar made by the Calvin cycle and used for energy."),
]


@dataclass(frozen=True)
class Settings:
    participants: int
    seed: int
    effect: float = 1.2
    base_gain: float = 0.4
    withdraw_rate: float = 0.08
    dropout_rate: float = 0.08


def _logistic(x: float) -> float:
    return 1.0 / (1.0 + math.exp(-x))


def _poisson(rng: random.Random, mean: float) -> int:
    limit, k, p = math.exp(-mean), 0, 1.0
    while True:
        p *= rng.random()
        if p <= limit:
            return k
        k += 1


def _answers(assessment: Assessment, ability: float, difficulty: dict, rng: random.Random) -> dict:
    answers = {}
    # A fixed order (not the shuffled test order, which depends on database ids) keeps runs reproducible.
    for item in assessment.items.order_by("concept_name", "slot"):
        guess = 0.5 if item.question_type == AssessmentItem.QuestionType.TRUE_FALSE else 0.25
        p = guess + (1 - guess) * _logistic(ability - difficulty.get(item.concept_name, 0.0))
        if rng.random() < p:
            answers[str(item.pk)] = item.correct_index
        else:
            wrong = [i for i in range(len(item.options)) if i != item.correct_index]
            answers[str(item.pk)] = rng.choice(wrong)
    return answers


def _student(index: int, seed: int):
    username = f"sim-{seed}-{index:03d}"
    user = get_user_model().objects.create(username=username, email=f"{username}@simulated.invalid", is_active=False)
    user.set_unusable_password()
    user.save(update_fields=["password"])
    course = Course.objects.create(owner=user, code=SIM_CODE, title="Simulated photosynthesis course")
    Concept.objects.bulk_create([
        Concept(course=course, name=name, key=name.lower(), description=description,
                importance=1.0 - order / 100, order=order)
        for order, (name, description) in enumerate(SIM_CONCEPTS)
    ])
    ConceptMap.objects.create(course=course, status=ConceptMap.Status.READY, concept_count=len(SIM_CONCEPTS))
    return user, course


def _exposure(enrollment: Enrollment, rng: random.Random) -> None:
    repair = enrollment.arm.key == "repair"
    counts = {
        StudyEvent.Kind.QUIZ: _poisson(rng, 3.0),
        StudyEvent.Kind.REVIEW: _poisson(rng, 12.0),
        StudyEvent.Kind.TEACHBACK: _poisson(rng, 1.0),
    }
    if repair:
        started = _poisson(rng, 3.0)
        counts[StudyEvent.Kind.REPAIR_STARTED] = started
        counts[StudyEvent.Kind.REPAIR_FINISHED] = sum(1 for _ in range(started) if rng.random() < 0.7)
    for kind, count in counts.items():
        for _ in range(count):
            services.record_event(enrollment.user_id, kind, course_id=enrollment.course_id)


def simulate(config: Settings) -> Study:
    """Create a simulated study and run ``config.participants`` students through it."""
    rng = random.Random(config.seed)
    staff = get_user_model().objects.create(username=f"sim-staff-{config.seed}", is_staff=True, is_active=False,
                                            email=f"sim-staff-{config.seed}@simulated.invalid")
    defaults = consent.default_consent()
    study = Study.objects.create(
        title=f"SIMULATED pilot ({config.participants} participants, seed {config.seed})",
        description="Simulated participants with a known true effect.",
        scope=Study.Scope.CODES, course_codes=[SIM_CODE], status=Study.Status.RECRUITING,
        duration_days=7, seed=config.seed, consent_version=defaults["version"],
        consent_text_en=defaults["en"], consent_text_bn=defaults["bn"], created_by=staff,
    )
    services.create_arms(study)
    difficulty = {name: rng.gauss(1.0, 0.6) for name, _ in SIM_CONCEPTS}
    abilities = {}
    for index in range(config.participants):
        user, _course = _student(index, config.seed)
        enrollment = services.enroll(study, user, consent=True)
        ability = rng.gauss(0.0, 1.0)
        abilities[enrollment.pk] = ability
        pre = enrollment.assessments.get(kind=Assessment.Kind.PRE)
        services.submit(pre, _answers(pre, ability, difficulty, rng))
    study.post_test_open = True
    study.save(update_fields=["post_test_open"])
    for enrollment in Enrollment.objects.filter(study=study).select_related("arm", "study").order_by("pk"):
        _exposure(enrollment, rng)
        if rng.random() < config.withdraw_rate:
            services.withdraw(enrollment)
            continue
        if rng.random() < config.dropout_rate:
            continue
        growth = config.base_gain + (config.effect if enrollment.arm.key == "repair" else 0.0)
        ability = abilities[enrollment.pk] + growth + rng.gauss(0.0, 0.3)
        post = services.post_test(enrollment)
        services.submit(post, _answers(post, ability, difficulty, rng))
    study.status = Study.Status.CLOSED  # the study ends: students without a post-test are lost
    study.save(update_fields=["status"])
    return study


def describe(config: Settings) -> dict:
    return asdict(config)
