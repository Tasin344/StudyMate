"""Document upload, listing, status and deletion endpoints."""

from __future__ import annotations

import logging

import requests

from django.conf import settings
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.files.storage import default_storage
from django.db.models import Q
from django.http import FileResponse
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response

from apps.core.models import UsageEvent
from apps.courses.access import can_read, readable
from apps.courses.models import Course
from apps.documents.models import Chunk, Document, DocumentPage
from apps.documents.validators import (
    UploadValidationError,
    validate_upload,
)

from apps.documents.views import _sanitize_filename
from .serializers import (
    ChunkSerializer,
    DocumentPageSerializer,
    DocumentSerializer,
    DocumentUploadSerializer,
)
from .throttling import AIRateLimitThrottle, UploadRateThrottle
from .views_ai import document_cap_response

from apps.documents.youtube import TranscriptUnavailable, extract_video_id, fetch_youtube_transcript

logger = logging.getLogger("studymate.api")


#: Read actions a class member may use on a shared course's documents; deleting stays the owner's.
MEMBER_ACTIONS = {"list", "retrieve", "status", "pages", "chunks", "download"}


class DocumentAccess(BasePermission):
    """Members read (MEMBER_ACTIONS); only the owner changes. Second layer behind get_queryset."""

    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request, view, obj):
        if getattr(view, "action", None) in MEMBER_ACTIONS:
            return can_read(request.user, obj.course)
        return obj.owner_id == request.user.pk


class DocumentViewSet(viewsets.ReadOnlyModelViewSet):
    """List, inspect and delete the signed-in user's documents."""

    serializer_class = DocumentSerializer
    permission_classes = [IsAuthenticated, DocumentAccess]
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def get_queryset(self):
        user = self.request.user
        if self.action in MEMBER_ACTIONS:
            # Reading: own documents and the material of joined courses (class mode).
            queryset = Document.objects.filter(course__in=readable(user))
        else:
            queryset = Document.objects.filter(owner=user)
        queryset = queryset.select_related("course")

        course_id = self.request.query_params.get("course")
        if course_id:
            queryset = queryset.filter(course_id=course_id)

        status_param = self.request.query_params.get("status")
        if status_param:
            queryset = queryset.filter(status=status_param)

        search = self.request.query_params.get("search")
        if search:
            queryset = queryset.filter(
                Q(title__icontains=search) | Q(original_filename__icontains=search)
            )

        return queryset

    @action(detail=False, methods=["post"], throttle_classes=[UploadRateThrottle])
    def upload(self, request):
        """Upload a study material and queue it for processing."""
        serializer = DocumentUploadSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)

        uploaded = serializer.validated_data["file"]
        course = serializer.validated_data["course"]
        title = (serializer.validated_data.get("title") or "").strip()

        # Validate the upload from the uploaded file object itself, using
        # only the storage API (no local filesystem path), so the same code
        # works with remote storage backends such as S3.
        try:
            validated = validate_upload(uploaded, uploaded.name, uploaded.size)
        except UploadValidationError as exc:
            return Response(
                {"error": {"code": "invalid_upload", "message": str(exc)}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except Exception:
            raise

        cap_error = document_cap_response(request.user, course, uploaded.size)
        if cap_error is not None:
            return cap_error

        uploaded.seek(0)

        # Move the validated file into its permanent place.
        final_name = default_storage.save(
            f"documents/{course.owner_id}/{validated.safe_name}", uploaded
        )

        size = uploaded.size

        from django.db import transaction

        try:
            with transaction.atomic():
                document = Document.objects.create(
                    owner=request.user,
                    course=course,
                    title=title or validated.safe_name,
                    original_filename=validated.safe_name,
                    file=final_name,
                    file_type=validated.file_type,
                    file_size=size,
                    status=Document.Status.PENDING,
                )

                UsageEvent.objects.create(
                    user=request.user,
                    course=course,
                    event_type=UsageEvent.EventType.DOCUMENT_UPLOAD,
                    description=f"Uploaded '{document.title}'",
                )
        except Exception:
            default_storage.delete(final_name)
            raise

        # Queue the background processing job.
        _enqueue_processing(document)

        return Response(
            DocumentSerializer(document).data,
            status=status.HTTP_201_CREATED,
        )

    @action(detail=False, methods=["post"], url_path="youtube", throttle_classes=[AIRateLimitThrottle])
    def youtube(self, request):
        """Fetch a YouTube transcript and turn it into a document."""
        url = (
            request.data.get("url")
            or request.data.get("youtube_url")
            or request.data.get("video_url")
            or request.data.get("link")
            or ""
        )
        url = str(url).strip()
        course_id = (
            request.data.get("course")
            or request.data.get("course_id")
            or request.data.get("courseId")
        )
        title = (request.data.get("title") or "").strip()

        try:
            course = Course.objects.get(pk=course_id, owner=request.user)
        except (Course.DoesNotExist, ValueError, TypeError, DjangoValidationError):
            return Response(
                {"error": {"code": "invalid_course", "message": "Choose a valid course."}},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if not url:
            return Response(
                {"error": {"code": "invalid_url", "message": "A YouTube URL is required."}},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            video_id = extract_video_id(url)
            transcript = fetch_youtube_transcript(url)
        except TranscriptUnavailable as exc:
            # "couldn't reach YouTube - try again" / "this video has no captions".
            logger.warning("YouTube import of %s failed: %s", url[:120], exc.code)
            return Response(
                {"error": {"code": exc.code, "message": str(exc)}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except ValueError as exc:  # "Invalid YouTube URL."
            return Response(
                {"error": {"code": "invalid_url", "message": str(exc)}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except Exception:  # noqa: BLE001 - never the exception text (proxy errors, HTML pages)
            logger.exception("YouTube import of %s failed", url[:120])
            return Response(
                {"error": {"code": "transcript_failed",
                           "message": "The transcript couldn't be imported just now. Please try again in a moment."}},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if not (transcript or "").strip():
            return Response(
                {"error": {"code": "empty_transcript", "message": "No transcript found."}},
                status=status.HTTP_400_BAD_REQUEST,
            )

        from django.core.files.base import ContentFile

        safe_name = f"youtube-{video_id}.txt"
        content = f"Source: {url}\nTitle: {title or video_id}\n\n{transcript}"
        cap_error = document_cap_response(request.user, course, len(content.encode("utf-8")))
        if cap_error is not None:
            return cap_error
        rel_path = default_storage.save(
            f"documents/{request.user.id}/{safe_name}",
            ContentFile(content.encode("utf-8")),
        )

        size = len(content.encode("utf-8"))
        document = Document.objects.create(
            owner=request.user,
            course=course,
            title=(title or f"YouTube transcript ({video_id})")[:255],
            original_filename=safe_name,
            file=rel_path,
            file_type=Document.FileType.TXT,
            file_size=size,
            status=Document.Status.PENDING,
        )

        try:
            _enqueue_processing(document)
        except Exception as exc:  # noqa: BLE001
            logger.exception("Enqueue failed for YouTube document %s", document.id)
            try:
                from apps.documents.tasks import process_document_task

                process_document_task(str(document.id))
            except Exception as exc2:  # noqa: BLE001
                logger.exception("Inline processing failed for YouTube document %s", document.id)
                try:
                    document.mark_failed(f"Processing failed: {exc2}")
                except Exception:  # noqa: BLE001
                    pass

        return Response(
            DocumentSerializer(document).data,
            status=status.HTTP_201_CREATED,
        )

    @action(detail=False, methods=["post"], url_path="clip", throttle_classes=[UploadRateThrottle])
    def clip(self, request):
        """Fetch a web page and turn its readable text into a document.

        Uses the web clipper's fetcher, which refuses private, loopback and
        link-local hosts (including after redirects) and caps the size.
        """
        from django.core.files.base import ContentFile

        from apps.documents import clip_views

        url = str(request.data.get("url") or "").strip()
        try:
            course = Course.objects.get(pk=request.data.get("course"), owner=request.user)
        except (Course.DoesNotExist, ValueError, TypeError, DjangoValidationError):
            return Response(
                {"error": {"code": "invalid_course", "message": "Choose a valid course."}},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if not url.startswith(("http://", "https://")):
            return Response(
                {"error": {"code": "invalid_url", "message": "Enter a valid http(s) URL."}},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            title, body = clip_views._fetch_text(url)
        except Exception as exc:  # noqa: BLE001 - every fetch failure is a user-facing 400
            return Response(
                {"error": {"code": "fetch_failed", "message": f"Could not fetch that page: {exc}"}},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if len(body) < 100:
            return Response(
                {"error": {"code": "too_little_text", "message": "The page didn't contain enough readable text."}},
                status=status.HTTP_400_BAD_REQUEST,
            )

        import uuid

        safe_name = f"clip-{uuid.uuid4().hex[:8]}.txt"
        content = f"Source: {url}\nTitle: {title}\n\n{body}"
        cap_error = document_cap_response(request.user, course, len(content.encode("utf-8")))
        if cap_error is not None:
            return cap_error
        rel_path = default_storage.save(
            f"documents/{request.user.id}/{safe_name}",
            ContentFile(content.encode("utf-8")),
        )
        document = Document.objects.create(
            owner=request.user,
            course=course,
            title=(title or "Clipped page")[:255],
            original_filename=safe_name,
            file=rel_path,
            file_type=Document.FileType.TXT,
            file_size=len(content.encode("utf-8")),
            status=Document.Status.PENDING,
        )

        try:
            _enqueue_processing(document)
        except Exception:  # noqa: BLE001
            logger.exception("Enqueue failed for clipped document %s", document.id)
            try:
                from apps.documents.tasks import process_document_task

                process_document_task(str(document.id))
            except Exception as exc2:  # noqa: BLE001
                logger.exception("Inline processing failed for clipped document %s", document.id)
                try:
                    document.mark_failed(f"Processing failed: {exc2}")
                except Exception:  # noqa: BLE001
                    pass

        return Response(DocumentSerializer(document).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["get"])
    def status(self, request, pk=None):
        """Poll the processing status of a document."""
        document = self.get_object()
        return Response(
            {
                "id": str(document.id),
                "status": document.status,
                "status_display": document.get_status_display(),
                "status_message": document.status_message,
                "progress": document.progress,
                "page_count": document.page_count,
                "chunk_count": document.chunk_count,
                "embedded": document.embedded,
                "summary": document.summary,
                "key_terms": document.key_terms,
                }
        )

    @action(detail=True, methods=["get"])
    def pages(self, request, pk=None):
        """The extracted text of every page, for citation preview.

        ``?page=N`` returns that one page (used by the in-app reader for
        documents that are not PDFs), 404 when the document has no page N.
        """
        document = self.get_object()
        if "page" in request.query_params:
            return _single_page_response(document, request.query_params.get("page"))
        queryset = DocumentPage.objects.filter(document=document)
        page = self.paginate_queryset(queryset)
        if page is not None:
            return self.get_paginated_response(DocumentPageSerializer(page, many=True).data)
        return Response(DocumentPageSerializer(queryset, many=True).data)

    @action(detail=True, methods=["get"], url_path="chunks")
    def chunks(self, request, pk=None):
        """The stored chunks of a document."""
        document = self.get_object()
        queryset = Chunk.objects.filter(document=document)
        page = request.query_params.get("page")
        if page:
            queryset = queryset.filter(page_number=page)
        chunk_page = self.paginate_queryset(queryset)
        if chunk_page is not None:
            return self.get_paginated_response(ChunkSerializer(chunk_page, many=True).data)
        return Response(ChunkSerializer(queryset, many=True).data)

    @action(detail=True, methods=["delete"])
    def remove(self, request, pk=None):
        """Delete a document, its chunks and its vectors."""
        document = self.get_object()

        course = document.course
        title = document.title

        # Remove the vectors before the row, so a failure leaves the record
        # in place and the cleanup job can retry it.
        from apps.documents.services import DocumentIndexer
        import logging

        vectors_removed = False
        try:
            DocumentIndexer().remove_from_index(document)
            vectors_removed = True
        except Exception:  # noqa: BLE001
            logging.getLogger("studymate.api").warning(
                "Could not remove document %s from index", document.id, exc_info=True
            )

        # The post_delete signal also removes vectors; mark them as already
        # removed so cleanup is not performed twice - but only when the
        # explicit removal above actually succeeded, so a failure leaves the
        # signal free to retry.
        if vectors_removed:
            document._vectors_removed = True
        document.delete()

        try:
            UsageEvent.objects.create(
                user=request.user,
                course=course,
                event_type=UsageEvent.EventType.DOCUMENT_DELETED,
                description=f"Deleted '{title}'",
            )
        except Exception:  # noqa: BLE001
            logger.warning("Could not record document-deleted usage event", exc_info=True)

        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=["get"], url_path="download")
    def download(self, request, pk=None):
        """Download the original file; ``?inline=1`` shows it in the browser (the reader)."""
        document = self.get_object()
        if not document.file:
            return Response(
                {"error": {"code": "not_found", "message": "The file is missing."}},
                status=status.HTTP_404_NOT_FOUND,
            )
        try:
            handle = document.file.open("rb")
        except Exception as exc:  # noqa: BLE001
            logger.warning("Could not open document %s for download: %s", document.id, exc)
            return Response(
                {"error": {"code": "not_found", "message": "The file is missing."}},
                status=status.HTTP_404_NOT_FOUND,
            )

        inline = request.query_params.get("inline") in {"1", "true", "yes"}
        response = FileResponse(
            handle,
            as_attachment=not inline,
            filename=_sanitize_filename(document.original_filename),
            content_type=_DOWNLOAD_CONTENT_TYPES.get(document.file_type),
        )
        if inline:
            # Private to the owner: never stored by a shared cache.
            response["Cache-Control"] = "private, max-age=300"
        response["X-Content-Type-Options"] = "nosniff"
        return response


#: Content type of each stored file type (the guess from the file name is not trusted).
_DOWNLOAD_CONTENT_TYPES = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "txt": "text/plain; charset=utf-8",
    "md": "text/markdown; charset=utf-8",
}


def _single_page_response(document, raw_number) -> Response:
    """One page of extracted text, with the document's page count."""
    try:
        number = int(raw_number)
    except (TypeError, ValueError):
        number = 0
    if number < 1:
        return Response(
            {"error": {"code": "invalid_page", "message": "The page must be a positive number."}},
            status=status.HTTP_400_BAD_REQUEST,
        )
    page = DocumentPage.objects.filter(document=document, page_number=number).first()
    if page is None:
        return Response(
            {"error": {"code": "not_found", "message": f"This document has no page {number}."}},
            status=status.HTTP_404_NOT_FOUND,
        )
    page_count = document.page_count or DocumentPage.objects.filter(document=document).count()
    return Response(
        {
            "document": str(document.id),
            "page_number": page.page_number,
            "page_count": page_count,
            "label": "Slide" if document.file_type == Document.FileType.PPTX else "Page",
            "text": page.text,
            "char_count": page.char_count,
        }
    )


def _enqueue_processing(document) -> None:
    """Queue the document processing task.

    Falls back to running inline when Celery is eager, when the broker is
    disabled, or when no broker is reachable, so an upload always makes
    progress.
    """
    from apps.documents.tasks import process_document_task

    if not settings.CELERY_USE_BROKER or settings.CELERY_TASK_ALWAYS_EAGER:
        _process_inline(document, process_document_task)
        return

    try:
        process_document_task.delay(str(document.id))
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "Could not queue processing for document %s (%s); running inline.",
            document.id, exc,
        )
        _process_inline(document, process_document_task)


def _process_inline(document, task) -> None:
    """Run the processing task in the current process."""
    try:
        task(str(document.id))
    except Exception:  # noqa: BLE001
        logger.exception("Inline processing failed for %s", document.id)
        refreshed = False
        try:
            document.refresh_from_db()
            refreshed = True
        except Exception:  # noqa: BLE001
            pass
        from apps.documents.models import Document as DocumentModel

        if refreshed and document.status != DocumentModel.Status.FAILED:
            document.mark_failed("The document could not be processed.")
