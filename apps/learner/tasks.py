"""Background work of the learner app: building concept maps and fitting tracing parameters.

``queue_concept_map`` and ``queue_fit`` are the entry points.  They queue a
Celery task when a broker is in use; otherwise the work runs in a background
thread (or inline, when ``LEARNER_BUILD_IN_THREAD`` is off, as in the tests),
so an upload that is processed inline, or a quiz submission, is not slowed
down by it.

Requests for a course that is already waiting are coalesced: the "queued"
flag is cleared when the job *starts*, so a document that becomes ready while
a build is waiting is picked up by that build, and one that becomes ready
after it started queues another.
"""

from __future__ import annotations

import logging
import threading

from celery import shared_task
from django.conf import settings
from django.core.cache import cache
from django.db import connections

logger = logging.getLogger("studymate.learner")

MAP_QUEUED_KEY = "learner:map-queued:{}"
FIT_QUEUED_KEY = "learner:fit-queued:{}"
GLOSSARY_QUEUED_KEY = "learner:glossary-queued:{}"
QUEUED_TTL_SECONDS = 120


@shared_task(name="learner.build_concept_map", ignore_result=True)
def build_concept_map_task(course_id: str, refresh: bool = False) -> dict:
    """Build the concept map of one course (missing courses are skipped)."""
    from apps.courses.models import Course

    from .extraction import build_concept_map
    from .models import ConceptMap

    cache.delete(MAP_QUEUED_KEY.format(course_id))
    course = Course.objects.filter(pk=course_id).first()
    if course is None:
        return {"status": "missing", "course": str(course_id)}
    try:
        result = build_concept_map(course, refresh=refresh)
    except Exception:  # noqa: BLE001 - recorded on the map; the next upload retries
        logger.exception("Building the concept map of course %s failed", course_id)
        ConceptMap.objects.filter(course=course).update(
            status=ConceptMap.Status.FAILED, message="The concept map could not be built.",
        )
        return {"status": "failed", "course": str(course_id)}
    # New or changed concepts get their bilingual glossary cards.
    queue_glossary(course_id)
    return {"status": "ready", "course": str(course_id), "concepts": result.concepts, "edges": result.edges,
            "method": result.method}


@shared_task(name="learner.build_glossary", ignore_result=True)
def build_glossary_task(course_id: str, force: bool = False) -> dict:
    """Write the missing bilingual glossary cards of one course."""
    from apps.courses.models import Course

    from .glossary import build_glossary

    cache.delete(GLOSSARY_QUEUED_KEY.format(course_id))
    course = Course.objects.filter(pk=course_id).first()
    if course is None:
        return {"status": "missing", "course": str(course_id)}
    try:
        return {"status": "ready", "course": str(course_id), **build_glossary(course, force=force)}
    except Exception:  # noqa: BLE001 - the glossary is optional; the next build retries
        logger.exception("Building the glossary of course %s failed", course_id)
        return {"status": "failed", "course": str(course_id)}


@shared_task(name="learner.fit_course", ignore_result=True)
def fit_course_task(course_id: str) -> dict:
    """Fit the tracing parameters of one course and replay its history."""
    from apps.courses.models import Course

    from .services import fit_course

    cache.delete(FIT_QUEUED_KEY.format(course_id))
    course = Course.objects.filter(pk=course_id).first()
    if course is None:
        return {"status": "missing", "course": str(course_id)}
    try:
        params = fit_course(course)
    except Exception:  # noqa: BLE001 - the defaults stay in use
        logger.exception("Fitting the tracing parameters of course %s failed", course_id)
        return {"status": "failed", "course": str(course_id)}
    return {"status": "fitted" if params else "skipped", "course": str(course_id)}


def _run_in_thread(task, args) -> None:
    try:
        task(*args)
    finally:
        connections.close_all()


def _dispatch(task, key: str, *args) -> bool:
    if not cache.add(key, 1, QUEUED_TTL_SECONDS):
        return False
    if settings.CELERY_USE_BROKER and not settings.CELERY_TASK_ALWAYS_EAGER:
        try:
            task.delay(*args)
            return True
        except Exception as exc:  # noqa: BLE001 - no broker: run here instead
            logger.warning("Could not queue %s (%s); running locally.", task.name, exc)
    if getattr(settings, "LEARNER_BUILD_IN_THREAD", True):
        threading.Thread(target=_run_in_thread, args=(task, args), name=f"learner-{args[0][:8]}", daemon=True).start()
    else:
        task(*args)
    return True


def queue_concept_map(course_id, *, refresh: bool = False) -> bool:
    """Queue a rebuild of the course's concept map; ``False`` when one is already waiting."""
    from apps.courses.models import Course

    from .models import ConceptMap

    course_id = str(course_id)
    if not Course.objects.filter(pk=course_id).exists():
        return False
    if cache.get(MAP_QUEUED_KEY.format(course_id)):
        return False
    state, _ = ConceptMap.objects.get_or_create(course_id=course_id)
    if state.status != ConceptMap.Status.BUILDING:
        ConceptMap.objects.filter(pk=state.pk).update(status=ConceptMap.Status.BUILDING, message="")
    return _dispatch(build_concept_map_task, MAP_QUEUED_KEY.format(course_id), course_id, refresh)


def queue_fit(course_id) -> bool:
    """Queue a refit of the course's tracing parameters; ``False`` when one is already waiting."""
    course_id = str(course_id)
    return _dispatch(fit_course_task, FIT_QUEUED_KEY.format(course_id), course_id)


def queue_glossary(course_id, *, force: bool = False) -> bool:
    """Queue the glossary cards of a course; ``False`` when already waiting (never raises)."""
    course_id = str(course_id)
    try:
        return _dispatch(build_glossary_task, GLOSSARY_QUEUED_KEY.format(course_id), course_id, force)
    except Exception:  # noqa: BLE001 - the glossary is a bonus
        logger.exception("Could not queue the glossary of course %s", course_id)
        return False


def on_document_processed(document) -> None:
    """Called once a document is processed: rebuild its course's map (never raises)."""
    if not document.course_id:
        return
    try:
        queue_concept_map(document.course_id)
    except Exception:  # noqa: BLE001 - the map is a bonus; processing already succeeded
        logger.exception("Could not queue the concept map after processing %s", document.pk)


# Registers the past-paper processing task with Celery (defined with its pipeline).
from .papers import process_past_paper_task  # noqa: E402,F401
