"""Learning endpoints: share links (and study groups, see views_groups)."""

from __future__ import annotations

from django.conf import settings
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.courses.models import Course
from apps.quizzes.models import ShareLink
from apps.quizzes.sharing import ShareError, active_share, get_or_create_share, import_share, owned_target, preview
from apps.quizzes.throttles import SharePreviewThrottle, ShareWriteThrottle


def error_response(code: str, message: str, http_status: int) -> Response:
    return Response({"error": {"code": code, "message": message}}, status=http_status)


def share_error_response(exc: ShareError) -> Response:
    return error_response(exc.code, exc.message, exc.status)


class ShareCreateSerializer(serializers.Serializer):
    kind = serializers.ChoiceField(choices=ShareLink.Kind.choices)
    id = serializers.UUIDField()
    expires_in_days = serializers.IntegerField(min_value=1, required=False)

    def validate_expires_in_days(self, value):
        top = settings.SHARE_LINK_MAX_DAYS
        if value > top:
            raise serializers.ValidationError(f"A link can stay valid for at most {top} days.")
        return value


class OwnCourseSerializer(serializers.Serializer):
    course = serializers.UUIDField()

    def validate_course(self, value):
        from apps.courses.access import course_for

        course = course_for(self.context["request"].user, value)  # an own or joined course (own copy in it)
        if course is None:
            raise serializers.ValidationError("Pick one of your courses.")
        return course


def share_payload(link: ShareLink, target) -> dict:
    return {
        "token": link.token,
        "kind": link.kind,
        "object_id": str(link.object_id),
        "title": target.title,
        "path": f"#/shared/{link.token}",
        "import_count": link.import_count,
        "created_at": link.created_at,
        "expires_at": link.expires_at,
    }


class ShareCreateView(APIView):
    """POST /api/shares/ {kind, id, expires_in_days?}: a link to one of your decks or quizzes.

    Returns the existing active link when there is one (200), else a new one (201).
    """

    permission_classes = [IsAuthenticated]
    throttle_classes = [ShareWriteThrottle]

    def post(self, request):
        serializer = ShareCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        target = owned_target(request.user, data["kind"], data["id"])
        if target is None:
            return error_response("not_found", "That item does not exist.", status.HTTP_404_NOT_FOUND)
        link, created = get_or_create_share(request.user, data["kind"], target, data.get("expires_in_days"))
        return Response(share_payload(link, target), status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)


class ShareDetailView(APIView):
    """GET: public preview of a share (no answers). DELETE: the owner revokes it."""

    def get_permissions(self):
        return [AllowAny()] if self.request.method == "GET" else [IsAuthenticated()]

    def get_throttles(self):
        return [SharePreviewThrottle()] if self.request.method == "GET" else [ShareWriteThrottle()]

    def get(self, request, token):
        try:
            link = active_share(token)
        except ShareError as exc:
            return share_error_response(exc)
        body = preview(link)
        body["is_owner"] = bool(request.user.is_authenticated and request.user.pk == link.owner_id)
        return Response(body)

    def delete(self, request, token):
        updated = ShareLink.objects.filter(token=token, owner=request.user, revoked_at__isnull=True).update(
            revoked_at=timezone.now()
        )
        if not updated:
            return error_response("not_found", "That share link does not exist.", status.HTTP_404_NOT_FOUND)
        return Response(status=status.HTTP_204_NO_CONTENT)


class ShareImportView(APIView):
    """POST /api/shares/<token>/import/ {course}: copy the shared item into your course."""

    permission_classes = [IsAuthenticated]
    throttle_classes = [ShareWriteThrottle]

    def post(self, request, token):
        try:
            link = active_share(token)
        except ShareError as exc:
            return share_error_response(exc)
        serializer = OwnCourseSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        course = serializer.validated_data["course"]
        try:
            result = import_share(link, request.user, course)
        except ShareError as exc:
            return share_error_response(exc)
        return Response(
            {
                "kind": result.kind,
                "id": str(result.object.pk),
                "title": result.object.title,
                "course": str(course.pk),
                "course_code": course.code,
                "item_count": result.item_count,
            },
            status=status.HTTP_201_CREATED,
        )
