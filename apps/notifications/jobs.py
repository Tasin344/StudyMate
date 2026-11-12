"""The scheduled notification jobs: plan, deduplicate, create, deliver.

Each planner looks at the clock *of each user* (their timezone lives in
``NotificationPreference``) and returns the notifications that are due
right now.  ``run`` drops the ones that already exist (``dedupe_key``) and
creates the rest, so every job can run as often as wanted - from Celery
beat or from ``manage.py send_due_notifications``.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db.models import Avg, Count, Sum
from django.utils import timezone

from apps.core.models import UsageEvent
from apps.planner.models import PomodoroSession
from apps.quizzes.models import Flashcard, QuizAttempt

from .delivery import create_notification, deliver_deferred, preferences_for
from .items import OpenItem, open_items
from .models import Notification, NotificationPreference
from .schedule import end_of_local_day, local

logger = logging.getLogger("studymate.notifications")

Kind = Notification.Kind
JOBS = ("deadlines", "review", "weekly")


@dataclass
class Planned:
    user: object
    pref: NotificationPreference
    kind: str
    title: str
    body: str
    url: str
    dedupe_key: str
    data: dict = field(default_factory=dict)
    expires_at: datetime | None = None


@dataclass
class RunResult:
    planned: list = field(default_factory=list)
    created: int = 0
    deferred: int = 0


# -- formatting ------------------------------------------------------------------

def plural(n: int, word: str, many: str | None = None) -> str:
    return f"{n} {word if n == 1 else (many or word + 's')}"


def fmt_local(dt: datetime, pref) -> str:
    wall = local(dt, pref)
    return f"{wall:%a} {wall.day} {wall:%b}, {wall:%H:%M}"


def due_phrase(delta: timedelta) -> str:
    seconds = max(0, delta.total_seconds())
    if seconds < 3600:
        return "in " + plural(max(1, round(seconds / 60)), "minute")
    return "in " + plural(round(seconds / 3600), "hour")


def fmt_minutes(minutes: int) -> str:
    hours, rest = divmod(int(minutes), 60)
    if not hours:
        return f"{rest} min"
    return f"{hours} h {rest} min" if rest else f"{hours} h"


# -- deadline reminders ----------------------------------------------------------------

def plan_deadline_reminders(now: datetime, user_ids=None) -> list[Planned]:
    """24h and 1h reminders for everything that is not finished yet."""
    items = open_items(now, now + timedelta(hours=24), user_ids)
    prefs = preferences_for({item.user.pk for item in items})
    planned = []
    for item in items:
        pref = prefs[item.user.pk]
        left = item.due_at - now
        window = "1h" if left <= timedelta(hours=1) else "24h"
        due_local = fmt_local(item.due_at, pref)
        planned.append(Planned(
            user=item.user,
            pref=pref,
            kind=Kind.DEADLINE,
            title=f"{item.title} is due {due_phrase(left)}",
            body=" · ".join(filter(None, [item.label, item.course, f"due {due_local}"])),
            url="#/planner",
            dedupe_key=f"{item.source}:{item.pk}:{window}",
            data={
                "window": window,
                "source": item.source,
                "item_title": item.title,
                "item_label": item.label,
                "course": item.course,
                "due_at": item.due_at.isoformat(),
                "due_local": due_local,
                "action_label": "Open your planner",
            },
            expires_at=item.due_at,
        ))
    return planned


# -- daily review nudge -----------------------------------------------------------------

def plan_review_nudges(now: datetime, user_ids=None) -> list[Planned]:
    """Morning nudge (local time) for users with flashcards due."""
    due = Flashcard.objects.filter(next_review_at__lte=now, user__is_active=True)
    if user_ids is not None:
        due = due.filter(user_id__in=list(user_ids))
    counts = dict(due.values("user_id").annotate(n=Count("id")).values_list("user_id", "n"))
    if not counts:
        return []
    prefs = preferences_for(counts.keys())
    start = settings.NOTIFICATIONS_REVIEW_HOUR
    end = start + settings.NOTIFICATIONS_REVIEW_WINDOW_HOURS
    wanted = [
        uid for uid, pref in prefs.items()
        if pref.daily_review_nudge and start <= local(now, pref).hour < end
    ]
    users = get_user_model().objects.in_bulk(wanted)
    planned = []
    for uid in wanted:
        user, pref, n = users[uid], prefs[uid], counts[uid]
        streak = current_streak(user, now, pref)
        body = "A few minutes of review now keeps them fresh."
        if streak:
            body += f" Keep your {streak}-day streak going."
        planned.append(Planned(
            user=user,
            pref=pref,
            kind=Kind.REVIEW,
            title=f"{plural(n, 'card')} ready for review",
            body=body,
            url="#/review",
            dedupe_key=f"review:{local(now, pref).date().isoformat()}",
            data={"due_count": n},
            expires_at=end_of_local_day(pref, now),
        ))
    return planned


# -- weekly progress digest ---------------------------------------------------------------

def current_streak(user, now: datetime, pref) -> int:
    """The streak, or 0 when the user missed yesterday."""
    last = getattr(user, "last_active_date", None)
    if not last or (local(now, pref).date() - last).days > 1:
        return 0
    return user.streak_days or 0


def weekly_stats(user, now: datetime, pref, upcoming: list[OpenItem]) -> dict:
    since = now - timedelta(days=7)
    quiz = QuizAttempt.objects.filter(user=user, completed_at__gte=since, completed_at__lt=now).aggregate(
        n=Count("id"), avg=Avg("percentage"), seconds=Sum("time_taken_seconds")
    )
    focus = PomodoroSession.objects.filter(
        user=user, completed=True, started_at__gte=since, started_at__lt=now
    ).aggregate(minutes=Sum("duration_minutes"))
    cards = UsageEvent.objects.filter(
        user=user, event_type=UsageEvent.EventType.FLASHCARD_REVIEWED, created_at__gte=since, created_at__lt=now
    ).count()
    minutes = round((quiz["seconds"] or 0) / 60) + (focus["minutes"] or 0)
    first, last = local(since + timedelta(minutes=1), pref).date(), local(now, pref).date()
    return {
        "week_label": f"{first.day} {first:%b} – {last.day} {last:%b}",
        "quizzes_taken": quiz["n"],
        "average_score": round(quiz["avg"]) if quiz["avg"] is not None else None,
        "study_minutes": minutes,
        "study_time": fmt_minutes(minutes),
        "cards_reviewed": cards,
        "streak_days": current_streak(user, now, pref),
        "upcoming": [
            {"title": i.title, "label": i.label, "course": i.course, "due_local": fmt_local(i.due_at, pref)}
            for i in upcoming[:5]
        ],
        "upcoming_total": len(upcoming),
    }


def weekly_summary(stats: dict) -> str:
    parts = [plural(stats["quizzes_taken"], "quiz", "quizzes")]
    if stats["average_score"] is not None:
        parts.append(f"{stats['average_score']}% average")
    parts.append(f"{stats['study_time']} studied")
    parts.append(plural(stats["cards_reviewed"], "card") + " reviewed")
    if stats["streak_days"]:
        parts.append(f"{stats['streak_days']}-day streak")
    return " · ".join(parts)


def plan_weekly_digests(now: datetime, user_ids=None) -> list[Planned]:
    """Sunday-evening (local) digest for users who studied or have work due."""
    since = now - timedelta(days=7)
    upcoming_by_user = defaultdict(list)
    for item in open_items(now, now + timedelta(days=7), user_ids):
        upcoming_by_user[item.user.pk].append(item)

    candidates = set(upcoming_by_user)
    for qs in (
        QuizAttempt.objects.filter(completed_at__gte=since, completed_at__lt=now),
        UsageEvent.objects.filter(
            event_type=UsageEvent.EventType.FLASHCARD_REVIEWED, created_at__gte=since, created_at__lt=now
        ),
        PomodoroSession.objects.filter(completed=True, started_at__gte=since, started_at__lt=now),
    ):
        candidates |= set(qs.values_list("user_id", flat=True).distinct())
    if user_ids is not None:
        candidates &= set(user_ids)
    if not candidates:
        return []

    prefs = preferences_for(candidates)
    keys = {}
    for uid, pref in prefs.items():
        wall = local(now, pref)
        if (
            pref.weekly_progress_email
            and wall.weekday() == settings.NOTIFICATIONS_WEEKLY_WEEKDAY
            and wall.hour >= settings.NOTIFICATIONS_WEEKLY_HOUR
        ):
            year, week, _ = wall.isocalendar()
            keys[uid] = f"weekly:{year}-W{week:02d}"
    sent = set(
        Notification.objects.filter(user_id__in=list(keys), dedupe_key__in=set(keys.values()))
        .values_list("user_id", "dedupe_key")
    )
    users = get_user_model().objects.filter(is_active=True).in_bulk([u for u in keys if (u, keys[u]) not in sent])
    planned = []
    for uid, user in users.items():
        pref = prefs[uid]
        stats = weekly_stats(user, now, pref, upcoming_by_user.get(uid, []))
        summary = weekly_summary(stats)
        stats.update({
            "action_label": "See your progress",
            "email_subject": f"Your StudyMate week: {summary.split(' · ')[0]}, {stats['study_time']} studied",
        })
        planned.append(Planned(
            user=user,
            pref=pref,
            kind=Kind.WEEKLY,
            title="Your week in review",
            body=summary,
            url="#/analytics",
            dedupe_key=keys[uid],
            data=stats,
            expires_at=now + timedelta(days=2),
        ))
    return planned


PLANNERS = {
    "deadlines": plan_deadline_reminders,
    "review": plan_review_nudges,
    "weekly": plan_weekly_digests,
}


def run(now: datetime | None = None, *, jobs=JOBS, dry_run: bool = False, user_ids=None,
        deferred: bool = False) -> RunResult:
    """Plan the given jobs at ``now`` and create what is new.

    Args:
        dry_run: only plan; nothing is written or sent.
        user_ids: limit to these users.
        deferred: also deliver email/push whose quiet hours have ended.
    """
    now = now or timezone.now()
    planned: list[Planned] = []
    for job in jobs:
        planned.extend(PLANNERS[job](now, user_ids=user_ids))

    existing = set()
    if planned:
        existing = set(
            Notification.objects.filter(
                user_id__in={p.user.pk for p in planned}, dedupe_key__in={p.dedupe_key for p in planned}
            ).values_list("user_id", "dedupe_key")
        )
    result = RunResult(planned=[p for p in planned if (p.user.pk, p.dedupe_key) not in existing])
    if dry_run:
        return result

    for p in result.planned:
        try:
            created = create_notification(
                p.user, kind=p.kind, title=p.title, body=p.body, url=p.url, dedupe_key=p.dedupe_key,
                data=p.data, expires_at=p.expires_at, pref=p.pref, now=now,
            )
        except Exception:  # noqa: BLE001 - one bad row must not stop the run
            logger.exception("Could not create notification %s for user %s", p.dedupe_key, p.user.pk)
            continue
        if created is not None:
            result.created += 1
    if deferred:
        result.deferred = deliver_deferred(now)
    return result
