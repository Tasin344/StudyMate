"""Serializers of the notifications API."""

from __future__ import annotations

import ipaddress
import re
from functools import lru_cache
from urllib.parse import urlparse
from zoneinfo import available_timezones

from django.conf import settings
from rest_framework import serializers

from apps.accounts.services import is_email_verified

from .models import Notification, NotificationPreference
from .push import push_enabled

B64URL = re.compile(r"^[A-Za-z0-9_-]+={0,2}$")


@lru_cache(maxsize=1)
def _zones() -> frozenset:
    return frozenset(available_timezones()) | {"UTC"}


class NotificationSerializer(serializers.ModelSerializer):
    read = serializers.SerializerMethodField()

    class Meta:
        model = Notification
        fields = ("id", "kind", "title", "body", "url", "read", "read_at", "created_at")
        read_only_fields = fields

    def get_read(self, obj) -> bool:
        return obj.read_at is not None


class PreferenceSerializer(serializers.ModelSerializer):
    quiet_hours_start = serializers.TimeField(
        format="%H:%M", input_formats=["%H:%M", "%H:%M:%S"], allow_null=True, required=False
    )
    quiet_hours_end = serializers.TimeField(
        format="%H:%M", input_formats=["%H:%M", "%H:%M:%S"], allow_null=True, required=False
    )
    email_verified = serializers.SerializerMethodField()
    push_available = serializers.SerializerMethodField()
    push_devices = serializers.SerializerMethodField()

    class Meta:
        model = NotificationPreference
        fields = (
            "in_app",
            "email_deadline_reminders",
            "push_deadline_reminders",
            "daily_review_nudge",
            "weekly_progress_email",
            "quiet_hours_start",
            "quiet_hours_end",
            "timezone",
            "timezone_auto",
            "updated_at",
            "email_verified",
            "push_available",
            "push_devices",
        )
        read_only_fields = ("updated_at",)

    def get_email_verified(self, obj) -> bool:
        return is_email_verified(obj.user)

    def get_push_available(self, obj) -> bool:
        return push_enabled()

    def get_push_devices(self, obj) -> int:
        return obj.user.push_subscriptions.count()

    def validate_timezone(self, value: str) -> str:
        value = (value or "").strip()
        if value not in _zones():
            raise serializers.ValidationError("Choose a valid IANA timezone, e.g. Asia/Dhaka.")
        return value

    def validate(self, attrs):
        start = attrs.get("quiet_hours_start", getattr(self.instance, "quiet_hours_start", None))
        end = attrs.get("quiet_hours_end", getattr(self.instance, "quiet_hours_end", None))
        if (start is None) != (end is None):
            raise serializers.ValidationError(
                {"quiet_hours_end": "Set both a start and an end for quiet hours, or neither."}
            )
        if start is not None and start == end:
            raise serializers.ValidationError({"quiet_hours_end": "Quiet hours must end at a different time."})
        return attrs


def _host_allowed(host: str) -> bool:
    allowed = settings.NOTIFICATIONS_PUSH_ALLOWED_HOSTS
    if not allowed:
        return True
    return any(host == suffix or host.endswith("." + suffix) for suffix in allowed)


class PushKeysSerializer(serializers.Serializer):
    p256dh = serializers.CharField(max_length=200)
    auth = serializers.CharField(max_length=100)

    def validate(self, attrs):
        for name, value in attrs.items():
            if not B64URL.match(value):
                raise serializers.ValidationError({name: "Expected a base64url key."})
        return attrs


class PushSubscribeSerializer(serializers.Serializer):
    """The ``PushSubscription.toJSON()`` shape a browser produces."""

    endpoint = serializers.URLField(max_length=1000)
    keys = PushKeysSerializer()

    def validate_endpoint(self, value: str) -> str:
        # The server POSTs to this URL, so it must be a real push service and
        # never a host on the private network.
        parsed = urlparse(value)
        host = (parsed.hostname or "").lower()
        if parsed.scheme != "https" or not host or host == "localhost":
            raise serializers.ValidationError("Push endpoints must be https URLs of a push service.")
        try:
            ipaddress.ip_address(host)
        except ValueError:
            pass
        else:
            raise serializers.ValidationError("Push endpoints must use a host name.")
        if not _host_allowed(host):
            raise serializers.ValidationError("This push service is not supported.")
        return value


class PushUnsubscribeSerializer(serializers.Serializer):
    endpoint = serializers.URLField(max_length=1000)


class UnsubscribeSerializer(serializers.Serializer):
    token = serializers.CharField(max_length=500)
    action = serializers.ChoiceField(choices=["unsubscribe", "resubscribe"], default="unsubscribe")
