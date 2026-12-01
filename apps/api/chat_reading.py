"""Read with the tutor at the API: the reader's tutor panel.

* :func:`context_for` checks the ``document`` + ``page`` a question comes with (ask and
  ask_stream) and builds the :class:`~apps.ai_engine.reading.ReadingContext` retrieval
  and the prompt use (apps/ai_engine/rag.py ``_search_reading``, prompts.reading_instruction);
* :func:`document_chat` is POST /api/chats/reading/: the student's chat for one document,
  found or made - a normal chat of the course, titled "Reading: <title>".

Access is the documents API's own reading rule (apps.courses.access.readable): the owner,
or a member of the course while it is shared. Anything else is "not found" - a missing
and a forbidden document look the same.
"""

from __future__ import annotations

from django.core.exceptions import ValidationError
from rest_framework import status
from rest_framework.response import Response

from apps.ai_engine.reading import PAGE_TEXT_LIMIT, ReadingContext, looks_like_question_paper, refers_to_this_page
from apps.courses.access import readable


def _error(code: str, message: str, http_status: int) -> Response:
    return Response({"error": {"code": code, "message": message}}, status=http_status)


def _readable_document(user, raw):
    from apps.documents.models import Document

    try:
        return Document.objects.filter(pk=str(raw), course__in=readable(user)).select_related("course").first()
    except (ValueError, ValidationError):
        return None


def _page_count(document) -> int:
    from django.db.models import Max

    from apps.documents.models import DocumentPage

    stored = DocumentPage.objects.filter(document=document).aggregate(n=Max("page_number"))["n"] or 0
    return max(int(document.page_count or 0), int(stored), 1)


def context_for(user, session, data) -> tuple[ReadingContext | None, Response | None]:
    """``(reading, None)`` for a valid document + page, ``(None, None)`` without them, else ``(None, error)``."""
    document_id = data.get("document")
    page = data.get("page")
    if document_id is None:
        if page is not None:
            return None, _error("invalid_page", "A page needs the document it belongs to.", status.HTTP_400_BAD_REQUEST)
        return None, None
    document = _readable_document(user, document_id)
    if document is None:
        return None, _error("document_not_found", "That document does not exist.", status.HTTP_404_NOT_FOUND)
    if document.course_id != session.course_id:
        return None, _error("document_mismatch", "That document is not in this chat's course.",
                            status.HTTP_400_BAD_REQUEST)
    count = _page_count(document)
    page = int(page or 1)
    if page > count:
        return None, _error("invalid_page", f"This document has {count} pages.", status.HTTP_400_BAD_REQUEST)

    from apps.documents.models import Document, DocumentPage

    text = DocumentPage.objects.filter(document=document, page_number=page).values_list("text", flat=True).first() or ""
    return ReadingContext(
        document_id=str(document.id),
        title=document.title or "",
        page=page,
        page_text=text[: PAGE_TEXT_LIMIT * 2],  # the prompt builder caps it again after sanitising
        page_label="Slide" if document.file_type == Document.FileType.PPTX else "Page",
        page_count=count,
        paper=looks_like_question_paper(f"{document.title or ''} {document.original_filename or ''}", text),
    ), None


def metadata(reading: ReadingContext | None) -> dict:
    """``{"reading": {document, page}}`` for the answer's metadata (nothing without the reader)."""
    return {"reading": reading.metadata()} if reading is not None else {}


def about_open_page(reading: ReadingContext | None, question: str) -> bool:
    """"Explain this page." from the reader is about the open page, never a follow-up of the last answer."""
    return reading is not None and refers_to_this_page(question)


def document_chat(request) -> Response:
    """The student's chat for one document: 200 with the one they have, 201 with a new one."""
    from apps.chat.models import ChatSession

    from .serializers import ChatSessionSerializer

    raw = request.data.get("document") if hasattr(request.data, "get") else None
    if not raw:
        return _error("document_required", "Say which document the chat is for.", status.HTTP_400_BAD_REQUEST)
    document = _readable_document(request.user, raw)
    if document is None:
        return _error("document_not_found", "That document does not exist.", status.HTTP_404_NOT_FOUND)
    session = (ChatSession.objects.filter(user=request.user, document=document, course_id=document.course_id)
               .select_related("course", "document").order_by("-updated_at").first())
    created = session is None
    if created:
        session = ChatSession.objects.create(
            user=request.user, course=document.course, document=document,
            title=f"Reading: {document.title}"[:200],
        )
    elif session.is_archived:
        # Opening the document again brings its chat back.
        session.is_archived = False
        session.save(update_fields=["is_archived", "updated_at"])
    return Response(ChatSessionSerializer(session).data,
                    status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)
