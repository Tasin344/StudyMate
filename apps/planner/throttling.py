"""Rate limits for the planner endpoints.

Rates live in ``REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]`` (set by
``studymate/settings_parts/planner.py``) so they can be tuned per deployment.
"""
from __future__ import annotations

from rest_framework.throttling import SimpleRateThrottle, UserRateThrottle

from apps.api.throttling import _client_address


class PlannerRateThrottle(UserRateThrottle):
    """Board edits (create/move/reorder/delete) - generous, per user."""

    scope = "planner"


class StudyPlanGenerateThrottle(UserRateThrottle):
    """Creating or regenerating a study plan rebuilds many rows."""

    scope = "study_plan_generate"


class CalendarFeedThrottle(SimpleRateThrottle):
    """The public ``.ics`` feed is keyed on the client address.

    It is reached without authentication, so the address is the only
    thing to key on; the same ``NUM_PROXIES`` rules as the rest of the API
    decide which address that is.
    """

    scope = "calendar_feed"

    def get_cache_key(self, request, view):
        return self.cache_format % {"scope": self.scope, "ident": _client_address(request)}
