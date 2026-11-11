"""Document views: list, detail, upload, status and download."""

from __future__ import annotations

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import FileResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods

from apps.core.navigation import set_breadcrumbs
from apps.courses.models import Course

from .models import Document


def _sanitize_filename(name: str | None) -> str:
    """Strip path separators, quotes and control characters from a filename."""
    if not name:
        return "download"
    # Keep only the basename so a stored path cannot escape.
    name = name.replace("\\", "/").split("/")[-1]
    # Drop control characters and quote characters that could break the header.
    cleaned = "".join(
        ch for ch in name if ch.isprintable() and ch not in "\"'\r\n"
    )
    # Remove any remaining path separators just in case.
    cleaned = cleaned.replace("/", "").replace("\\", "")
    return cleaned or "download"


@login_required
def document_list_view(request):
    """All of the user's documents across every course."""
    set_breadcrumbs(request, ("Sources", reverse("documents:list")))

    documents = (
        Document.objects.filter(owner=request.user)
        .select_related("course")
        .order_by("-created_at")
    )

    course_id = request.GET.get("course")
    selected_course = None
    if course_id:
        selected_course = Course.objects.filter(pk=course_id, owner=request.user).first()
        if selected_course:
            documents = documents.filter(course=selected_course)

    return render(
        request,
        "documents/document_list.html",
        {
            "documents": documents,
            "courses": Course.objects.filter(owner=request.user, is_archived=False),
            "selected_course": selected_course,
        },
    )


@login_required
def document_detail_view(request, pk):
    """A document with its pages and chunks."""
    document = get_object_or_404(Document, pk=pk, owner=request.user)
    pages = document.pages.all()

    set_breadcrumbs(
        request,
        ("Sources", reverse("documents:list")),
        (document.title, reverse("documents:detail", args=[document.id])),
    )

    return render(
        request,
        "documents/document_detail.html",
        {
            "document": document,
            "pages": pages,
            "chunks": document.chunks.all()[:200],
            "chunk_total": document.chunk_count,
            "highlights": document.highlights.all(),
        },
    )


@login_required
@require_http_methods(["GET", "POST"])
def document_upload_view(request):
    """Upload a document to a course."""
    courses = Course.objects.filter(owner=request.user, is_archived=False)

    if not courses.exists():
        messages.warning(request, "Create a course before uploading material.")
        return redirect("courses:create")

    return render(
        request,
        "documents/document_upload.html",
        {"courses": courses},
    )


@login_required
@require_http_methods(["POST"])
def document_delete_view(request, pk):
    """Delete a document and its indexed content."""
    document = get_object_or_404(Document, pk=pk, owner=request.user)
    title = document.title

    from apps.documents.services import DocumentIndexer
    import logging

    try:
        DocumentIndexer().remove_from_index(document)
    except Exception:  # noqa: BLE001
        logging.getLogger("studymate.documents").warning(
            "Could not remove document %s from index", document.id, exc_info=True
        )

    document._vectors_removed = True
    document.delete()

    messages.success(request, f"'{title}' deleted.")
    return redirect("documents:list")


@login_required
@require_http_methods(["POST"])
def highlight_create_view(request, pk):
    """Add a highlight to a document page."""
    document = get_object_or_404(Document, pk=pk, owner=request.user)
    text = (request.POST.get("text") or "").strip()
    if not text:
        messages.error(request, "Highlight text is required.")
        return redirect("documents:detail", pk=document.id)
    try:
        page_number = int(request.POST.get("page_number") or 1)
    except (TypeError, ValueError):
        page_number = 1
    if page_number < 1:
        page_number = 1
    note = (request.POST.get("note") or "").strip()
    color = request.POST.get("color") or "yellow"
    from apps.documents.models import DocumentHighlight

    valid_colors = {choice[0] for choice in DocumentHighlight.COLOR_CHOICES}
    if color not in valid_colors:
        color = "yellow"

    try:
        DocumentHighlight.objects.create(
            document=document,
            user=request.user,
            page_number=page_number,
            text=text,
            note=note,
            color=color,
        )
    except Exception as exc:  # noqa: BLE001
        import logging

        logging.getLogger("studymate.documents").warning(
            "Could not create highlight: %s", exc, exc_info=True
        )
        messages.error(request, "Could not save that highlight. Please try again.")
        return redirect("documents:detail", pk=document.id)
    messages.success(request, "Highlight saved.")
    return redirect("documents:detail", pk=document.id)


@login_required
@require_http_methods(["POST"])
def highlight_delete_view(request, pk, hid):
    from apps.documents.models import DocumentHighlight

    highlight = get_object_or_404(DocumentHighlight, pk=hid, document__owner=request.user)
    highlight.delete()
    messages.success(request, "Highlight removed.")
    return redirect("documents:detail", pk=pk)


@login_required
def document_download_view(request, pk):
    """Download the original uploaded file."""
    document = get_object_or_404(Document, pk=pk, owner=request.user)

    if not document.file:
        messages.error(request, "The file is missing.")
        return redirect("documents:detail", pk=document.id)

    try:
        handle = document.file.open("rb")
    except Exception as exc:  # noqa: BLE001
        import logging

        logging.getLogger("studymate.documents").warning(
            "Could not open document file %s: %s", document.id, exc, exc_info=True
        )
        messages.error(request, "The file is missing from storage.")
        return redirect("documents:detail", pk=document.id)

    safe_name = _sanitize_filename(document.original_filename)
    return FileResponse(
        handle, as_attachment=True, filename=safe_name
    )
