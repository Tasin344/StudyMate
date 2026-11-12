"""iCalendar downloads of the planner.

* ``calendar_export_view`` - one-off download for the signed-in user.
* ``calendar_feed_view`` - the public subscription feed, reached by calendar
  apps without a session; the secret token in the URL identifies the user.
"""
from __future__ import annotations

import datetime as dt
import logging

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpResponse
from django.utils import timezone
from django.views.decorators.http import require_GET

from .calendar_feed import build_user_calendar
from .models import CalendarFeed
from .throttling import CalendarFeedThrottle

logger = logging.getLogger(__name__)

#: ``last_accessed_at`` is only rewritten when older than this, so frequent
#: polling does not turn every fetch into a database write.
ACCESS_STAMP_GRANULARITY = dt.timedelta(minutes=5)


def site_base(request) -> str:
    """Public base URL: ``SITE_URL`` if configured, else from the request."""
    base = getattr(settings, "SITE_URL", "") or ""
    if not base and request is not None:
        base = request.build_absolute_uri("/")
    return base.rstrip("/")


def _ics_response(content: str, filename: str) -> HttpResponse:
    response = HttpResponse(content, content_type="text/calendar; charset=utf-8")
    response["Content-Disposition"] = f'inline; filename="{filename}"'
    # The URL is a credential: never let a shared cache keep a copy.
    response["Cache-Control"] = "private, max-age=300"
    response["X-Robots-Tag"] = "noindex, nofollow"
    response["Referrer-Policy"] = "no-referrer"
    return response


@login_required
def calendar_export_view(request):
    response = _ics_response(build_user_calendar(request.user, base_url=site_base(request)), "studymate.ics")
    response["Content-Disposition"] = 'attachment; filename="studymate.ics"'
    return response


@require_GET
def calendar_feed_view(request, token: str):
    throttle = CalendarFeedThrottle()
    if not throttle.allow_request(request, None):
        wait = throttle.wait()
        response = HttpResponse("Too many requests.", status=429, content_type="text/plain; charset=utf-8")
        response["Retry-After"] = str(max(1, int(wait or 60)))
        return response
    feed = CalendarFeed.objects.select_related("user").filter(token=token).first()
    if feed is None or not feed.user.is_active:
        raise Http404("Unknown calendar feed.")
    now = timezone.now()
    if feed.last_accessed_at is None or now - feed.last_accessed_at > ACCESS_STAMP_GRANULARITY:
        CalendarFeed.objects.filter(pk=feed.pk).update(last_accessed_at=now)
    return _ics_response(build_user_calendar(feed.user, now=now, base_url=site_base(request)), "studymate.ics")
