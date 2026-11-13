"""Share links: create, preview and import copies of decks and quizzes."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import F
from django.utils import timezone

from .groups import given_name
from .models import Flashcard, FlashcardDeck, Question, Quiz, ShareLink

PREVIEW_TOPICS = 8
PREVIEW_SAMPLE = 3
SAMPLE_CHARS = 160


class ShareError(Exception):
    """A share request that cannot be served; ``code`` is the API error code."""

    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


def _model(kind: str):
    return FlashcardDeck if kind == ShareLink.Kind.DECK else Quiz


def owned_target(user, kind: str, object_id):
    """The user's own deck or quiz with this id, or ``None``."""
    return _model(kind).objects.filter(pk=object_id, user=user).first()


def target_of(link: ShareLink):
    """The shared deck or quiz (``None`` once its owner deleted it)."""
    return _model(link.kind).objects.filter(pk=link.object_id, user_id=link.owner_id).first()


def get_or_create_share(owner, kind: str, target, expires_in_days: int | None = None) -> tuple[ShareLink, bool]:
    """The owner's active link for ``target``; a new one if there is none."""
    existing = ShareLink.active().filter(owner=owner, kind=kind, object_id=target.pk).first()
    if existing is not None:
        return existing, False
    days = expires_in_days if expires_in_days is not None else settings.SHARE_LINK_DEFAULT_DAYS
    expires_at = timezone.now() + timedelta(days=days) if days else None
    return ShareLink.objects.create(owner=owner, kind=kind, object_id=target.pk, expires_at=expires_at), True


def active_share(token: str) -> ShareLink:
    """The active link with this token, or ``ShareError`` (404) when revoked, expired or unknown."""
    link = ShareLink.active().select_related("owner").filter(token=token).first() if token else None
    if link is None or target_of(link) is None:
        raise ShareError("not_found", "This share link is no longer available.", status=404)
    return link


def _items(kind: str, target):
    return target.cards.all() if kind == ShareLink.Kind.DECK else target.questions.all()


def owner_first_name(user) -> str:
    first = (user.first_name or "").strip().split()
    return first[0] if first else (given_name(user) or "A classmate")


def preview(link: ShareLink) -> dict:
    """What anyone with the link may see: no answers, no owner details beyond a first name."""
    target = target_of(link)
    items = list(_items(link.kind, target))
    if link.kind == ShareLink.Kind.QUIZ:
        topics = list(target.topic_tags or []) or [q.topic for q in items]
        sample = [q.text for q in items[:PREVIEW_SAMPLE]]
    else:
        topics = [c.topic for c in items]
        sample = [c.front for c in items[:PREVIEW_SAMPLE]]
    topics = [t for t in dict.fromkeys(str(t).strip() for t in topics) if t][:PREVIEW_TOPICS]
    return {
        "token": link.token,
        "kind": link.kind,
        "kind_display": link.get_kind_display(),
        "title": target.title,
        "description": target.description,
        "item_count": len(items),
        "owner_name": owner_first_name(link.owner),
        "topics": topics,
        "sample": [s if len(s) <= SAMPLE_CHARS else s[: SAMPLE_CHARS - 1] + "…" for s in sample],
        "difficulty": getattr(target, "difficulty", None),
        "import_count": link.import_count,
        "created_at": link.created_at,
        "expires_at": link.expires_at,
    }


@dataclass(frozen=True)
class ImportResult:
    kind: str
    object: object
    item_count: int


def import_share(link: ShareLink, user, course) -> ImportResult:
    """Copy the shared deck or quiz into ``course`` (the importer's own course).

    Cards start with a fresh schedule; questions keep their answer keys.
    Links to the sharer's documents are dropped (the importer cannot open them).
    """
    target = target_of(link)
    if target is None:
        raise ShareError("not_found", "This share link is no longer available.", status=404)
    items = list(_items(link.kind, target))
    limit = settings.SHARE_IMPORT_MAX_ITEMS
    if len(items) > limit:
        raise ShareError("too_large", f"This {link.get_kind_display().lower()} is too large to import (more than {limit} items).")

    with transaction.atomic():
        if link.kind == ShareLink.Kind.DECK:
            copy = FlashcardDeck.objects.create(
                user=user, course=course, title=target.title, description=target.description
            )
            now = timezone.now()
            Flashcard.objects.bulk_create(
                [
                    Flashcard(deck=copy, user=user, front=c.front, back=c.back, topic=c.topic, next_review_at=now)
                    for c in items
                ]
            )
        else:
            copy = Quiz.objects.create(
                user=user,
                course=course,
                title=target.title,
                description=target.description,
                difficulty=target.difficulty,
                source=Quiz.Source.SHARED,
                time_limit_seconds=target.time_limit_seconds,
                topic_tags=list(target.topic_tags or []),
            )
            Question.objects.bulk_create(
                [
                    Question(
                        quiz=copy,
                        question_type=q.question_type,
                        text=q.text,
                        options=q.options,
                        correct_index=q.correct_index,
                        answer_text=q.answer_text,
                        rubric=q.rubric,
                        explanation=q.explanation,
                        topic=q.topic,
                        points=q.points,
                        order=order,
                    )
                    for order, q in enumerate(items)
                ]
            )
        ShareLink.objects.filter(pk=link.pk).update(import_count=F("import_count") + 1)
    return ImportResult(kind=link.kind, object=copy, item_count=len(items))
