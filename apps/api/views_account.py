"""Account endpoints: sign out everywhere, data export, deletion, onboarding."""

from __future__ import annotations

import logging

from django.contrib.auth import get_user_model
from django.contrib.auth import logout as django_logout
from django.http import StreamingHttpResponse
from django.utils import timezone
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes, throttle_classes
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response

from apps.accounts.export import iter_export
from apps.accounts.lifecycle import delete_account, sign_out_everywhere
from apps.accounts.onboarding import create_sample_course, onboarding_status
from apps.accounts.serializers import DeleteAccountSerializer, OnboardingUpdateSerializer
from apps.accounts.throttling import (
    AccountDeleteThrottle,
    AccountExportThrottle,
    SampleCourseThrottle,
)
from apps.core.models import UsageEvent

logger = logging.getLogger("studymate.accounts")


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def sign_out_all_view(request):
    """Sign out of every device.

    Every API token is revoked and every browser session ends; the session
    that made the call is rotated onto a fresh key and stays signed in.
    """
    revoked = sign_out_everywhere(request.user, request)
    return Response({"revoked": revoked, "message": "You have been signed out everywhere else."})


@api_view(["GET"])
@permission_classes([IsAuthenticated])
@throttle_classes([AccountExportThrottle])
def export_view(request):
    """Download a ZIP of everything stored about the signed-in account."""
    # A plain model instance: the archive is written after the view returns,
    # and ``request.user`` may be a lazy wrapper.
    user = get_user_model()._default_manager.get(pk=request.user.pk)
    UsageEvent.objects.create(
        user=user,
        event_type=UsageEvent.EventType.EXPORT,
        description="Downloaded a copy of the account data",
        metadata={"kind": "account_export"},
    )
    stamp = timezone.localtime().strftime("%Y%m%d-%H%M")
    response = StreamingHttpResponse(iter_export(user), content_type="application/zip")
    response["Content-Disposition"] = f'attachment; filename="studymate-export-{stamp}.zip"'
    response["Cache-Control"] = "no-store"
    response["X-Content-Type-Options"] = "nosniff"
    logger.info("Account export started for user %s", user.pk)
    return response


@api_view(["POST"])
@permission_classes([IsAuthenticated])
@throttle_classes([AccountDeleteThrottle])
def delete_account_view(request):
    """Delete the signed-in account and everything it owns.

    Needs the current password and the word ``DELETE``.  Staff accounts are
    managed by an administrator instead.
    """
    user = request.user
    if user.is_staff or user.is_superuser:
        return Response(
            {
                "error": {
                    "code": "staff_account",
                    "message": "Staff accounts are deleted by an administrator.",
                }
            },
            status=status.HTTP_403_FORBIDDEN,
        )
    serializer = DeleteAccountSerializer(data=request.data, context={"request": request})
    serializer.is_valid(raise_exception=True)

    django_logout(request._request)
    delete_account(user)
    return Response({"deleted": True, "message": "Your account and all of its data were deleted."})


@api_view(["GET", "PATCH"])
@permission_classes([IsAuthenticated])
def onboarding_view(request):
    """The getting-started checklist; ``PATCH {"dismissed": bool}`` hides or restores it."""
    user = request.user
    if request.method == "PATCH":
        serializer = OnboardingUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user.onboarding_dismissed_at = (
            timezone.now() if serializer.validated_data["dismissed"] else None
        )
        user.save(update_fields=["onboarding_dismissed_at"])
    return Response(onboarding_status(user))


@api_view(["POST"])
@permission_classes([IsAuthenticated])
@throttle_classes([SampleCourseThrottle])
def sample_course_view(request):
    """Create the sample course (idempotent: a second call returns the first)."""
    course, created = create_sample_course(request.user)
    return Response(
        {
            "created": created,
            "course": {"id": str(course.pk), "code": course.code, "title": course.title},
        },
        status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
    )


@api_view(["GET"])
@permission_classes([AllowAny])
def policy_view(request):
    """The retention periods and AI set-up the privacy policy describes.

    Public, so the policy page shows the numbers this deployment actually
    uses.  Nothing secret is returned - only whether an AI provider is set.
    """
    from django.conf import settings

    from apps.accounts.retention import RetentionPolicy

    policy = RetentionPolicy.from_settings()
    return Response(
        {
            "retention": {
                "unverified_days": policy.unverified_days,
                "inactive_days": policy.inactive_days,
                "warning_days": policy.warning_days,
                "chat_days": policy.chat_days,
            },
            "gemini_enabled": bool(getattr(settings, "GEMINI_API_KEY", "")),
        }
    )
