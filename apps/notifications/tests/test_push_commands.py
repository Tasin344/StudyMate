"""Web push (pywebpush mocked) and the management commands."""

from __future__ import annotations

import json
import os
import tempfile
from datetime import timedelta
from io import StringIO
from unittest import mock

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from py_vapid import Vapid02
from pywebpush import WebPushException

from apps.notifications.delivery import create_notification
from apps.notifications.management.commands.generate_vapid_keys import generate_keypair
from apps.notifications.models import Notification, NotificationPreference, PushSubscription
from apps.planner.models import Deadline

from .helpers import make_user, utc

VAPID = {"VAPID_PUBLIC_KEY": "BPublicKey", "VAPID_PRIVATE_KEY": "private", "VAPID_SUBJECT": "mailto:ops@example.com"}


def gone(status):
    response = mock.Mock(status_code=status)
    return WebPushException("push failed", response=response)


@override_settings(**VAPID, NOTIFICATIONS_PUSH_MAX_FAILURES=3)
class PushDeliveryTests(TestCase):
    def setUp(self):
        self.user = make_user()
        self.sub = PushSubscription.objects.create(
            user=self.user, endpoint="https://push.example.com/device-1", p256dh="p256", auth="auth"
        )

    def notify(self, **extra):
        return create_notification(
            self.user, kind="deadline", title="Essay is due in 50 minutes", body="Assignment · due 12:50",
            url="#/planner", dedupe_key=extra.pop("key", "deadline:x:1h"), data={"window": "1h"},
            expires_at=extra.pop("expires_at", None), **extra
        )

    @mock.patch("apps.notifications.push.webpush")
    def test_sends_payload_with_ttl_and_urgency(self, webpush):
        now = utc(2026, 11, 12, 6, 0)
        note = self.notify(expires_at=now + timedelta(minutes=50), now=now)
        webpush.assert_called_once()
        kwargs = webpush.call_args.kwargs
        self.assertEqual(kwargs["subscription_info"], {
            "endpoint": "https://push.example.com/device-1", "keys": {"p256dh": "p256", "auth": "auth"},
        })
        payload = json.loads(kwargs["data"])
        self.assertEqual(payload["title"], "Essay is due in 50 minutes")
        self.assertEqual(payload["url"], "/#/planner")
        self.assertEqual(payload["tag"], "deadline:x:1h")
        self.assertEqual(kwargs["ttl"], 50 * 60)
        self.assertEqual(kwargs["headers"], {"Urgency": "high"})
        self.assertEqual(kwargs["vapid_private_key"], "private")
        self.assertEqual(kwargs["vapid_claims"], {"sub": "mailto:ops@example.com"})
        note.refresh_from_db()
        self.assertEqual(note.push_status, "sent")
        self.sub.refresh_from_db()
        self.assertIsNotNone(self.sub.last_success_at)

    @mock.patch("apps.notifications.push.webpush", side_effect=gone(410))
    def test_410_removes_the_subscription(self, webpush):
        note = self.notify()
        self.assertFalse(PushSubscription.objects.exists())
        note.refresh_from_db()
        self.assertEqual(note.push_status, "skipped")

    @mock.patch("apps.notifications.push.webpush", side_effect=gone(404))
    def test_404_removes_the_subscription(self, webpush):
        self.notify()
        self.assertFalse(PushSubscription.objects.exists())

    @mock.patch("apps.notifications.push.webpush", side_effect=gone(500))
    def test_other_errors_are_counted_then_dropped(self, webpush):
        note = self.notify(key="a")
        note.refresh_from_db()
        self.assertEqual(note.push_status, "failed")
        self.sub.refresh_from_db()
        self.assertEqual(self.sub.failure_count, 1)
        self.notify(key="b")
        self.notify(key="c")
        self.assertFalse(PushSubscription.objects.exists())

    @mock.patch("apps.notifications.push.webpush")
    def test_success_resets_failures(self, webpush):
        PushSubscription.objects.filter(pk=self.sub.pk).update(failure_count=2)
        self.notify()
        self.sub.refresh_from_db()
        self.assertEqual(self.sub.failure_count, 0)

    @mock.patch("apps.notifications.push.webpush")
    def test_preference_off(self, webpush):
        NotificationPreference.objects.create(user=self.user, push_deadline_reminders=False)
        note = self.notify()
        webpush.assert_not_called()
        self.assertEqual(note.push_status, "none")

    @override_settings(VAPID_PUBLIC_KEY="", VAPID_PRIVATE_KEY="")
    @mock.patch("apps.notifications.push.webpush")
    def test_without_keys_push_is_skipped(self, webpush):
        note = self.notify()
        webpush.assert_not_called()
        note.refresh_from_db()
        self.assertEqual(note.push_status, "skipped")


@override_settings(VAPID_PUBLIC_KEY="", VAPID_PRIVATE_KEY="")
class SendDueNotificationsCommandTests(TestCase):
    def setUp(self):
        self.user = make_user()
        self.deadline = Deadline.objects.create(user=self.user, title="Midterm", due_at=utc(2026, 11, 12, 8, 0))

    def call(self, *args):
        out = StringIO()
        call_command("send_due_notifications", *args, stdout=out)
        return out.getvalue()

    def test_dry_run_lists_and_writes_nothing(self):
        out = self.call("--dry-run", "--now", "2026-11-12T06:00:00+00:00")
        self.assertIn(f"deadline:{self.deadline.pk}:24h", out)
        self.assertIn("would create", out)
        self.assertIn("1 notification(s) due", out)
        self.assertFalse(Notification.objects.exists())

    def test_creates_and_is_idempotent(self):
        out = self.call("--now", "2026-11-12T06:00:00+00:00", "--only", "deadlines")
        self.assertIn("created 1 notification(s)", out)
        out = self.call("--now", "2026-11-12T06:00:00+00:00", "--only", "deadlines")
        self.assertIn("created 0 notification(s)", out)
        self.assertEqual(Notification.objects.count(), 1)

    def test_user_filter_and_errors(self):
        other = make_user("ben")
        Deadline.objects.create(user=other, title="Lab", due_at=utc(2026, 11, 12, 8, 0))
        self.call("--now", "2026-11-12T06:00:00+00:00", "--user", "ben@example.com")
        self.assertEqual(list(Notification.objects.values_list("user__username", flat=True)), ["ben"])
        with self.assertRaises(CommandError):
            self.call("--user", "nobody")
        with self.assertRaises(CommandError):
            self.call("--now", "yesterday")


class GenerateVapidKeysTests(TestCase):
    def test_keys_work_with_pywebpush(self):
        public, private = generate_keypair()
        vapid = Vapid02.from_string(private_key=private)
        headers = vapid.sign({"sub": "mailto:a@example.com", "aud": "https://push.example.com"})
        self.assertIn("vapid", headers["Authorization"])
        self.assertEqual(len(public), 87)  # 65 bytes, base64url without padding

    def test_prints_public_key_only(self):
        out = StringIO()
        with mock.patch(
            "apps.notifications.management.commands.generate_vapid_keys.generate_keypair",
            return_value=("PUBLIC123", "SECRET456"),
        ):
            call_command("generate_vapid_keys", stdout=out)
        self.assertIn("VAPID_PUBLIC_KEY=PUBLIC123", out.getvalue())
        self.assertNotIn("SECRET456", out.getvalue())

    def test_write_env(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, ".env")
            with open(path, "w") as handle:
                handle.write("DEBUG=1\nVAPID_PUBLIC_KEY=\n")
            out = StringIO()
            with mock.patch(
                "apps.notifications.management.commands.generate_vapid_keys.generate_keypair",
                return_value=("PUBLIC123", "SECRET456"),
            ):
                call_command("generate_vapid_keys", "--write-env", "--env-file", path, stdout=out)
                self.assertNotIn("SECRET456", out.getvalue())
                with open(path) as handle:
                    self.assertEqual(
                        handle.read(), "DEBUG=1\nVAPID_PUBLIC_KEY=PUBLIC123\nVAPID_PRIVATE_KEY=SECRET456\n"
                    )
                with self.assertRaises(CommandError):
                    call_command("generate_vapid_keys", "--write-env", "--env-file", path, stdout=StringIO())
                call_command("generate_vapid_keys", "--write-env", "--env-file", path, "--force", stdout=StringIO())
