"""The global leaderboard: GET /api/leaderboard/ (rules in apps/quizzes/leaderboard.py).

Query parameters: ``scope`` = overall | course, ``course`` = a course key
from the answer's ``courses`` list (default: the first), ``period`` = week |
month | all.  Signed-in users only; the general ``default`` throttle applies.
"""

from __future__ import annotations

from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.quizzes.leaderboard import LeaderboardError, leaderboard_for

from .views_learning import error_response


class LeaderboardView(APIView):
    """GET: the top 50 of the overall or a course board, the viewer's own row and their course list."""

    permission_classes = [IsAuthenticated]
    throttle_scope = "default"

    def get(self, request):
        params = request.query_params
        try:
            payload = leaderboard_for(
                request.user,
                scope=params.get("scope", "overall"),
                period=params.get("period", "week"),
                course=params.get("course"),
            )
        except LeaderboardError as exc:
            return error_response(exc.code, exc.message, exc.status)
        return Response(payload)
