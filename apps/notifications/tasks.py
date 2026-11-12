"""Celery tasks; scheduled by ``CELERY_BEAT_SCHEDULE`` (settings_parts/notifications.py).

Every task is idempotent (``dedupe_key``), so a missed or doubled beat is
harmless.  ``manage.py send_due_notifications`` runs the same code inline.
"""

import logging

from celery import shared_task

from . import delivery, jobs

logger = logging.getLogger("studymate.notifications")


def _run(job: str) -> int:
    result = jobs.run(jobs=[job])
    if result.created:
        logger.info("Notifications job %s created %s notification(s).", job, result.created)
    return result.created


@shared_task(name="notifications.send_deadline_reminders", ignore_result=True)
def send_deadline_reminders() -> int:
    return _run("deadlines")


@shared_task(name="notifications.send_review_nudges", ignore_result=True)
def send_review_nudges() -> int:
    return _run("review")


@shared_task(name="notifications.send_weekly_digests", ignore_result=True)
def send_weekly_digests() -> int:
    return _run("weekly")


@shared_task(name="notifications.deliver_deferred", ignore_result=True)
def deliver_deferred() -> int:
    return delivery.deliver_deferred()


@shared_task(name="notifications.prune", ignore_result=True)
def prune() -> int:
    deleted = delivery.prune()
    if deleted:
        logger.info("Pruned %s old notification(s).", deleted)
    return deleted
