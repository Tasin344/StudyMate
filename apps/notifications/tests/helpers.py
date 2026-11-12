"""Shared fixtures for the notification tests."""

from __future__ import annotations

from datetime import datetime, timezone as dt_timezone

from django.contrib.auth import get_user_model

from apps.core.models import UsageEvent

UTC = dt_timezone.utc


def utc(*args) -> datetime:
    return datetime(*args, tzinfo=UTC)


def make_user(username="ana", verified=True, **extra):
    user = get_user_model().objects.create_user(
        username, f"{username}@example.com", "x-Strong-pass-123", **extra
    )
    if verified:
        UsageEvent.objects.create(user=user, event_type=UsageEvent.EventType.EMAIL_VERIFIED)
    return user


def personal_task_model():
    """The planner's PersonalTask model, when that app ships it."""
    try:
        from apps.planner.models import PersonalTask
    except ImportError:
        return None
    return PersonalTask
