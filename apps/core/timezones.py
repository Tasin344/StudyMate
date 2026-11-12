"""Per-user time zones: which calendar day "today" is for a student.

The site ``TIME_ZONE`` is only the fallback.  A student's own zone is
``NotificationPreference.timezone``, which the SPA keeps in sync with the
device (unless the student picked a zone by hand), so dates the API computes
match the dates the SPA shows.  Use these helpers for every user-facing
"today": study-plan dates, AI quota days, streaks, activity calendars.
Platform-wide numbers (staff reports, the site budget) stay on site time.

The zone is looked up at most once per user object (one small query, or
none when ``notification_preference`` was ``select_related``); request
users are per request, so the cache never outlives a request in production.
Saving or deleting a preference invalidates every cached zone.
"""
from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.conf import settings
from django.db.models.signals import post_delete, post_save
from django.utils import timezone

_CACHE_ATTR = "_studymate_tzinfo"
_PREFERENCE_MODEL = "notifications.NotificationPreference"
#: Bumped whenever a preference changes; cached zones of older generations are stale.
_generation = 0


def parse_zone(name) -> ZoneInfo | None:
    """The zone called ``name``, or None for an empty or unknown name."""
    if not name or not isinstance(name, str):
        return None
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return None


def site_timezone() -> ZoneInfo:
    return ZoneInfo(settings.TIME_ZONE)


def zone_or_site(name) -> ZoneInfo:
    """The zone called ``name``; an empty or unknown name falls back to the site zone."""
    return parse_zone(name) or site_timezone()


def _preference_zone_name(user) -> str | None:
    from apps.notifications.models import NotificationPreference

    accessor = NotificationPreference._meta.get_field("user").remote_field.get_accessor_name()
    fields_cache = getattr(getattr(user, "_state", None), "fields_cache", {})
    if accessor in fields_cache:  # select_related / already loaded
        preference = fields_cache[accessor]
        return preference.timezone if preference is not None else None
    return (
        NotificationPreference.objects.filter(user_id=user.pk).values_list("timezone", flat=True).first()
    )


def user_timezone(user) -> ZoneInfo:
    """The zone ``user`` lives in (the site zone for anonymous users)."""
    if user is None or not getattr(user, "is_authenticated", False) or getattr(user, "pk", None) is None:
        return site_timezone()
    cached = getattr(user, _CACHE_ATTR, None)
    if cached is not None and cached[0] == _generation:
        return cached[1]
    zone = zone_or_site(_preference_zone_name(user))
    setattr(user, _CACHE_ATTR, (_generation, zone))
    return zone


def user_localtime(user, value: dt.datetime | None = None) -> dt.datetime:
    """``value`` (default: now) on ``user``'s wall clock."""
    return timezone.localtime(value or timezone.now(), user_timezone(user))


def user_today(user, now: dt.datetime | None = None) -> dt.date:
    """The calendar date it is for ``user``."""
    return user_localtime(user, now).date()


def day_bounds(day: dt.date, zone) -> tuple[dt.datetime, dt.datetime]:
    """Local midnight starting ``day`` and the next one, as aware datetimes."""
    start = dt.datetime.combine(day, dt.time.min, tzinfo=zone)
    end = dt.datetime.combine(day + dt.timedelta(days=1), dt.time.min, tzinfo=zone)
    return start, end


def user_day_bounds(user, day: dt.date) -> tuple[dt.datetime, dt.datetime]:
    """Start (inclusive) and end (exclusive) of ``day`` in ``user``'s zone."""
    return day_bounds(day, user_timezone(user))


def _forget_cached_zones(**kwargs) -> None:
    global _generation
    _generation += 1


post_save.connect(
    _forget_cached_zones, sender=_PREFERENCE_MODEL, weak=False, dispatch_uid="core.timezones.preference_saved"
)
post_delete.connect(
    _forget_cached_zones, sender=_PREFERENCE_MODEL, weak=False, dispatch_uid="core.timezones.preference_deleted"
)
