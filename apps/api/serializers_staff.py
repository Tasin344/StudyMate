"""Serializers for the staff console API (read-only views of other users' data).

Every field is listed explicitly: nothing about credentials (password
hashes, tokens, lockout counters) is ever serialised here.
"""

from __future__ import annotations

from django.contrib.auth import get_user_model
from rest_framework import serializers

from apps.documents.models import Document

User = get_user_model()


class StaffUserRowSerializer(serializers.ModelSerializer):
    """One row of the staff user list; relies on the list annotations."""

    display_name = serializers.CharField(read_only=True)
    course_count = serializers.IntegerField(read_only=True)
    document_count = serializers.IntegerField(read_only=True)
    ai_calls_30d = serializers.IntegerField(read_only=True)
    cost_30d = serializers.FloatField(read_only=True)
    last_event_at = serializers.DateTimeField(read_only=True)
    email_verified = serializers.BooleanField(read_only=True)

    class Meta:
        model = User
        fields = (
            "id", "username", "email", "full_name", "display_name", "role",
            "is_active", "is_staff", "is_superuser", "date_joined", "last_login",
            "last_active_date", "last_event_at", "course_count", "document_count",
            "ai_calls_30d", "cost_30d", "email_verified",
        )
        read_only_fields = fields


class StaffUserDetailSerializer(StaffUserRowSerializer):
    class Meta(StaffUserRowSerializer.Meta):
        fields = StaffUserRowSerializer.Meta.fields + (
            "institution", "preferred_language", "streak_days",
        )
        read_only_fields = fields


class _OwnerSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    username = serializers.CharField()
    email = serializers.EmailField()


class _CourseSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    code = serializers.CharField()
    title = serializers.CharField()


class StaffDocumentSerializer(serializers.ModelSerializer):
    owner = _OwnerSerializer(read_only=True)
    course = _CourseSerializer(read_only=True)

    class Meta:
        model = Document
        fields = (
            "id", "title", "original_filename", "file_type", "file_size", "status",
            "status_message", "progress", "page_count", "chunk_count", "owner",
            "course", "created_at", "updated_at",
        )
        read_only_fields = fields
