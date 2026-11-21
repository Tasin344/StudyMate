"""Who may open a course: the only place course access is decided (class mode).

A course has one owner. With sharing on (``Course.join_code``), classmates join
as members (``CourseMembership``). The contract - docs/superpowers/specs/2026-11-21-class-mode-design.md:

- members READ the course's material and USE it (tutor, quizzes, map, forecast, ...);
- everything anyone creates stays private to its creator (per-user queries keep
  filtering by the requesting user - opening a course never opens per-user rows);
- only the owner changes the course or its material;
- to a stranger a course does not exist (callers answer 404).
"""

from __future__ import annotations

import secrets

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q

from .models import Course, CourseMembership

#: No 0/O/1/I: codes are read aloud and copied from a board.
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
CODE_LENGTH = 8


class ClassError(Exception):
    """A class-mode action that cannot be done (``code`` for the API, ``status`` HTTP)."""

    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


def readable(user):
    """Courses ``user`` may open: owned, or joined while sharing is on."""
    if not (user and user.is_authenticated):
        return Course.objects.none()
    return Course.objects.filter(
        Q(owner=user) | Q(memberships__user=user, join_code__isnull=False)
    ).distinct()


def course_for(user, raw, *, edit: bool = False) -> Course | None:
    """The course with id ``raw`` if ``user`` may open it (``edit``: only its owner), else None."""
    try:
        pk = str(raw or "").strip()
        if not pk:
            return None
        if edit:
            return Course.objects.filter(pk=pk, owner=user).first()
        return readable(user).filter(pk=pk).first()
    except (ValueError, ValidationError):
        return None


def is_owner(user, course) -> bool:
    return bool(user and course is not None and course.owner_id == user.pk)


def is_member(user, course) -> bool:
    return bool(
        user and course is not None and course.join_code
        and CourseMembership.objects.filter(course=course, user=user).exists()
    )


def can_read(user, course) -> bool:
    """Owner, or a member of the course while it is shared."""
    return is_owner(user, course) or is_member(user, course)


def role(user, course) -> str | None:
    if is_owner(user, course):
        return "owner"
    if is_member(user, course):
        return "member"
    return None


def material_owner_id(user_id, course_id) -> str:
    """Whose material a search by ``user_id`` in ``course_id`` reads.

    The requester's own for their courses (and whenever access is not proven);
    the course owner's for a member of a shared course. Never widens otherwise.
    """
    user_id = str(user_id or "")
    if not course_id or not user_id:
        return user_id
    try:
        course = Course.objects.filter(pk=course_id).only("owner_id", "join_code").first()
    except (ValueError, ValidationError):
        return user_id
    if course is None or str(course.owner_id) == user_id or not course.join_code:
        return user_id
    if CourseMembership.objects.filter(course=course, user_id=user_id).exists():
        return str(course.owner_id)
    return user_id


# -- sharing (owner) -----------------------------------------------------------
def new_code() -> str:
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))


def share(course) -> str:
    """Turn sharing on, or give the course a new code (the old one stops working); members stay."""
    for _ in range(5):
        try:
            with transaction.atomic():
                course.join_code = new_code()
                course.save(update_fields=["join_code", "updated_at"])
                return course.join_code
        except IntegrityError:
            continue
    raise ClassError("try_again", "Could not make a code. Please try again.", status=503)


def stop_sharing(course) -> int:
    """Remove the code and every member; returns how many members were removed."""
    with transaction.atomic():
        removed, _ = CourseMembership.objects.filter(course=course).delete()
        course.join_code = None
        course.save(update_fields=["join_code", "updated_at"])
    return removed


def remove_member(course, user_id) -> bool:
    removed, _ = CourseMembership.objects.filter(course=course, user_id=user_id).delete()
    return bool(removed)


# -- joining (classmates) ------------------------------------------------------------
def join(user, code: str) -> Course:
    code = "".join((code or "").split()).upper().replace("-", "")
    course = Course.objects.filter(join_code=code).select_related("owner").first() if len(code) == CODE_LENGTH else None
    if course is None:
        raise ClassError("not_found", "No class has that code. Check it with whoever shared it.", status=404)
    if course.owner_id == user.pk:
        raise ClassError("own_course", "This is your own course: it is already in your list.")
    if CourseMembership.objects.filter(course=course, user=user).exists():
        return course
    with transaction.atomic():
        locked = Course.objects.select_for_update().get(pk=course.pk)
        if locked.memberships.count() >= int(getattr(settings, "CLASS_MAX_MEMBERS", 200)):
            raise ClassError("class_full", "This class is full.")
        try:
            with transaction.atomic():
                CourseMembership.objects.create(course=locked, user=user)
        except IntegrityError:
            pass  # joined twice at once
    return course


def leave(user, course) -> bool:
    removed, _ = CourseMembership.objects.filter(course=course, user=user).delete()
    return bool(removed)
