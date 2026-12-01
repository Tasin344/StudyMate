"""The global leaderboard: one overall board and one board per course.

Points reward learning, not clicking, so they cannot be farmed:

* **Quizzes** - 10 points per correct answer on a student's *first*
  completed attempt of each quiz.  Retakes add nothing (the best attempt is
  not what counts: the first one shows what the student knew), and neither
  does a copy imported from a share whose title the student already earned
  points on (importing the same share again would otherwise make a fresh
  quiz with known answers).
* **Flashcards** - 1 point per card review, at most 200 a day per student
  (days in the site's time zone).
* **Vivas** - a finished viva with a score is worth half its percentage,
  rounded up: 90% -> 45 points, at most 50.

A period counts what happened inside it: this week (since Monday 00:00, site
time), this month (since the 1st) or all time.  A first attempt from before
the period keeps a retake inside it at zero.

Boards:

* *overall* - every active student (never staff, admins or deactivated
  accounts) who opted in (``User.show_on_leaderboards``, default on);
* *course* - the same students, counting only activity in courses whose
  code matches after normalising (upper case without spaces, dashes, dots
  and underscores: ``CSE 2201`` == ``cse-2201``).  Students usually create
  their own copy of a course with the same code; class-mode members' work
  points at the shared course, so it counts automatically.

Only students with points appear; ties share a rank (1, 2, 2, 4); the top 50
are listed by first name only (a prefix such as "Md." is skipped; an account
without a name is anonymous, never its username).  A hidden student is left out of everyone
else's board but still sees their own rank.  Boards are aggregated in a few
queries whatever the number of students and cached for a minute per
(scope, course, period); the viewer's own row is computed on its own when
they are not in the cached top.
"""

from __future__ import annotations

import bisect
import hashlib
import re
import time
from collections import defaultdict
from datetime import datetime

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db.models import Count, Exists, OuterRef, Q, Sum, Value
from django.db.models.functions import Replace, TruncDate, Upper
from django.utils import timezone

from apps.core.models import UsageEvent
from apps.courses.models import Course

from .groups import week_start
from .models import Quiz, QuizAttempt

#: Points per correct answer on the first attempt of a quiz.
QUIZ_CORRECT_POINTS = 10
#: Points per flashcard review, and how many reviews a day can earn them.
CARD_POINTS = 1
CARD_DAILY_CAP = 200
#: A finished viva is worth half its score (0-100), at most this much.
VIVA_MAX_POINTS = 50
#: How many students a board lists.
TOP_ENTRIES = 50
CACHE_SECONDS = 60

PERIODS = ("week", "month", "all")
SCOPES = ("overall", "course")

#: Characters ignored when course codes are compared.
_CODE_NOISE = (" ", "-", ".", "_")
_CODE_NOISE_RE = re.compile(r"[ \-._]")
#: Key of a course whose code is nothing but noise: only that course (and its class).
_ID_KEY = "ID-"
_VERSION_KEY = "leaderboard:version"
#: Name prefixes that are not a first name ("Md. Rubayet Hasan" is listed as Rubayet).
_NAME_PREFIXES = frozenset(
    "md md. mohd mohd. mohammad mohammed muhammad muhammed mst mst. most most. mosammat mosammet "
    "mr mr. mrs mrs. ms ms. dr dr. sk sk. sheikh".split()
)


class LeaderboardError(Exception):
    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


def _now() -> datetime:
    return timezone.now()


# -- rules -------------------------------------------------------------------
def viva_points(score) -> int:
    """Half a viva's 0-100 score, rounded up, capped at ``VIVA_MAX_POINTS``."""
    if score is None:
        return 0
    return max(0, min(VIVA_MAX_POINTS, (int(score) + 1) // 2))


def normalise_code(code: str) -> str:
    """'cse-22.01 ' -> 'CSE2201' (the same rule as the database expression)."""
    return _CODE_NOISE_RE.sub("", code or "").upper()


def _code_key_expression():
    expression = Upper("code")
    for char in _CODE_NOISE:
        expression = Replace(expression, Value(char), Value(""))
    return expression


def period_start(period: str, now: datetime | None = None) -> datetime | None:
    """Start of the period in the site's time zone (None for all time)."""
    now = now or _now()
    if period == "week":
        return week_start(now)
    if period == "month":
        return timezone.localtime(now).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return None


def rules() -> dict:
    return {"quiz_correct": QUIZ_CORRECT_POINTS, "card": CARD_POINTS, "card_daily_cap": CARD_DAILY_CAP, "viva_max": VIVA_MAX_POINTS}


def _ranked_user_q() -> Q:
    """Rows of students who may appear on a board (follows ``user``)."""
    User = get_user_model()
    return Q(
        user__is_active=True,
        user__is_staff=False,
        user__is_superuser=False,
        user__role=User.Role.STUDENT,
        user__show_on_leaderboards=True,
    )


def leaderboard_name(user) -> str:
    """The first name only - never the surname, username or email ('' when the account has no name).

    Like the study groups' ``display_name``, but a leading prefix such as
    "Md." is skipped, and an account without a name stays anonymous instead
    of showing its username to the whole platform.
    """
    first = (user.first_name or "").strip()
    words = (first + " " + (user.last_name or "")).split() if first else (getattr(user, "full_name", "") or "").split()
    while len(words) > 1 and words[0].casefold() in _NAME_PREFIXES:
        words = words[1:]
    return words[0] if words else ""


def can_rank(user) -> bool:
    """Staff, admins and deactivated accounts never get a rank."""
    User = get_user_model()
    return bool(user.is_active and not user.is_staff and not user.is_superuser and user.role == User.Role.STUDENT)


# -- course picker -------------------------------------------------------------
def course_choices(viewer) -> list[dict]:
    """The viewer's courses (owned and joined), one entry per course key.

    Labelled with the viewer's own code and the title most students gave the
    course (a tie keeps the viewer's own title).
    """
    rows = list(
        Course.objects.filter(Q(owner=viewer) | Q(memberships__user=viewer))
        .annotate(lb_key=_code_key_expression())
        .order_by()
        .values("id", "code", "title", "owner_id", "lb_key")
        .distinct()
    )
    rows.sort(key=lambda r: (r["owner_id"] != viewer.pk, r["code"].casefold(), str(r["id"])))
    picked: dict[str, dict] = {}
    for row in rows:
        key = row["lb_key"] or f"{_ID_KEY}{row['id'].hex}"
        if key not in picked:
            picked[key] = {"key": key, "code": row["code"], "title": row["title"], "_own_titles": set()}
        picked[key]["_own_titles"].add(row["title"])

    code_keys = [k for k in picked if not k.startswith(_ID_KEY)]
    if code_keys:
        counts: dict[str, dict[str, int]] = defaultdict(dict)
        for row in (
            Course.objects.annotate(lb_key=_code_key_expression())
            .filter(lb_key__in=code_keys)
            .order_by()
            .values("lb_key", "title")
            .annotate(n=Count("id"))
        ):
            counts[row["lb_key"]][row["title"]] = row["n"]
        for key in code_keys:
            titles = counts.get(key) or {}
            own = picked[key]["_own_titles"]
            if titles:
                picked[key]["title"] = min(titles, key=lambda t: (-titles[t], t not in own, t.casefold()))
    choices = [{k: v for k, v in c.items() if not k.startswith("_")} for c in picked.values()]
    choices.sort(key=lambda c: (c["code"].casefold(), c["key"]))
    return choices


def _course_q(key: str | None) -> Q:
    if key is None:
        return Q()
    if key.startswith(_ID_KEY):
        return Q(course_id=key[len(_ID_KEY):])
    return Q(course_id__in=Course.objects.annotate(lb_key=_code_key_expression()).filter(lb_key=key).values("id"))


# -- aggregation -----------------------------------------------------------------
def _counted_attempts():
    """First attempts only: no earlier attempt of the same quiz, nor of a shared copy with the same title."""
    earlier = Q(completed_at__lt=OuterRef("completed_at")) | Q(completed_at=OuterRef("completed_at"), pk__lt=OuterRef("pk"))
    same_quiz = Q(quiz=OuterRef("quiz"))
    same_copy = Q(quiz__source=Quiz.Source.SHARED, quiz__source__exact=OuterRef("quiz__source"), quiz__title=OuterRef("quiz__title"))
    before = QuizAttempt.objects.filter(earlier, same_quiz | same_copy, user=OuterRef("user"))
    return QuizAttempt.objects.filter(~Exists(before))


def _blank() -> dict:
    return {"correct_answers": 0, "quizzes": 0, "cards": 0, "vivas": 0, "viva_points": 0}


def _totals(where: Q, since: datetime | None) -> dict:
    """{user_id: totals} for the rows matching ``where`` (3 queries)."""
    from apps.learner.models import VivaSession

    totals: dict = defaultdict(_blank)

    attempts = _counted_attempts().filter(where)
    if since:
        attempts = attempts.filter(completed_at__gte=since)
    for row in attempts.order_by().values("user_id").annotate(correct=Sum("correct_count"), n=Count("id")):
        totals[row["user_id"]]["correct_answers"] += row["correct"] or 0
        totals[row["user_id"]]["quizzes"] += row["n"]

    reviews = UsageEvent.objects.filter(where, event_type=UsageEvent.EventType.FLASHCARD_REVIEWED)
    if since:
        reviews = reviews.filter(created_at__gte=since)
    for row in reviews.annotate(day=TruncDate("created_at")).order_by().values("user_id", "day").annotate(n=Count("id")):
        totals[row["user_id"]]["cards"] += min(row["n"], CARD_DAILY_CAP)

    vivas = VivaSession.objects.filter(where, status=VivaSession.Status.FINISHED, score__isnull=False)
    if since:
        vivas = vivas.filter(finished_at__gte=since)
    for row in vivas.order_by().values("user_id", "score").annotate(n=Count("id")):
        totals[row["user_id"]]["vivas"] += row["n"]
        totals[row["user_id"]]["viva_points"] += viva_points(row["score"]) * row["n"]
    return totals


def points_of(total: dict) -> int:
    return total["correct_answers"] * QUIZ_CORRECT_POINTS + total["cards"] * CARD_POINTS + total["viva_points"]


def _row(total: dict) -> dict:
    return {
        "points": points_of(total),
        "correct_answers": total["correct_answers"],
        "quizzes": total["quizzes"],
        "cards": total["cards"],
        "vivas": total["vivas"],
    }


def _rank(negated_points: list[int], points: int) -> int:
    """Standard competition rank: 1 + how many have more points."""
    return bisect.bisect_left(negated_points, -points) + 1


# -- boards -----------------------------------------------------------------------
def invalidate() -> None:
    """Drop every cached board (e.g. when a student hides themselves)."""
    cache.set(_VERSION_KEY, time.time_ns(), None)


def _cache_key(scope: str, key: str | None, period: str, since: datetime | None) -> str:
    version = cache.get(_VERSION_KEY, 0)
    course = hashlib.sha1((key or "").encode("utf-8"), usedforsecurity=False).hexdigest()[:16]
    return f"leaderboard:{version}:{scope}:{course}:{period}:{since.isoformat() if since else 'all'}"


def board(scope: str, key: str | None, period: str, since: datetime | None) -> dict:
    """The ranked board (top entries + every listed student's points), cached."""
    cache_key = _cache_key(scope, key, period, since)
    cached = cache.get(cache_key)
    if cached is not None:
        return cached
    totals = _totals(_ranked_user_q() & _course_q(key), since)
    ranked = sorted(
        ((user_id, _row(total)) for user_id, total in totals.items() if points_of(total) > 0),
        key=lambda item: (-item[1]["points"], str(item[0])),
    )
    negated = [-row["points"] for _, row in ranked]
    top = ranked[:TOP_ENTRIES]
    names = {}
    if top:
        User = get_user_model()
        users = User.objects.filter(pk__in=[user_id for user_id, _ in top]).only("id", "first_name", "last_name", "full_name")
        names = {user.pk: leaderboard_name(user) for user in users}
    entries = [
        {"user_id": str(user_id), "rank": _rank(negated, row["points"]), "name": names.get(user_id, ""), **row}
        for user_id, row in top
    ]
    entries.sort(key=lambda e: (e["rank"], e["name"].casefold(), e["user_id"]))
    result = {"entries": entries, "negated_points": negated, "participants": len(ranked)}
    cache.set(cache_key, result, CACHE_SECONDS)
    return result


def _viewer_row(viewer, key: str | None, since: datetime | None, ranked: dict) -> dict | None:
    if not can_rank(viewer):
        return None
    hidden = not viewer.show_on_leaderboards
    if not hidden:
        for entry in ranked["entries"]:
            if entry["user_id"] == str(viewer.pk):
                return {**_public(entry, viewer), "hidden": False}
    total = _totals(Q(user_id=viewer.pk) & _course_q(key), since).get(viewer.pk) or _blank()
    row = _row(total)
    rank = _rank(ranked["negated_points"], row["points"]) if row["points"] > 0 else None
    return {"rank": rank, "name": leaderboard_name(viewer), **row, "is_me": True, "hidden": hidden}


def _public(entry: dict, viewer) -> dict:
    out = {k: v for k, v in entry.items() if k != "user_id"}
    out["is_me"] = entry["user_id"] == str(viewer.pk)
    return out


def leaderboard_for(viewer, scope: str = "overall", period: str = "week", course: str | None = None) -> dict:
    """What GET /api/leaderboard/ answers (see the module docstring)."""
    scope = (scope or "overall").strip().lower()
    period = (period or "week").strip().lower()
    if scope not in SCOPES:
        raise LeaderboardError("invalid_scope", "Choose the overall or a course leaderboard.")
    if period not in PERIODS:
        raise LeaderboardError("invalid_period", "Choose this week, this month or all time.")
    choices = course_choices(viewer)
    since = period_start(period)
    payload = {
        "scope": scope,
        "period": period,
        "since": since,
        "course": None,
        "entries": [],
        "me": None,
        "participants": 0,
        "courses": choices,
        "rules": rules(),
    }
    key = None
    if scope == "course":
        wanted = (course or "").strip()
        if not wanted and not choices:  # no course yet: nothing to rank on
            if can_rank(viewer):
                payload["me"] = {"rank": None, "name": leaderboard_name(viewer), **_row(_blank()), "is_me": True,
                                 "hidden": not viewer.show_on_leaderboards}
            return payload
        picked = next((c for c in choices if c["key"].upper() == wanted.upper()), None) if wanted else choices[0]
        if picked is None:
            raise LeaderboardError("course_not_found", "You are not studying a course with that code.", status=404)
        payload["course"] = picked
        key = picked["key"]
    ranked = board(scope, key, period, since)
    payload["entries"] = [_public(entry, viewer) for entry in ranked["entries"]]
    payload["participants"] = ranked["participants"]
    payload["me"] = _viewer_row(viewer, key, since, ranked)
    return payload
