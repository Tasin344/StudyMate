"""The student side of a study: eligibility, consent, tests, exposure, withdrawal.

Every function takes model instances and raises ``StudyError`` (a stable
``code`` plus a plain message) for anything the student cannot do; the API
turns those into 4xx answers.
"""

from __future__ import annotations

import logging
import hashlib
import hmac
import random
import re

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.courses.models import Course

from . import assessments, assignment
from .models import Arm, Assessment, Enrollment, Study, StudyEvent

logger = logging.getLogger("studymate.research")

#: Studies in which enrolled students keep studying and taking their tests.
LIVE = (Study.Status.RECRUITING, Study.Status.RUNNING)

#: The title ``apps.learner.services.create_repair_session`` gives its quiz.
REPAIR_TITLE = re.compile(r" · Repair: ")


class StudyError(Exception):
    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


# ---------------------------------------------------------------------------
# Studies and eligibility
# ---------------------------------------------------------------------------
def normalise_code(code: str) -> str:
    return re.sub(r"\s+", " ", (code or "").strip()).upper()


def create_arms(study: Study) -> None:
    for key, label in Arm.Key.choices:
        Arm.objects.get_or_create(study=study, key=key, defaults={"label": label})


def accepting(study: Study, today=None) -> bool:
    """True while students may join ``study``."""
    today = today or timezone.localdate()
    return (
        study.status == Study.Status.RECRUITING
        and (study.starts_on is None or study.starts_on <= today)
        and (study.ends_on is None or today <= study.ends_on)
    )


def course_in_scope(study: Study, course: Course) -> bool:
    if study.scope == Study.Scope.ANY:
        return True
    return normalise_code(course.code) in {normalise_code(c) for c in study.course_codes or []}


def eligible_course(study: Study, user) -> Course | None:
    """The student's course in scope with the most concepts to test, or None."""
    best, best_count = None, 0
    for course in Course.objects.filter(owner=user).order_by("created_at"):
        if not course_in_scope(study, course):
            continue
        count = len(assessments.described_concepts(course))
        if count >= int(settings.RESEARCH_MIN_CONCEPTS) and count > best_count:
            best, best_count = course, count
    return best


def busy_elsewhere(study: Study, user) -> bool:
    """The student already takes part in another live study (one at a time)."""
    return Enrollment.objects.filter(
        user=user, withdrawn_at__isnull=True, completed_at__isnull=True, study__status__in=LIVE
    ).exclude(study=study).exists()


# ---------------------------------------------------------------------------
# Enrolment and tests
# ---------------------------------------------------------------------------
def enroll(study: Study, user, *, consent: bool) -> Enrollment:
    """Record consent and create the pre-test."""
    if not consent:
        raise StudyError("consent_required", "Tick the consent box to join the study.")
    if Enrollment.objects.filter(study=study, user=user).exists():
        raise StudyError("already_enrolled", "You have already joined this study.", 409)
    if not accepting(study):
        raise StudyError("not_recruiting", "This study is not taking new students.", 409)
    if busy_elsewhere(study, user):
        raise StudyError("other_study", "You are already taking part in another study.", 409)
    course = eligible_course(study, user)
    if course is None:
        raise StudyError("not_eligible", "You need a course in this study with a concept map first.", 409)
    try:
        with transaction.atomic():
            enrollment = Enrollment.objects.create(
                study=study, user=user, course=course, consent_version=study.consent_version,
                consented_at=timezone.now(),
            )
            enrollment.form_order = "AB" if random.Random(f"{study.seed}:form:{enrollment.pk}").random() < 0.5 else "BA"
            enrollment.save(update_fields=["form_order"])
            assessments.build(enrollment, Assessment.Kind.PRE)
    except IntegrityError as exc:  # a double click raced the first request
        raise StudyError("already_enrolled", "You have already joined this study.", 409) from exc
    return enrollment


def post_due(enrollment: Enrollment, now=None) -> bool:
    now = now or timezone.now()
    return (
        enrollment.arm_id is not None
        and enrollment.withdrawn_at is None
        and enrollment.completed_at is None
        and enrollment.study.status in LIVE
        and (enrollment.study.post_test_open or (enrollment.post_due_at is not None and enrollment.post_due_at <= now))
    )


def state(enrollment: Enrollment, now=None) -> str:
    """pretest | active | posttest | completed | withdrawn | closed."""
    if enrollment.withdrawn_at:
        return "withdrawn"
    if enrollment.completed_at:
        return "completed"
    if enrollment.study.status not in LIVE:
        return "closed"
    if enrollment.arm_id is None:
        return "pretest"
    return "posttest" if post_due(enrollment, now) else "active"


def post_test(enrollment: Enrollment) -> Assessment:
    """The post-test of ``enrollment`` (created the first time it is due)."""
    existing = enrollment.assessments.filter(kind=Assessment.Kind.POST).first()
    if existing is not None and existing.submitted_at is None and state(enrollment) == "posttest":
        return existing
    if not post_due(enrollment):
        raise StudyError("not_due", "The post-test is not open yet.", 409)
    try:
        with transaction.atomic():
            return assessments.build(enrollment, Assessment.Kind.POST)
    except IntegrityError:
        return enrollment.assessments.get(kind=Assessment.Kind.POST)


def submit(assessment: Assessment, answers: dict) -> Assessment:
    """Grade a test; the pre-test also stratifies and randomises the student."""
    enrollment = assessment.enrollment
    if assessment.submitted_at is not None:
        raise StudyError("already_submitted", "This test was already submitted.", 409)
    current = state(enrollment)
    expected = "pretest" if assessment.kind == Assessment.Kind.PRE else "posttest"
    if current != expected:
        raise StudyError("not_open", "This test is not open.", 409)
    with transaction.atomic():
        locked = Assessment.objects.select_for_update().get(pk=assessment.pk)
        if locked.submitted_at is not None:
            raise StudyError("already_submitted", "This test was already submitted.", 409)
        assessments.grade(locked, answers)
        if locked.kind == Assessment.Kind.PRE:
            enrollment.pre_score = locked.score
            enrollment.save(update_fields=["pre_score"])
            assignment.assign(enrollment, locked.score)
        else:
            enrollment.post_score = locked.score
            enrollment.completed_at = timezone.now()
            enrollment.save(update_fields=["post_score", "completed_at"])
    return locked


def withdraw(enrollment: Enrollment) -> Enrollment:
    """Delete the student's research data; only the withdrawal record stays.

    The record keeps the arm and stratum (the randomisation sequence and the
    attrition count need them), the consent version and the two dates.
    """
    if enrollment.withdrawn_at:
        raise StudyError("already_withdrawn", "You have already left this study.", 409)
    with transaction.atomic():
        enrollment.events.all().delete()
        enrollment.assessments.all().delete()
        enrollment.pre_score = None
        enrollment.post_score = None
        enrollment.course = None
        enrollment.withdrawn_at = timezone.now()
        enrollment.save(update_fields=["pre_score", "post_score", "course", "withdrawn_at"])
    return enrollment


# ---------------------------------------------------------------------------
# The arm switch and the exposure log
# ---------------------------------------------------------------------------
def running_enrollment(user_id) -> Enrollment | None:
    """The randomised, unfinished enrolment of a live study, if any."""
    if not user_id:
        return None
    return (
        Enrollment.objects.filter(
            user_id=user_id, arm__isnull=False, withdrawn_at__isnull=True, completed_at__isnull=True,
            study__status__in=LIVE,
        )
        .select_related("arm", "study")
        .order_by("-assigned_at")
        .first()
    )


def arm_for(user) -> str | None:
    """'repair' | 'control' while the student studies in an arm, else None (the normal app)."""
    enrollment = running_enrollment(getattr(user, "pk", None))
    return enrollment.arm.key if enrollment else None


def is_repair_quiz(quiz) -> bool:
    from apps.quizzes.models import Quiz

    return quiz.source == Quiz.Source.WEAK_TOPICS and bool(REPAIR_TITLE.search(quiz.title or ""))


def record_event(user_id, kind: str, *, course_id=None, at=None) -> StudyEvent | None:
    """Log one exposure event; a no-op unless it happened in a running enrolment's course."""
    if kind not in StudyEvent.Kind.values:
        logger.warning("Ignoring a study event of unknown kind %r", kind)
        return None
    enrollment = running_enrollment(user_id)
    if enrollment is None or course_id is None or str(course_id) != str(enrollment.course_id):
        return None
    return StudyEvent.objects.create(enrollment=enrollment, kind=kind, at=at or timezone.now())


# ---------------------------------------------------------------------------
# Pseudonyms
# ---------------------------------------------------------------------------
def participant_code(enrollment: Enrollment) -> str:
    """A stable pseudonym: a keyed hash of the enrolment id (no name, email or username)."""
    digest = hmac.new(settings.SECRET_KEY.encode(), f"research:{enrollment.study_id}:{enrollment.pk}".encode(),
                      hashlib.sha256).hexdigest()
    return f"P-{digest[:10]}"

