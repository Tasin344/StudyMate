"""Public, signed-out endpoints.

``GET /api/public/landing-example/``: the landing page's example card, computed by the real
forecast and diagnosis of a configured demo account (``LANDING_EXAMPLE_USER``): its course with
the most processed past papers, the three topics most likely to cost marks and the current root
cause. Only aggregate numbers and concept names leave the server - no name, username, email or id.
404 when nothing is configured (the page then shows the features without numbers). Cached.
"""

from __future__ import annotations

import logging

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db.models import Count, Q
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

logger = logging.getLogger("studymate.api")

CACHE_KEY = "landing:example:v1"
CACHE_SECONDS = 600
TOP = 3


def landing_example() -> dict | None:
    """The example payload, or None when there is nothing to show."""
    from apps.courses.models import Course
    from apps.learner import forecast, services
    from apps.learner.models import PastPaper

    username = (getattr(settings, "LANDING_EXAMPLE_USER", "") or "").strip()
    if not username:
        return None
    user = get_user_model().objects.filter(username=username, is_active=True, is_staff=False, is_superuser=False).first()
    if user is None:
        return None
    ready = Q(past_papers__status=PastPaper.Status.READY)
    course = (Course.objects.filter(owner=user).annotate(papers=Count("past_papers", filter=ready, distinct=True))
              .filter(papers__gt=0).order_by("-papers", "code").first())
    if course is None:
        return None
    data = forecast.build_forecast(user, course, relink=False)
    concepts = data["concepts"][:TOP]
    if not concepts or not data["typical_total"]:
        return None
    biggest = max(row["weight"] for row in concepts) or 1.0
    cause = None
    try:
        diagnosis = services.diagnose(user, course)
        first = (diagnosis.get("root_causes") or [None])[0]
        if first:
            dependent = (first.get("dependents") or [None])[0]
            cause = {
                "name": first["name"],
                "missed": first.get("missed", 0),
                "dependent": {"name": dependent["name"], "missed": dependent.get("missed", 0)} if dependent else None,
            }
    except Exception:  # noqa: BLE001 - the card works without the root cause
        logger.warning("Landing example: no diagnosis for the demo course", exc_info=True)
    years = data["years"]
    return {
        "course": {"code": course.code},
        "papers": data["papers"],
        "years": [years[0], years[-1]] if years else [],
        "typical_total": data["typical_total"],
        "at_risk_marks": data["at_risk_marks"],
        "concepts": [
            {"name": row["name"], "band": row["band"], "risk_marks": row["risk_marks"],
             "share": round(row["weight"] / biggest, 3), "mastery": row["mastery"]}
            for row in concepts
        ],
        "cause": cause,
    }


class LandingExampleView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []  # public: never tied to the visitor's session

    def get(self, request):
        data = cache.get(CACHE_KEY)
        if data is None:
            data = landing_example() or {}
            cache.set(CACHE_KEY, data, CACHE_SECONDS)
        if not data:
            return Response({"error": {"code": "not_configured", "message": "No example to show."}},
                            status=status.HTTP_404_NOT_FOUND)
        return Response(data)
