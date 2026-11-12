"""Local-time helpers: quiet hours and the user's wall clock."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone as dt_timezone


def local(now: datetime, pref) -> datetime:
    """``now`` on the wall clock of the user the preferences belong to."""
    return now.astimezone(pref.tzinfo)


def in_quiet_hours(pref, now: datetime) -> bool:
    """True when ``now`` falls into the user's quiet hours.

    The range is ``[start, end)``; a start after the end wraps midnight
    (22:00-07:00 covers the night).
    """
    if not pref.has_quiet_hours:
        return False
    wall = local(now, pref).time().replace(tzinfo=None)
    start, end = pref.quiet_hours_start, pref.quiet_hours_end
    if start < end:
        return start <= wall < end
    return wall >= start or wall < end


def quiet_hours_end(pref, now: datetime) -> datetime:
    """The next moment (UTC) after ``now`` at which the quiet hours end."""
    wall = local(now, pref)
    for days in (0, 1):
        candidate = datetime.combine(
            wall.date() + timedelta(days=days), pref.quiet_hours_end, tzinfo=pref.tzinfo
        )
        if candidate > wall:
            return candidate.astimezone(dt_timezone.utc)
    raise AssertionError("unreachable: an end time always exists within two days")


def end_of_local_day(pref, now: datetime) -> datetime:
    """Midnight (UTC) that closes the user's current calendar day."""
    wall = local(now, pref)
    midnight = datetime.combine(
        wall.date() + timedelta(days=1), datetime.min.time(), tzinfo=pref.tzinfo
    )
    return midnight.astimezone(dt_timezone.utc)
