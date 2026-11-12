"""Serializers for support tickets and the staff audit log."""

from __future__ import annotations

import re
from urllib.parse import urlparse

from rest_framework import serializers

from .models import StaffAuditLog, SupportTicket

#: Control characters other than tab and newline.
_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


class SupportTicketSerializer(serializers.ModelSerializer):
    """A ticket as its author sees it."""

    category_label = serializers.CharField(source="get_category_display", read_only=True)
    status_label = serializers.CharField(source="get_status_display", read_only=True)

    class Meta:
        model = SupportTicket
        fields = (
            "id", "category", "category_label", "subject", "message", "page_url",
            "status", "status_label", "staff_reply", "replied_at", "created_at", "updated_at",
        )
        read_only_fields = fields


class SupportTicketCreateSerializer(serializers.ModelSerializer):
    """What a user may send when opening a ticket (nothing else is writable)."""

    category = serializers.ChoiceField(
        choices=SupportTicket.Category.choices, default=SupportTicket.Category.OTHER
    )
    subject = serializers.CharField(min_length=3, max_length=SupportTicket.SUBJECT_MAX)
    message = serializers.CharField(min_length=10, max_length=SupportTicket.MESSAGE_MAX)
    page_url = serializers.CharField(max_length=500, required=False, allow_blank=True, default="")

    class Meta:
        model = SupportTicket
        fields = ("category", "subject", "message", "page_url")

    def validate_subject(self, value: str) -> str:
        if "\n" in value or "\r" in value or _CONTROL_CHARS.search(value):
            raise serializers.ValidationError("The subject must be a single line of text.")
        return value

    def validate_message(self, value: str) -> str:
        return _CONTROL_CHARS.sub("", value)

    def validate_page_url(self, value: str) -> str:
        if not value:
            return value
        if value.startswith(("/", "#")) and not value.startswith("//"):
            return value
        parsed = urlparse(value)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise serializers.ValidationError("Enter the address of a StudyMate page.")
        return value


class StaffTicketUserSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    username = serializers.CharField()
    email = serializers.EmailField()
    display_name = serializers.CharField()


class StaffTicketSerializer(SupportTicketSerializer):
    """A ticket as staff see it in the inbox."""

    user = StaffTicketUserSerializer(read_only=True)
    replied_by = serializers.SlugRelatedField(slug_field="username", read_only=True)

    class Meta(SupportTicketSerializer.Meta):
        fields = SupportTicketSerializer.Meta.fields + ("user", "user_agent", "replied_by")
        read_only_fields = fields


class StaffTicketUpdateSerializer(serializers.Serializer):
    """The fields staff may change on a ticket."""

    status = serializers.ChoiceField(choices=SupportTicket.Status.choices, required=False)
    staff_reply = serializers.CharField(
        max_length=SupportTicket.REPLY_MAX, required=False, allow_blank=True
    )

    def validate(self, attrs):
        if not attrs:
            raise serializers.ValidationError("Send a status or a reply.")
        return attrs


class StaffAuditLogSerializer(serializers.ModelSerializer):
    class Meta:
        model = StaffAuditLog
        fields = (
            "id", "actor", "actor_repr", "action", "target_type", "target_id",
            "target_repr", "metadata", "ip", "created_at",
        )
        read_only_fields = fields
