"""Rate limits of the learner endpoints (rates in settings_parts/learning.py)."""

from __future__ import annotations

from rest_framework.throttling import UserRateThrottle


class LearnerRebuildThrottle(UserRateThrottle):
    scope = "learner_rebuild"


class LearnerRepairThrottle(UserRateThrottle):
    scope = "learner_repair"


class TeachBackThrottle(UserRateThrottle):
    scope = "teachback"
