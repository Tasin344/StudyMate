"""Fixtures shared by the research tests."""

from __future__ import annotations

from django.contrib.auth import get_user_model

from apps.courses.models import Course
from apps.learner.models import Concept, ConceptMap
from apps.research import services
from apps.research.models import Study

CONCEPTS = [
    ("Chlorophyll", "Chlorophyll is a green pigment that absorbs light energy in the chloroplast."),
    ("Chloroplast", "The organelle where photosynthesis happens inside a plant cell."),
    ("Light reactions", "The first stage of photosynthesis, which splits water and makes ATP and NADPH."),
    ("Calvin cycle", "The second stage, which uses ATP and NADPH to fix carbon dioxide into sugar."),
    ("ATP", "ATP is the energy currency of the cell."),
    ("Carbon fixation", "The step where carbon dioxide is attached to RuBP."),
    ("Glucose", "A sugar made by the Calvin cycle and used for energy."),
]


def make_user(username: str = "student", **extra):
    return get_user_model().objects.create_user(username, f"{username}@example.com", "x-Strong-pass-123", **extra)


def make_staff(username: str = "staffer"):
    return make_user(username, is_staff=True)


def make_course(user, code: str = "BIO 101", concepts=CONCEPTS) -> Course:
    course = Course.objects.create(owner=user, code=code, title="Biology")
    for order, (name, description) in enumerate(concepts):
        Concept.objects.create(course=course, name=name, key=name.lower(), description=description,
                               importance=1.0 - order / 100, order=order)
    ConceptMap.objects.create(course=course, status=ConceptMap.Status.READY, concept_count=len(concepts))
    return course


def make_study(created_by=None, **fields) -> Study:
    values = {"title": "Repair pilot", "scope": Study.Scope.CODES, "course_codes": ["BIO 101"],
              "status": Study.Status.RECRUITING, "concepts_per_test": 5, "items_per_concept": 2, "seed": 1234}
    values.update(fields)
    study = Study.objects.create(created_by=created_by, **values)
    services.create_arms(study)
    return study


def answer_all(assessment, correct: bool = True) -> dict:
    """Answers for every item of ``assessment``: all right, or all wrong."""
    answers = {}
    for item in assessment.items.all():
        if correct:
            answers[str(item.pk)] = item.correct_index
        else:
            answers[str(item.pk)] = (item.correct_index + 1) % len(item.options)
    return answers


def enrolled(study, username: str = "student", *, pre_correct: bool = True):
    """A student who joined ``study`` and submitted the pre-test."""
    user = make_user(username)
    make_course(user)
    enrollment = services.enroll(study, user, consent=True)
    pre = enrollment.assessments.get(kind="pre")
    services.submit(pre, answer_all(pre, pre_correct))
    enrollment.refresh_from_db()
    return enrollment
