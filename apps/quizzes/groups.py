"""Study groups: membership rules and the weekly leaderboard."""

from __future__ import annotations

from datetime import datetime, timedelta

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Count, Q
from django.utils import timezone

from apps.core.models import UsageEvent

from .models import QuizAttempt, StudyGroup, StudyGroupMembership
from .models.sharing import new_invite_code

#: Leaderboard points: a completed quiz is worth this many reviewed cards.
QUIZ_POINTS = 10


class GroupError(Exception):
    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


def display_name(user) -> str:
    """First name, else username: what other members see (never the email).

    The app keeps the name people give in ``full_name``; its first word is
    the first name when Django's ``first_name`` is empty.
    """
    first = (user.first_name or "").strip() or given_name(user)
    return first or user.get_username()


def given_name(user) -> str:
    """The first word of the account's ``full_name`` ('' when unset)."""
    words = (getattr(user, "full_name", "") or "").split()
    return words[0] if words else ""


def _check_group_quota(user) -> None:
    if StudyGroupMembership.objects.filter(user=user).count() >= settings.STUDY_GROUPS_PER_USER:
        raise GroupError("too_many_groups", f"You can be in at most {settings.STUDY_GROUPS_PER_USER} study groups.")


def create_group(owner, name: str) -> StudyGroup:
    _check_group_quota(owner)
    for _ in range(5):
        try:
            with transaction.atomic():
                group = StudyGroup.objects.create(name=name, owner=owner)
                StudyGroupMembership.objects.create(group=group, user=owner, role=StudyGroupMembership.Role.OWNER)
                return group
        except IntegrityError:  # invite code collision: try another
            continue
    raise GroupError("try_again", "Could not create the group. Please try again.", status=503)


def join_group(user, code: str) -> StudyGroup:
    code = (code or "").strip().upper()
    group = StudyGroup.objects.filter(invite_code=code).first() if code else None
    if group is None:
        raise GroupError("not_found", "No group has that invite code.", status=404)
    if StudyGroupMembership.objects.filter(group=group, user=user).exists():
        return group
    _check_group_quota(user)
    with transaction.atomic():
        locked = StudyGroup.objects.select_for_update().get(pk=group.pk)
        if locked.memberships.count() >= settings.STUDY_GROUP_MAX_MEMBERS:
            raise GroupError("group_full", "This group is full.")
        try:
            with transaction.atomic():
                StudyGroupMembership.objects.create(group=locked, user=user)
        except IntegrityError:
            pass  # joined concurrently
    return group


def leave_group(group: StudyGroup, user) -> None:
    """Leave; an owner hands the group to the longest-standing member, the last one deletes it."""
    with transaction.atomic():
        StudyGroupMembership.objects.filter(group=group, user=user).delete()
        if group.owner_id != user.pk:
            return
        successor = group.memberships.order_by("joined_at", "pk").first()
        if successor is None:
            group.delete()
            return
        successor.role = StudyGroupMembership.Role.OWNER
        successor.save(update_fields=["role"])
        group.owner_id = successor.user_id
        group.save(update_fields=["owner"])


def regenerate_code(group: StudyGroup) -> str:
    for _ in range(5):
        try:
            with transaction.atomic():
                group.invite_code = new_invite_code()
                group.save(update_fields=["invite_code"])
                return group.invite_code
        except IntegrityError:
            continue
    raise GroupError("try_again", "Could not make a new code. Please try again.", status=503)


def week_start(now: datetime | None = None) -> datetime:
    """Monday 00:00 of the current week, in the site's time zone."""
    local = timezone.localtime(now or timezone.now())
    return (local - timedelta(days=local.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)


def leaderboard(group: StudyGroup) -> dict:
    """Quizzes completed and cards reviewed by each member since Monday."""
    since = week_start()
    members = list(group.memberships.select_related("user"))
    user_ids = [m.user_id for m in members]
    quizzes = dict(
        QuizAttempt.objects.filter(user_id__in=user_ids, completed_at__gte=since)
        .order_by()
        .values_list("user_id")
        .annotate(n=Count("id"))
    )
    cards = dict(
        UsageEvent.objects.filter(
            Q(user_id__in=user_ids),
            event_type=UsageEvent.EventType.FLASHCARD_REVIEWED,
            created_at__gte=since,
        )
        .order_by()
        .values_list("user_id")
        .annotate(n=Count("id"))
    )
    rows = []
    for m in members:
        done, reviewed = quizzes.get(m.user_id, 0), cards.get(m.user_id, 0)
        rows.append(
            {
                "user_id": str(m.user_id),
                "name": display_name(m.user),
                "quizzes_completed": done,
                "cards_reviewed": reviewed,
                "points": done * QUIZ_POINTS + reviewed,
            }
        )
    rows.sort(key=lambda r: (-r["points"], r["name"].casefold()))
    rank, previous = 0, None
    for index, row in enumerate(rows, start=1):
        if row["points"] != previous:
            rank, previous = index, row["points"]
        row["rank"] = rank
    return {"week_start": since, "quiz_points": QUIZ_POINTS, "rows": rows}
