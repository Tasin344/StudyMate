"""Cache invalidation hooks.

``navigation_courses`` and the dashboard home view cache their results for
a short TTL.  These receivers drop the cached entries whenever a model that
feeds them changes, so a student never sees stale counts or stale summaries
after creating, editing or deleting material.
"""

from __future__ import annotations

from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from apps.core.navigation import invalidate_navigation_courses

_NAVIGATION_MODELS = ("Course", "Document", "GeneratedArtifact", "StudyNote")


def _user_id(instance) -> object | None:
    """Best-effort extraction of the owning user's id from a model instance."""
    # A ``User`` instance owns its own cached dashboard/navigation data.
    if type(instance).__name__ == "User":
        return getattr(instance, "pk", None)
    for attr in ("owner_id", "user_id"):
        value = getattr(instance, attr, None)
        if value is not None:
            return value
    # Messages belong to a session, which belongs to a user. Avoid a DB
    # query on every save when the session is already loaded: only use an
    # already-loaded session instance.  When it is not cached, resolve the
    # owner with a single indexed lookup on session_id instead of skipping
    # invalidation entirely.
    # Messages belong to a session, which belongs to a user. Avoid a DB
    # query on every save when the session is already loaded: only use an
    # already-loaded session instance.  When it is not cached, resolve the
    # owner with a single indexed lookup on session_id instead of skipping
    # invalidation entirely.
    state = getattr(instance, "_state", None)
    fields_cache = getattr(state, "fields_cache", {}) if state is not None else {}
    # A previously resolved user id is cached on the instance so repeated
    # saves of the same Message never re-query.
    if getattr(instance, "_invalidation_user_id_resolved", False):
        return getattr(instance, "_invalidation_user_id", None)
    session = fields_cache.get("session")
    if session is None:
        session = instance.__dict__.get("session")
    if session is not None:
        uid = getattr(session, "user_id", None)
        instance._invalidation_user_id = uid
        instance._invalidation_user_id_resolved = True
        return uid
    if type(instance).__name__ == "Message":
        session_id = getattr(instance, "session_id", None)
        if session_id is not None:
            try:
                from apps.chat.models import ChatSession

                uid = ChatSession.objects.filter(pk=session_id).values_list(
                    "user_id", flat=True
                ).first()
            except Exception:  # noqa: BLE001
                uid = None
            instance._invalidation_user_id = uid
            instance._invalidation_user_id_resolved = True
            return uid
    return None


def _invalidate(instance, *, navigation: bool = False) -> None:
    uid = _user_id(instance)
    if uid is None:
        return
    try:
        from apps.dashboard.views import invalidate_dashboard

        invalidate_dashboard(uid)
    except Exception:  # noqa: BLE001
        pass
    if navigation:
        try:
            invalidate_navigation_courses(uid)
        except Exception:  # noqa: BLE001
            pass


def _invalidate_caches(sender, instance, **kwargs) -> None:
    # Only models that actually feed the cached views trigger work; this
    # keeps the receivers cheap for unrelated tables.
    model_name = getattr(sender, "__name__", "")
    if model_name in {"Course", "Document", "GeneratedArtifact", "StudyNote"}:
        _invalidate(instance, navigation=True)
        return
    if model_name in {
        "Quiz",
        "QuizAttempt",
        "ChatSession",
        "Message",
        "Flashcard",
        "Deadline",
        "Assignment",
        "GeneratedArtifact",
    }:
        _invalidate(instance, navigation=False)
        return
    if model_name == "User":
        _invalidate(instance, navigation=True)


# Register the receiver for an explicit set of models so it does not run for
# every table in the project.
from django.apps import apps as _apps

_CACHE_INVALIDATION_MODELS = (
    ("courses", "Course"),
    ("documents", "Document"),
    ("ai_engine", "GeneratedArtifact"),
    ("planner", "StudyNote"),
    ("accounts", "User"),
    ("quizzes", "Quiz"),
    ("quizzes", "QuizAttempt"),
    ("chat", "ChatSession"),
    ("chat", "Message"),
    ("quizzes", "Flashcard"),
    ("planner", "Deadline"),
    ("planner", "Assignment"),
)

for _app_label, _model_name in _CACHE_INVALIDATION_MODELS:
    try:
        _model = _apps.get_model(_app_label, _model_name)
    except LookupError:  # noqa: BLE001
        continue
    post_save.connect(
        _invalidate_caches, sender=_model,
        dispatch_uid=f"cache_invalidate_save_{_app_label}_{_model_name}",
    )
    post_delete.connect(
        _invalidate_caches, sender=_model,
        dispatch_uid=f"cache_invalidate_delete_{_app_label}_{_model_name}",
    )
