"""Small template filters shared across the StudyMate pages."""

from __future__ import annotations

from django import template

register = template.Library()


@register.filter
def mmss(value) -> str:
    """Format a number of seconds as ``m:ss``.

    Used by the quiz timer, which shows a countdown rather than a raw
    number of seconds.
    """
    try:
        total = int(value)
    except (TypeError, ValueError):
        return "0:00"

    if total < 0:
        total = 0

    minutes, seconds = divmod(total, 60)
    return f"{minutes}:{seconds:02d}"


@register.filter
def get_item(mapping, key):
    """Look a key up in a dictionary, or return nothing.

    Django's template language can read a fixed key out of a dictionary
    (``{{ counts.summary }}``) but not a key held in a variable, which is
    what a list of filter chips needs.
    """
    if mapping is None:
        return None
    try:
        return mapping.get(key)
    except AttributeError:
        return None
