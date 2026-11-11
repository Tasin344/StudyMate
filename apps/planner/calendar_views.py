"""ICS calendar export for planner deadlines and assignments."""

from datetime import datetime

from django.contrib.auth.decorators import login_required
from django.http import HttpResponse
from django.utils import timezone

from apps.planner.models import Deadline, Assignment


def _ics_escape(value: str) -> str:
    return (value or "").replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def _fmt(dt) -> str:
    if timezone.is_aware(dt):
        dt = dt.astimezone(timezone.utc)
    return dt.strftime("%Y%m%dT%H%M%SZ")


@login_required
def calendar_export_view(request):
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//StudyMate//EN",
        "CALSCALE:GREGORIAN",
    ]
    user = request.user
    for d in Deadline.objects.filter(user=user, completed=False):
        lines += [
            "BEGIN:VEVENT",
            f"UID:deadline-{d.id}@studymate",
            f"DTSTAMP:{_fmt(timezone.now())}",
            f"DTSTART:{_fmt(d.due_at)}",
            f"DTEND:{_fmt(d.due_at)}",
            f"SUMMARY:{_ics_escape(d.title)}",
            f"DESCRIPTION:{_ics_escape(d.kind)}" + (f" - {d.course.code}" if d.course else ""),
            "END:VEVENT",
        ]
    for a in Assignment.objects.filter(user=user).exclude(status="graded"):
        if not a.due_at:
            continue
        lines += [
            "BEGIN:VEVENT",
            f"UID:assignment-{a.id}@studymate",
            f"DTSTAMP:{_fmt(timezone.now())}",
            f"DTSTART:{_fmt(a.due_at)}",
            f"DTEND:{_fmt(a.due_at)}",
            f"SUMMARY:{_ics_escape(a.title)}",
            f"DESCRIPTION:{_ics_escape(a.get_status_display())}" + (f" - {a.course.code}" if a.course else ""),
            "END:VEVENT",
        ]
    lines.append("END:VCALENDAR")
    content = "\r\n".join(lines) + "\r\n"
    response = HttpResponse(content, content_type="text/calendar; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="studymate.ics"'
    return response