"""Rate limits of the learner endpoints (rates in settings_parts/learning.py)."""

from __future__ import annotations

from rest_framework.throttling import UserRateThrottle


class LearnerRebuildThrottle(UserRateThrottle):
    scope = "learner_rebuild"


class LearnerRepairThrottle(UserRateThrottle):
    scope = "learner_repair"


class TeachBackThrottle(UserRateThrottle):
    scope = "teachback"


class PastPaperUploadThrottle(UserRateThrottle):
    scope = "past_paper_upload"


class ForecastPracticeThrottle(UserRateThrottle):
    scope = "forecast_practice"


class VivaStartThrottle(UserRateThrottle):
    scope = "viva_start"


class VivaAnswerThrottle(UserRateThrottle):
    scope = "viva_answer"
