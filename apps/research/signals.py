"""Exposure log: what enrolled students do while their study runs.

Receivers on the models the learning features already write, so no feature
module has to know about the study.  Every receiver is a no-op unless the
user has a running enrolment whose course is the event's course (see
``services.record_event``) and never raises into the feature that fired it.
"""

from __future__ import annotations

import logging

from django.db.models.signals import post_save
from django.dispatch import receiver

from apps.core.models import UsageEvent
from apps.learner.models import TeachBackAttempt
from apps.quizzes.models import Quiz, QuizAttempt

from . import services
from .models import StudyEvent

logger = logging.getLogger(__name__)


def _record(user_id, kind: str, course_id, when=None) -> None:
    try:
        services.record_event(user_id, kind, course_id=course_id, at=when)
    except Exception:  # noqa: BLE001 - the study must never break a feature
        logger.exception("research: could not log %s for user %s", kind, user_id)


@receiver(post_save, sender=Quiz, dispatch_uid="research_repair_started")
def repair_started(sender, instance: Quiz, created: bool, raw: bool = False, **kwargs):
    if created and not raw and services.is_repair_quiz(instance):
        _record(instance.user_id, StudyEvent.Kind.REPAIR_STARTED, instance.course_id, instance.created_at)


@receiver(post_save, sender=QuizAttempt, dispatch_uid="research_quiz_attempt")
def quiz_attempted(sender, instance: QuizAttempt, created: bool, raw: bool = False, **kwargs):
    if not created or raw:
        return
    repair = services.is_repair_quiz(instance.quiz)
    kind = StudyEvent.Kind.REPAIR_FINISHED if repair else StudyEvent.Kind.QUIZ
    _record(instance.user_id, kind, instance.course_id, instance.completed_at)


@receiver(post_save, sender=UsageEvent, dispatch_uid="research_flashcard_review")
def flashcard_reviewed(sender, instance: UsageEvent, created: bool, raw: bool = False, **kwargs):
    if created and not raw and instance.event_type == UsageEvent.EventType.FLASHCARD_REVIEWED and instance.user_id:
        _record(instance.user_id, StudyEvent.Kind.REVIEW, instance.course_id, instance.created_at)


@receiver(post_save, sender=TeachBackAttempt, dispatch_uid="research_teachback")
def teachback(sender, instance: TeachBackAttempt, created: bool, raw: bool = False, **kwargs):
    if created and not raw:
        _record(instance.user_id, StudyEvent.Kind.TEACHBACK, instance.course_id, instance.created_at)
