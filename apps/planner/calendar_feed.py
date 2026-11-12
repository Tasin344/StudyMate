"""Builds a user's planner as an iCalendar feed (see ``ics.py`` for syntax)."""
from __future__ import annotations

import datetime as dt

from django.conf import settings
from django.utils import timezone

from . import ics
from .models import Assignment, Deadline, PersonalTask, StudySession

#: Summary prefix and event length per deadline kind.  Exams and quizzes
#: are sittings that start at ``due_at``; everything else is "due by".
DEADLINE_STYLE = {
    Deadline.Kind.EXAM: ("Exam", dt.timedelta(hours=1)),
    Deadline.Kind.QUIZ: ("Quiz", dt.timedelta(hours=1)),
    Deadline.Kind.ASSIGNMENT: ("Due", dt.timedelta(minutes=15)),
    Deadline.Kind.PROJECT: ("Project due", dt.timedelta(minutes=15)),
    Deadline.Kind.OTHER: ("Deadline", dt.timedelta(minutes=15)),
}
DUE_LENGTH = dt.timedelta(minutes=15)
ALARM_BEFORE = dt.timedelta(hours=1)
MAX_EVENTS_PER_KIND = 500
MAX_DESCRIPTION = 2000


def spa_link(base_url: str, route: str) -> str:
    return f"{base_url.rstrip('/')}/#/{route}" if base_url else ""


def _course_line(course) -> str:
    return f"{course.code} - {course.title}" if course else ""


def _description(*parts: str) -> str:
    return "\n\n".join(p.strip() for p in parts if p and p.strip())[:MAX_DESCRIPTION]


def user_events(user, *, now: dt.datetime | None = None, base_url: str = "") -> list[ics.Event]:
    """All events of ``user``'s feed, in a stable order."""
    now = now or timezone.now()
    since = now - dt.timedelta(days=getattr(settings, "CALENDAR_FEED_PAST_DAYS", 30))
    planner_url = spa_link(base_url, "planner")
    events: list[ics.Event] = []

    deadlines = (
        Deadline.objects.filter(user=user, completed=False, due_at__gte=since)
        .select_related("course").order_by("due_at", "id")[:MAX_EVENTS_PER_KIND]
    )
    for d in deadlines:
        label, length = DEADLINE_STYLE.get(d.kind, DEADLINE_STYLE[Deadline.Kind.OTHER])
        events.append(ics.Event(
            uid=f"deadline-{d.id}@studymate", stamp=d.updated_at, summary=f"{label}: {d.title}",
            start=d.due_at, end=d.due_at + length, description=_description(_course_line(d.course), d.notes),
            categories=("StudyMate", d.get_kind_display()), url=planner_url, alarm_before=ALARM_BEFORE,
        ))

    assignments = (
        Assignment.objects.filter(
            user=user, due_at__isnull=False, due_at__gte=since,
            status__in=[Assignment.Status.TODO, Assignment.Status.IN_PROGRESS],
        ).select_related("course").order_by("due_at", "id")[:MAX_EVENTS_PER_KIND]
    )
    for a in assignments:
        events.append(ics.Event(
            uid=f"assignment-{a.id}@studymate", stamp=a.updated_at, summary=f"Due: {a.title}",
            start=a.due_at, end=a.due_at + DUE_LENGTH, description=_description(_course_line(a.course), a.description),
            categories=("StudyMate", "Assignment"), url=planner_url, alarm_before=ALARM_BEFORE,
        ))

    tasks = (
        PersonalTask.objects.filter(user=user, due_at__isnull=False, due_at__gte=since)
        .exclude(status=PersonalTask.Status.DONE)
        .select_related("course").order_by("due_at", "id")[:MAX_EVENTS_PER_KIND]
    )
    for t in tasks:
        events.append(ics.Event(
            uid=f"task-{t.id}@studymate", stamp=t.updated_at, summary=f"To do: {t.title}",
            start=t.due_at, end=t.due_at + DUE_LENGTH, description=_description(_course_line(t.course)),
            categories=("StudyMate", "Task"), url=planner_url, alarm_before=ALARM_BEFORE,
        ))

    events += study_day_events(user, since.date(), base_url)

    def sort_key(event: ics.Event):
        start = event.start
        if not isinstance(start, dt.datetime):
            start = dt.datetime.combine(start, dt.time.min, tzinfo=dt.timezone.utc)
        return (start, event.uid)

    return sorted(events, key=sort_key)


def study_day_events(user, since: dt.date, base_url: str) -> list[ics.Event]:
    """One all-day event per plan and day, listing that day's sessions."""
    sessions = (
        StudySession.objects.filter(plan__user=user, date__gte=since)
        .select_related("plan").order_by("plan_id", "date", "order")[: MAX_EVENTS_PER_KIND * 4]
    )
    days: dict[tuple, list[StudySession]] = {}
    for s in sessions:
        days.setdefault((s.plan_id, s.date), []).append(s)
    url = spa_link(base_url, "exam-prep")
    events = []
    for (plan_id, day), items in days.items():
        plan = items[0].plan
        minutes = sum(s.duration_minutes for s in items)
        lines = [f"- {s.get_kind_display()}: {s.topic} ({s.duration_minutes} min)" for s in items]
        events.append(ics.Event(
            uid=f"studyday-{plan_id}-{day:%Y%m%d}@studymate", stamp=plan.updated_at,
            summary=f"Study: {plan.title} ({minutes} min)", start=day, end=day + dt.timedelta(days=1),
            description=_description(f"Exam on {plan.exam_date:%a %d %b %Y}", "\n".join(lines)),
            categories=("StudyMate", "Exam prep"), url=url, transparent=True,
        ))
    return events


def build_user_calendar(user, *, now: dt.datetime | None = None, base_url: str = "") -> str:
    calendar = ics.Calendar(
        name="StudyMate",
        description=f"Deadlines, assignments, tasks and study sessions of {user.get_username()} on StudyMate.",
        events=user_events(user, now=now, base_url=base_url),
    )
    return calendar.to_ics()
