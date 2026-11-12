"""Open planner items (deadlines, assignments, personal tasks) by due date."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from apps.planner.models import Assignment, Deadline


@dataclass(frozen=True)
class OpenItem:
    source: str  # "deadline" | "assignment" | "task" (part of the dedupe key)
    pk: object
    user: object
    title: str
    due_at: datetime
    course: str  # course code, may be empty
    label: str  # "Exam", "Assignment", "Task", ...


def _personal_task_model():
    # Shipped by the planner area; reminders work without it.
    try:
        from apps.planner.models import PersonalTask
    except ImportError:
        return None
    return PersonalTask


def open_items(due_after: datetime, due_until: datetime, user_ids=None) -> list[OpenItem]:
    """Unfinished items of active users due in ``(due_after, due_until]``."""
    window = {"due_at__gt": due_after, "due_at__lte": due_until, "user__is_active": True}
    if user_ids is not None:
        window["user_id__in"] = list(user_ids)
    items: list[OpenItem] = []

    for d in Deadline.objects.filter(completed=False, **window).select_related("user", "course"):
        items.append(OpenItem("deadline", d.pk, d.user, d.title, d.due_at,
                              d.course.code if d.course else "", d.get_kind_display()))

    open_statuses = [Assignment.Status.TODO, Assignment.Status.IN_PROGRESS]
    for a in Assignment.objects.filter(status__in=open_statuses, **window).select_related("user", "course"):
        items.append(OpenItem("assignment", a.pk, a.user, a.title, a.due_at,
                              a.course.code if a.course else "", "Assignment"))

    PersonalTask = _personal_task_model()
    if PersonalTask is not None:
        tasks = PersonalTask.objects.filter(**window).exclude(status="done").select_related("user", "course")
        for t in tasks:
            items.append(OpenItem("task", t.pk, t.user, t.title, t.due_at,
                                  t.course.code if t.course else "", "Task"))

    items.sort(key=lambda item: item.due_at)
    return items
