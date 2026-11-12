"""Notifications API: inbox, preferences, test, web push, unsubscribe."""

from __future__ import annotations

import uuid

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import SimpleRateThrottle
from rest_framework.views import APIView

from apps.api.throttling import _client_address

from .delivery import create_notification
from .emails import CATEGORIES, read_unsubscribe_token, set_email_subscription
from .models import Notification, NotificationPreference, PushSubscription
from .push import push_enabled
from .serializers import (
    NotificationSerializer,
    PreferenceSerializer,
    PushSubscribeSerializer,
    PushUnsubscribeSerializer,
    UnsubscribeSerializer,
)


class NotificationViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    """The signed-in user's inbox, newest first.

    ``?unread=true`` keeps unread entries only; ``?kind=deadline`` filters by kind.
    """

    serializer_class = NotificationSerializer
    permission_classes = [IsAuthenticated]
    throttle_scope = "notifications"
    filter_backends: list = []
    lookup_value_regex = "[0-9a-fA-F-]{32,36}"

    def get_queryset(self):
        queryset = Notification.objects.filter(user=self.request.user).order_by("-created_at")
        if self.action == "list":
            params = self.request.query_params
            if params.get("unread") in ("1", "true"):
                queryset = queryset.filter(read_at__isnull=True)
            if params.get("kind") in Notification.Kind.values:
                queryset = queryset.filter(kind=params["kind"])
        return queryset

    @action(detail=True, methods=["post"])
    def read(self, request, pk=None):
        notification = self.get_object()
        if notification.read_at is None:
            notification.read_at = timezone.now()
            notification.save(update_fields=["read_at"])
        return Response(self.get_serializer(notification).data)

    @action(detail=False, methods=["post"], url_path="read-all")
    def read_all(self, request):
        updated = self.get_queryset().filter(read_at__isnull=True).update(read_at=timezone.now())
        return Response({"updated": updated})

    @action(detail=False, methods=["get"], url_path="unread-count")
    def unread_count(self, request):
        return Response({"count": self.get_queryset().filter(read_at__isnull=True).count()})


class PreferencesView(APIView):
    """GET / PATCH the signed-in user's notification preferences."""

    permission_classes = [IsAuthenticated]
    throttle_scope = "notifications"
    serializer_class = PreferenceSerializer

    def get(self, request):
        return Response(PreferenceSerializer(NotificationPreference.for_user(request.user)).data)

    def patch(self, request):
        serializer = PreferenceSerializer(
            NotificationPreference.for_user(request.user), data=request.data, partial=True
        )
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)


class TestNotificationView(APIView):
    """Send a test notification to the inbox, every push device and by email."""

    permission_classes = [IsAuthenticated]
    throttle_scope = "notifications_test"
    serializer_class = NotificationSerializer

    def post(self, request):
        pref = NotificationPreference.for_user(request.user)
        notification = create_notification(
            request.user,
            kind=Notification.Kind.SYSTEM,
            title="Test notification",
            body="Notifications are working - this is how reminders will reach you.",
            url="#/notifications",
            dedupe_key=f"test:{uuid.uuid4().hex}",
            data={"action_label": "Open notifications"},
            email=pref.email_deadline_reminders or pref.weekly_progress_email,
            push=True,
            respect_quiet_hours=False,
            force_unread=True,
            pref=pref,
        )
        notification.refresh_from_db()
        return Response(
            {
                "notification": NotificationSerializer(notification).data,
                "email": notification.email_status,
                "push": notification.push_status,
            },
            status=status.HTTP_201_CREATED,
        )


class PushPublicKeyView(APIView):
    """The VAPID public key the browser subscribes with."""

    permission_classes = [IsAuthenticated]
    throttle_scope = "notifications"

    def get(self, request):
        enabled = push_enabled()
        return Response({"enabled": enabled, "public_key": settings.VAPID_PUBLIC_KEY if enabled else ""})


class PushSubscribeView(APIView):
    """Register (or move to this account) a browser's push subscription."""

    permission_classes = [IsAuthenticated]
    throttle_scope = "notifications_push"
    serializer_class = PushSubscribeSerializer

    def post(self, request):
        serializer = PushSubscribeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        endpoint = serializer.validated_data["endpoint"]
        keys = serializer.validated_data["keys"]
        values = {"user": request.user, "p256dh": keys["p256dh"], "auth": keys["auth"], "failure_count": 0}
        user_agent = (request.META.get("HTTP_USER_AGENT") or "")[:300]
        if user_agent:
            values["user_agent"] = user_agent
        endpoint_hash = PushSubscription.hash_endpoint(endpoint)
        created = False
        try:
            with transaction.atomic():
                sub = PushSubscription.objects.select_for_update().filter(endpoint_hash=endpoint_hash).first()
                if sub is None:
                    sub = PushSubscription.objects.create(endpoint=endpoint, **values)
                    created = True
                else:
                    for name, value in values.items():
                        setattr(sub, name, value)
                    sub.save()
        except IntegrityError:  # a concurrent request registered it first
            PushSubscription.objects.filter(endpoint_hash=endpoint_hash).update(**values)
            sub = PushSubscription.objects.get(endpoint_hash=endpoint_hash)

        # Keep the newest devices only.
        stale = PushSubscription.objects.filter(user=request.user).order_by("-created_at")[
            settings.NOTIFICATIONS_PUSH_MAX_DEVICES:
        ]
        PushSubscription.objects.filter(pk__in=list(stale.values_list("pk", flat=True))).delete()
        return Response(
            {"id": sub.pk, "push_service": sub.short_endpoint, "created_at": sub.created_at},
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class PushUnsubscribeView(APIView):
    """Forget a push subscription of the signed-in user (idempotent)."""

    permission_classes = [IsAuthenticated]
    throttle_scope = "notifications_push"
    serializer_class = PushUnsubscribeSerializer

    def post(self, request):
        serializer = PushUnsubscribeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        PushSubscription.objects.filter(
            user=request.user,
            endpoint_hash=PushSubscription.hash_endpoint(serializer.validated_data["endpoint"]),
        ).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class UnsubscribeIpThrottle(SimpleRateThrottle):
    scope = "notifications_unsubscribe"

    def get_cache_key(self, request, view):
        return self.cache_format % {"scope": self.scope, "ident": _client_address(request)}


def _mask_email(email: str) -> str:
    local_part, _, domain = (email or "").partition("@")
    if not domain:
        return ""
    return f"{local_part[:1]}***@{domain}"


class UnsubscribeView(APIView):
    """One-click unsubscribe from an email link - no sign-in.

    Accepts RFC 8058 one-click POSTs (token in the query string, form body
    ``List-Unsubscribe=One-Click``) and JSON from the SPA page
    (``{"token": ..., "action": "unsubscribe" | "resubscribe"}``).
    Session authentication is off, so no CSRF token is needed; the signed
    token is the credential.
    """

    authentication_classes: list = []
    permission_classes = [AllowAny]
    throttle_classes = [UnsubscribeIpThrottle]
    serializer_class = UnsubscribeSerializer

    def post(self, request):
        body = request.data if hasattr(request.data, "get") else {}
        serializer = UnsubscribeSerializer(
            data={
                "token": request.query_params.get("token") or body.get("token") or "",
                "action": body.get("action") or "unsubscribe",
            }
        )
        serializer.is_valid(raise_exception=True)
        found = read_unsubscribe_token(serializer.validated_data["token"])
        if found is None:
            raise ValidationError("This unsubscribe link is not valid.")
        user, category = found
        subscribed = serializer.validated_data["action"] == "resubscribe"
        set_email_subscription(user, category, subscribed)
        return Response(
            {
                "category": category,
                "label": CATEGORIES[category][0],
                "subscribed": subscribed,
                "email": _mask_email(user.email),
            }
        )
