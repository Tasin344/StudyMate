"""API routes for: Planner: server-side tasks, calendar feed, exam prep plans.

Included by apps/api/urls.py under /api/ (and /api/v1/).  Viewsets use a
local ``SimpleRouter``: a ``DefaultRouter`` would add a second API-root view
that shadows the main one.
"""

from django.urls import include, path, re_path
from rest_framework.routers import SimpleRouter

from apps.planner import calendar_views

from . import views_planner

router = SimpleRouter()
router.register("tasks", views_planner.PersonalTaskViewSet, basename="task")
router.register("study-plans", views_planner.StudyPlanViewSet, basename="study-plan")
router.register("study-sessions", views_planner.StudySessionViewSet, basename="study-session")

urlpatterns = [
    path("calendar/feed/", views_planner.calendar_feed_view, name="calendar-feed"),
    path("calendar/feed/regenerate/", views_planner.calendar_feed_regenerate_view, name="calendar-feed-regenerate"),
    # Public: no session or token header, the secret in the URL is the credential.
    re_path(r"^calendar/(?P<token>[A-Za-z0-9_-]{20,128})\.ics$", calendar_views.calendar_feed_view, name="calendar-feed-ics"),
    path("", include(router.urls)),
]
