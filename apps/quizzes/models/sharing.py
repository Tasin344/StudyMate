"""Share links and study groups: sharing a deck or quiz with other students."""

from __future__ import annotations

import secrets
import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone


def new_share_token() -> str:
    """128 random bits, URL safe (22 characters)."""
    return secrets.token_urlsafe(16)


def new_invite_code() -> str:
    """Short, readable group invite code (no 0/O/1/I), about 41 bits."""
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return "".join(secrets.choice(alphabet) for _ in range(8))


class ShareKind(models.TextChoices):
    DECK = "deck", "Flashcard deck"
    QUIZ = "quiz", "Quiz"


class ShareLink(models.Model):
    """A link that lets anyone preview a deck or quiz and import a copy of it."""

    Kind = ShareKind

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="share_links")
    kind = models.CharField(max_length=10, choices=ShareKind.choices)
    object_id = models.UUIDField(help_text="Id of the shared deck or quiz.")
    token = models.CharField(max_length=64, unique=True, default=new_share_token, editable=False)
    import_count = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["owner", "kind", "object_id"])]

    def __str__(self) -> str:
        return f"{self.get_kind_display()} share by {self.owner}"

    @property
    def is_active(self) -> bool:
        if self.revoked_at is not None:
            return False
        return self.expires_at is None or self.expires_at > timezone.now()

    @classmethod
    def active(cls):
        now = timezone.now()
        return cls.objects.filter(revoked_at__isnull=True).filter(
            models.Q(expires_at__isnull=True) | models.Q(expires_at__gt=now)
        )


def hand_over_group(collector, field, sub_objs, using):
    """``on_delete`` of ``StudyGroup.owner``: a deleted owner's group passes to its
    longest-standing other member; a group nobody else is in is deleted."""
    orphaned = []
    for group in sub_objs:
        successor = (
            StudyGroupMembership.objects.using(using)
            .filter(group=group)
            .exclude(user_id=group.owner_id)
            .select_related("user")
            .order_by("joined_at", "pk")
            .first()
        )
        if successor is None:
            orphaned.append(group)
            continue
        StudyGroupMembership.objects.using(using).filter(pk=successor.pk).update(role=StudyGroupMembership.Role.OWNER)
        collector.add_field_update(field, successor.user, [group])
    if orphaned:
        models.CASCADE(collector, field, orphaned, using)


class StudyGroup(models.Model):
    """A small group of students who share decks and quizzes and compare progress."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=80)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=hand_over_group, related_name="owned_study_groups")
    invite_code = models.CharField(max_length=16, unique=True, default=new_invite_code)
    members = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        through="StudyGroupMembership",
        related_name="study_groups",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return self.name


class StudyGroupMembership(models.Model):
    class Role(models.TextChoices):
        OWNER = "owner", "Owner"
        MEMBER = "member", "Member"

    group = models.ForeignKey(StudyGroup, on_delete=models.CASCADE, related_name="memberships")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="study_group_memberships")
    role = models.CharField(max_length=10, choices=Role.choices, default=Role.MEMBER)
    joined_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["joined_at"]
        constraints = [models.UniqueConstraint(fields=["group", "user"], name="quizzes_group_member_unique")]

    def __str__(self) -> str:
        return f"{self.user} in {self.group}"


class GroupShare(models.Model):
    """A deck or quiz shared into a study group (through a share link)."""

    group = models.ForeignKey(StudyGroup, on_delete=models.CASCADE, related_name="shares")
    share = models.ForeignKey(ShareLink, on_delete=models.CASCADE, related_name="group_shares")
    shared_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="group_shares")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(fields=["group", "share"], name="quizzes_group_share_unique")]

    def __str__(self) -> str:
        return f"{self.share} in {self.group}"
