"""Tests of the retention command ``purge_inactive_data`` (frozen time)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone as dt_timezone
from io import StringIO
from unittest import mock

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.management import call_command
from django.test import TestCase, override_settings

from apps.api.models import ApiToken
from apps.chat.models import ChatSession, Message
from apps.core.models import UsageEvent
from apps.courses.models import Course

from .services import EMAIL_VERIFIED_EVENT

User = get_user_model()

NOW = datetime(2027, 6, 1, 12, 0, tzinfo=dt_timezone.utc)


def days_ago(days, now=NOW):
    return now - timedelta(days=days)


@override_settings(
    RETENTION_UNVERIFIED_DAYS=30,
    RETENTION_INACTIVE_DAYS=730,
    RETENTION_WARNING_DAYS=30,
    RETENTION_CHAT_DAYS=0,
    SITE_URL="https://study.example.org",
)
class PurgeInactiveDataTests(TestCase):
    def make_user(self, name, joined_days, *, verified=True, last_login_days=None,
                  active_days=None, **extra):
        user = User.objects.create_user(username=name, email=f"{name}@test.com",
                                        password="StrongPass123!", **extra)
        if verified:
            UsageEvent.objects.create(user=user, event_type=EMAIL_VERIFIED_EVENT)
        User.objects.filter(pk=user.pk).update(
            date_joined=days_ago(joined_days),
            last_login=days_ago(last_login_days) if last_login_days is not None else None,
            last_active_date=days_ago(active_days).date() if active_days is not None else None,
        )
        return user

    def run_command(self, *args, now=NOW):
        out = StringIO()
        with mock.patch("django.utils.timezone.now", return_value=now):
            call_command("purge_inactive_data", *args, stdout=out)
        return out.getvalue()

    def exists(self, user):
        return User.objects.filter(pk=user.pk).exists()

    # -- unverified accounts ---------------------------------------------
    def test_the_default_is_a_dry_run(self):
        stale = self.make_user("stale", 31, verified=False)
        output = self.run_command()
        self.assertIn("DRY RUN", output)
        self.assertIn("never-verified accounts unused for 30 days: 1", output)
        self.assertTrue(self.exists(stale))
        self.assertEqual(len(mail.outbox), 0)

    def test_old_unused_unverified_accounts_are_deleted(self):
        stale = self.make_user("stale", 31, verified=False, last_login_days=31)
        Course.objects.create(owner=stale, code="X", title="x")
        young = self.make_user("young", 29, verified=False)
        verified = self.make_user("verified", 400, last_login_days=300)
        in_use = self.make_user("inuse", 60, verified=False, active_days=2)

        output = self.run_command("--apply")
        self.assertIn("Deleted never-verified accounts unused for 30 days: 1", output)
        self.assertFalse(self.exists(stale))
        self.assertFalse(Course.objects.filter(code="X").exists())
        for kept in (young, verified, in_use):
            self.assertTrue(self.exists(kept), kept.username)

    def test_staff_and_superusers_are_never_touched(self):
        staff = self.make_user("staff", 2000, verified=False, is_staff=True)
        root = self.make_user("root", 2000, verified=False, is_superuser=True)
        self.run_command("--apply")
        self.run_command("--apply", now=NOW + timedelta(days=60))
        self.assertTrue(self.exists(staff))
        self.assertTrue(self.exists(root))
        self.assertEqual(len(mail.outbox), 0)

    # -- inactive accounts -----------------------------------------------
    def test_inactive_accounts_are_warned_then_deleted_thirty_days_later(self):
        idle = self.make_user("idle", 1000, last_login_days=705)
        recent = self.make_user("recent", 1000, last_login_days=600)

        output = self.run_command("--apply")
        self.assertIn("Warned accounts inactive for 700 days: 1", output)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["idle@test.com"])
        self.assertIn("https://study.example.org/#/login", mail.outbox[0].body)
        idle.refresh_from_db()
        self.assertEqual(idle.inactivity_warning_sent_at, NOW)

        # The next day: no second mail, nothing deleted yet.
        self.run_command("--apply", now=NOW + timedelta(days=1))
        self.assertEqual(len(mail.outbox), 1)
        self.assertTrue(self.exists(idle))

        # 730 days of inactivity, and the warning is 30 days old.
        output = self.run_command("--apply", now=NOW + timedelta(days=30))
        self.assertIn("Deleted accounts inactive for 730 days", output)
        self.assertFalse(self.exists(idle))
        self.assertTrue(self.exists(recent))

    def test_no_deletion_without_a_warning_thirty_days_before(self):
        # Inactive far beyond the limit, but never warned (the job did not run).
        idle = self.make_user("ancient", 3000, last_login_days=2000)
        self.run_command("--apply")
        self.assertTrue(self.exists(idle))
        self.assertEqual(len(mail.outbox), 1)
        self.run_command("--apply", now=NOW + timedelta(days=29))
        self.assertTrue(self.exists(idle))
        self.run_command("--apply", now=NOW + timedelta(days=30))
        self.assertFalse(self.exists(idle))

    def test_activity_after_the_warning_cancels_the_deletion(self):
        idle = self.make_user("comeback", 1000, last_login_days=705)
        self.run_command("--apply")
        User.objects.filter(pk=idle.pk).update(last_login=NOW + timedelta(days=5))
        self.run_command("--apply", now=NOW + timedelta(days=40))
        self.assertTrue(self.exists(idle))

    def test_api_token_use_counts_as_activity(self):
        idle = self.make_user("tokenuser", 1000, last_login_days=900)
        token, _key = ApiToken.issue(idle)
        ApiToken.objects.filter(pk=token.pk).update(last_used_at=days_ago(10))
        self.run_command("--apply")
        self.assertEqual(len(mail.outbox), 0)

    def test_a_failed_warning_is_retried_and_blocks_deletion(self):
        idle = self.make_user("unreachable", 3000, last_login_days=2000)
        with mock.patch("apps.accounts.retention.send_mail", side_effect=OSError("smtp down")):
            output = self.run_command("--apply")
        self.assertIn("could not be sent", output)
        idle.refresh_from_db()
        self.assertIsNone(idle.inactivity_warning_sent_at)
        self.run_command("--apply", now=NOW + timedelta(days=40))
        self.assertTrue(self.exists(idle))
        self.assertEqual(len(mail.outbox), 1)

    def test_the_dry_run_neither_mails_nor_marks(self):
        idle = self.make_user("idle2", 1000, last_login_days=705)
        output = self.run_command()
        self.assertIn("Would warn accounts inactive for 700 days: 1", output)
        idle.refresh_from_db()
        self.assertIsNone(idle.inactivity_warning_sent_at)
        self.assertEqual(len(mail.outbox), 0)

    # -- chats -----------------------------------------------------------
    def make_chat(self):
        user = self.make_user("chatter", 100, last_login_days=1)
        course = Course.objects.create(owner=user, code="C", title="c")
        old_session = ChatSession.objects.create(user=user, course=course)
        mixed = ChatSession.objects.create(user=user, course=course)
        old = Message.objects.create(session=old_session, role="user", content="old")
        old2 = Message.objects.create(session=mixed, role="user", content="old2")
        new = Message.objects.create(session=mixed, role="user", content="new")
        Message.objects.filter(pk__in=[old.pk, old2.pk]).update(created_at=days_ago(100))
        Message.objects.filter(pk=new.pk).update(created_at=days_ago(5))
        ChatSession.objects.filter(pk=old_session.pk).update(updated_at=days_ago(100))
        ChatSession.objects.filter(pk=mixed.pk).update(updated_at=days_ago(5))
        return old_session, mixed, old, old2, new

    def test_chats_are_kept_when_the_chat_purge_is_off(self):
        self.make_chat()
        output = self.run_command("--apply")
        self.assertIn("Chat purge: off", output)
        self.assertEqual(Message.objects.count(), 3)

    @override_settings(RETENTION_CHAT_DAYS=90)
    def test_old_chat_messages_are_purged_when_configured(self):
        old_session, mixed, old, old2, new = self.make_chat()
        dry = self.run_command()
        self.assertIn("Would delete chat messages older than 90 days: 2", dry)
        self.assertEqual(Message.objects.count(), 3)

        self.run_command("--apply")
        self.assertEqual(list(Message.objects.values_list("pk", flat=True)), [new.pk])
        self.assertFalse(ChatSession.objects.filter(pk=old_session.pk).exists())
        self.assertTrue(ChatSession.objects.filter(pk=mixed.pk).exists())
