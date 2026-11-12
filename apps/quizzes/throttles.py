"""Rate limits of the learning endpoints (rates in settings_parts/learning.py)."""

from __future__ import annotations

from rest_framework.throttling import SimpleRateThrottle, UserRateThrottle

from apps.api.throttling import _client_address


class QuizSubmitThrottle(UserRateThrottle):
    scope = "quiz_submit"


class PracticeMistakesThrottle(UserRateThrottle):
    scope = "practice_mistakes"


class ShareWriteThrottle(UserRateThrottle):
    scope = "share_write"


class SharePreviewThrottle(SimpleRateThrottle):
    """Per client address, signed in or not: the preview is public."""

    scope = "share_preview"

    def get_cache_key(self, request, view):
        return self.cache_format % {"scope": self.scope, "ident": _client_address(request)}


class StudyGroupThrottle(UserRateThrottle):
    scope = "study_groups"


class StudyGroupJoinThrottle(UserRateThrottle):
    scope = "study_group_join"


class FlashcardReviewThrottle(UserRateThrottle):
    scope = "flashcard_review"
