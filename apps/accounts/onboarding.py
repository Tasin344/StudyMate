"""First-run onboarding: the getting-started checklist and the sample course."""

from __future__ import annotations

import hashlib
import logging
from pathlib import Path

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import IntegrityError, transaction

logger = logging.getLogger("studymate.accounts")

SAMPLE_CODE = "SAMPLE 101"
SAMPLE_TITLE = "How to study with StudyMate"
SAMPLE_DESCRIPTION = (
    "A sample course with one short document about study techniques and how "
    "StudyMate works. Ask the tutor about it or make a quiz from it, then "
    "delete it whenever you like."
)
SAMPLE_FILE = Path(__file__).resolve().parent / "sample" / "how-to-study-with-studymate.txt"

#: The checklist, in the order it is shown.
STEPS = (
    {
        "key": "course",
        "label": "Create a course",
        "description": "One per subject keeps material and quizzes apart.",
        "href": "#/courses",
    },
    {
        "key": "upload",
        "label": "Upload material",
        "description": "Slides, notes or a PDF - the tutor learns from them.",
        "href": "#/documents/upload",
    },
    {
        "key": "tutor",
        "label": "Ask the tutor",
        "description": "Get answers with sources from your own material.",
        "href": "#/chat",
    },
    {
        "key": "quiz",
        "label": "Take the starting check",
        "description": "A question on each main topic - your concept map starts from the answers.",
        "href": "#/quizzes",
    },
)


def sample_course_for(user):
    from apps.courses.models import Course

    return Course.objects.filter(owner=user, code__iexact=SAMPLE_CODE).first()


def onboarding_status(user) -> dict:
    """The checklist of ``user`` with every tick worked out from real data.

    The sample course does not tick "Create a course" or "Upload material":
    those steps are about the student's own subjects.
    """
    from apps.chat.models import Message
    from apps.courses.models import Course
    from apps.documents.models import Document
    from apps.quizzes.models import QuizAttempt

    done = {
        "course": Course.objects.filter(owner=user).exclude(code__iexact=SAMPLE_CODE).exists(),
        "upload": Document.objects.filter(owner=user)
        .exclude(course__code__iexact=SAMPLE_CODE)
        .exists(),
        "tutor": Message.objects.filter(session__user=user, role=Message.Role.USER).exists(),
        "quiz": QuizAttempt.objects.filter(user=user).exists(),
    }
    steps = [{**step, "done": done[step["key"]]} for step in STEPS]
    # The check is taken on a course: the newest own course that has topics.
    from apps.learner.models import Concept

    checked = (Concept.objects.filter(course__owner=user).exclude(course__code__iexact=SAMPLE_CODE)
               .order_by("-course__created_at").values_list("course_id", flat=True).first())
    if checked:
        steps = [{**step, "href": f"#/courses/{checked}"} if step["key"] == "quiz" else step for step in steps]
    completed = sum(1 for step in steps if step["done"])
    sample = sample_course_for(user)
    complete = completed == len(steps)
    dismissed = user.onboarding_dismissed_at is not None
    return {
        "steps": steps,
        "completed": completed,
        "total": len(steps),
        "complete": complete,
        "dismissed": dismissed,
        "dismissed_at": user.onboarding_dismissed_at,
        "show": not (complete or dismissed),
        "sample_course": (
            {"id": str(sample.pk), "code": sample.code, "title": sample.title} if sample else None
        ),
    }


def create_sample_course(user):
    """Create the sample course of ``user``, or return the one they have.

    The bundled document goes through the normal processing pipeline, so it
    is chunked and indexed like an upload and the tutor can answer from it.

    Returns:
        ``(course, created)``.
    """
    from apps.courses.models import Course
    from apps.documents.models import Document
    from apps.documents.queue import enqueue_processing

    existing = sample_course_for(user)
    if existing is not None:
        return existing, False

    content = SAMPLE_FILE.read_bytes()
    stored_name = default_storage.save(
        f"documents/{user.pk}/{SAMPLE_FILE.name}", ContentFile(content)
    )
    try:
        with transaction.atomic():
            course = Course.objects.create(
                owner=user,
                code=SAMPLE_CODE,
                title=SAMPLE_TITLE,
                description=SAMPLE_DESCRIPTION,
                color=Course.Color.AMBER,
            )
            document = Document.objects.create(
                owner=user,
                course=course,
                title=SAMPLE_TITLE,
                original_filename=SAMPLE_FILE.name,
                file=stored_name,
                file_type=Document.FileType.TXT,
                file_size=len(content),
                checksum=hashlib.sha256(content).hexdigest(),
                status=Document.Status.PENDING,
            )
    except IntegrityError:
        # A second request won the race; theirs is the sample course.
        default_storage.delete(stored_name)
        existing = sample_course_for(user)
        if existing is None:
            raise
        return existing, False
    except Exception:
        default_storage.delete(stored_name)
        raise

    try:
        enqueue_processing(document)
    except Exception:  # noqa: BLE001 - the course exists; processing can be retried
        logger.exception("Could not queue the sample document %s", document.pk)
    return course, True
