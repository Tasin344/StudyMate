"""AI limits endpoints: today's quota, upload caps, and the quota guard for AI views."""

from __future__ import annotations

from django.conf import settings
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.core.usage import QuotaExceeded, get_quota_status
from apps.courses.models import Course
from apps.documents.models import Document
from apps.documents.validators import UploadValidationError, check_document_caps, storage_used_bytes


def quota_exceeded_response(exc: QuotaExceeded) -> Response:
    """The 429 envelope for a request the daily quota does not allow."""
    return Response(
        exc.as_dict(),
        status=status.HTTP_429_TOO_MANY_REQUESTS,
        headers={"Retry-After": str(exc.retry_after)},
    )


class QuotaGuardMixin:
    """Turn :class:`QuotaExceeded` raised by a view into the 429 envelope.

    The project's exception handler labels every 429 ``rate_limited``; a
    quota is not a rate limit (waiting a minute does not help), so it gets
    its own code and the reset time.
    """

    def handle_exception(self, exc):
        if isinstance(exc, QuotaExceeded):
            return quota_exceeded_response(exc)
        return super().handle_exception(exc)


def document_cap_response(user, course, incoming_bytes: int) -> Response | None:
    """A 400 response when a new document would break an upload cap, else None."""
    try:
        check_document_caps(user, course, incoming_bytes)
    except UploadValidationError as exc:
        return Response(
            {"error": {"code": exc.code, "message": str(exc)}},
            status=status.HTTP_400_BAD_REQUEST,
        )
    return None


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def quota_view(request):
    """Today's AI usage and limits for the signed-in user."""
    return Response(get_quota_status(request.user).as_dict())


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def limits_view(request):
    """Upload caps and storage used; ``?course=<id>`` adds that course's document count."""
    course_info = None
    course_id = request.query_params.get("course")
    if course_id:
        from apps.courses.access import course_for

        course = course_for(request.user, course_id)  # own or joined (a member sees the caps, cannot upload)
        if course is None:
            return Response(
                {"error": {"code": "not_found", "message": "That course does not exist."}},
                status=status.HTTP_404_NOT_FOUND,
            )
        count = Document.objects.filter(course=course).count()
        course_info = {
            "id": str(course.id),
            "documents": count,
            "remaining": max(0, settings.MAX_DOCUMENTS_PER_COURSE - count),
        }

    used = storage_used_bytes(request.user)
    cap_bytes = settings.MAX_STORAGE_MB_PER_USER * 1024 * 1024
    return Response(
        {
            "max_upload_mb": settings.MAX_UPLOAD_MB,
            "max_document_pages": settings.MAX_DOCUMENT_PAGES,
            "max_documents_per_course": settings.MAX_DOCUMENTS_PER_COURSE,
            "max_storage_mb_per_user": settings.MAX_STORAGE_MB_PER_USER,
            "storage_used_bytes": used,
            "storage_remaining_bytes": max(0, cap_bytes - used),
            "course": course_info,
        }
    )
