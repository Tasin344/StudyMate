"""Export views: the material workspace and the PDF/DOCX downloads.

Generated material belongs to a course: a summary of CSE401 is not a
summary of CSE402, and a student who is working on one course should not
have their summary list interrupted by another one.  The material page is
therefore built around a course - the one the student is working in, or
any other they pick - and everything on it is relative to that course.
"""

from __future__ import annotations

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from apps.ai_engine.models import GeneratedArtifact, Note
from apps.courses.models import Course
from apps.quizzes.models import Quiz

from .builders import render_docx, render_pdf
from .services import artifact_to_document, notes_to_document, quiz_to_document

#: Supported export formats and their content types / extensions.
FORMATS = {
    "pdf": ("application/pdf", "pdf"),
    "docx": (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "docx",
    ),
}

#: The kinds of material the page can be filtered by, in the order they
#: are shown.  ``notes`` is not an artefact kind - the notes are a model
#: of their own - so it is handled separately.
MATERIAL_KINDS = (
    ("summary", "Summaries"),
    ("glossary", "Glossaries"),
    ("viva", "Viva sets"),
    ("answer_feedback", "Answer feedback"),
    ("quiz", "Quiz records"),
    ("notes", "Saved notes"),
)


def _respond(document, fmt: str, filename_stem: str):
    """Render and return the export as a file download."""
    if fmt not in FORMATS:
        return HttpResponse(
            "Unsupported format. Use 'pdf' or 'docx'.", status=400, content_type="text/plain"
        )

    content_type, extension = FORMATS[fmt]

    if fmt == "pdf":
        payload = render_pdf(document)
    else:
        payload = render_docx(document)

    safe_stem = "".join(
        ch if ch.isalnum() or ch in "-_ " else "" for ch in filename_stem
    ).strip() or "studymate-export"

    response = HttpResponse(payload, content_type=content_type)
    response["Content-Disposition"] = f'attachment; filename="{safe_stem}.{extension}"'
    response["Content-Length"] = len(payload)
    return response


@login_required
def export_artifact(request, pk, fmt):
    """Export a generated artefact (summary, glossary, viva set, feedback)."""
    artifact = get_object_or_404(GeneratedArtifact, pk=pk, user=request.user)
    document = artifact_to_document(artifact)
    return _respond(document, fmt, artifact.title)


@login_required
def export_quiz(request, pk, fmt):
    """Export a quiz, with or without the answers."""
    quiz = get_object_or_404(Quiz, pk=pk, user=request.user)
    include_answers = request.GET.get("answers", "1") != "0"
    document = quiz_to_document(quiz, include_answers=include_answers)
    return _respond(document, fmt, quiz.title)


@login_required
def material_view(request):
    """Everything the AI has generated, in the context of one course.

    The page opens on the course the student is working in - the one they
    last opened, or the one they pick here.  Generated artefacts and saved
    notes are both listed, because both are material the student made
    from the course and both belong to it.
    """
    from apps.core.navigation import (
        get_active_course,
        navigation_courses,
        set_active_course,
        set_breadcrumbs,
    )

    user = request.user
    courses = navigation_courses(user)

    # Which course this page is about.  An explicit ``course`` in the
    # query string wins; otherwise the course the student is working in.
    # No course at all means every course.
    selected = None
    course_id = (request.GET.get("course") or "").strip()
    if course_id.lower() == "all":
        selected = None
    elif course_id:
        selected = Course.objects.filter(pk=course_id, owner=user).first()
        if selected is None:
            messages.warning(
                request,
                "That course does not exist, so the material of all your courses is shown.",
            )
    else:
        selected = get_active_course(request)

    if selected is not None:
        set_active_course(request, selected)
        set_breadcrumbs(
            request,
            ("Material", reverse("exports:material")),
            (
                selected.code,
                "{}?course={}".format(reverse("exports:material"), selected.id),
            ),
        )
    else:
        set_breadcrumbs(request, ("Material", reverse("exports:material")))

    kind = (request.GET.get("kind") or "").strip()
    valid_kinds = {key for key, _label in MATERIAL_KINDS}
    if kind and kind not in valid_kinds:
        kind = ""

    artifacts = GeneratedArtifact.objects.filter(user=user)
    notes = Note.objects.filter(user=user)
    if selected is not None:
        artifacts = artifacts.filter(course=selected)
        notes = notes.filter(course=selected)

    # The counts behind the filter chips, for the selected course.
    counts = {
        row["kind"]: row["n"]
        for row in artifacts.values("kind").annotate(n=Count("id"))
    }
    counts["notes"] = notes.count()

    if kind == "notes":
        artifacts = artifacts.none()
    elif kind:
        artifacts = artifacts.filter(kind=kind)

    artifacts = artifacts.select_related("course").prefetch_related("source_documents")
    notes = notes.select_related("course")

    # The study tools that belong to the same course.  They live in their
    # own section of the application, but they are material too, and a
    # student looking at the course wants to see them together.
    #
    # The annotation is named ``question_total`` rather than
    # ``question_count`` because the model already has a read-only
    # ``question_count`` property, and Django cannot set an attribute on
    # an instance that has one.
    quizzes = (
        Quiz.objects.filter(course=selected, user=user).annotate(
            question_total=Count("questions")
        )
        if selected is not None
        else Quiz.objects.none()
    )

    return render(
        request,
        "exports/material.html",
        {
            "courses": courses,
            "selected_course": selected,
            "artifacts": artifacts,
            "notes": notes,
            "quizzes": quizzes,
            "kind": kind,
            "counts": counts,
            "kinds": MATERIAL_KINDS,
            "total_artifacts": sum(
                value for key, value in counts.items() if key != "notes"
            ),
            "total_notes": counts.get("notes", 0),
        },
    )


@login_required
def artifact_list_view(request):
    """The material page.  Kept as the old name of ``material_view``."""
    return material_view(request)


@login_required
def note_list_view(request):
    """The material page, filtered to the saved notes."""
    if "kind" not in request.GET:
        query = request.GET.copy()
        query["kind"] = "notes"
        return redirect("{}?{}".format(reverse("exports:material"), query.urlencode()))
    return material_view(request)


@login_required
def export_notes(request, fmt):
    """Export the user's saved notes."""
    notes = Note.objects.filter(user=request.user).select_related("course")

    course = None
    course_id = request.GET.get("course")
    if course_id:
        course = Course.objects.filter(pk=course_id, owner=request.user).first()
        if course:
            notes = notes.filter(course=course)

    document = notes_to_document(notes, course)
    return _respond(document, fmt, "my-notes")
