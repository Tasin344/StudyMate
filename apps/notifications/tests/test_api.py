"""REST API: inbox, preferences, test, push devices, unsubscribe."""

from __future__ import annotations

from unittest import mock

from django.core import mail
from django.core.cache import cache
from django.test import override_settings
from rest_framework.test import APITestCase

from apps.notifications.emails import make_unsubscribe_token, read_unsubscribe_token
from apps.notifications.models import Notification, NotificationPreference, PushSubscription

from .helpers import make_user

BASE = "/api/notifications/"


def note(user, key, **extra):
    return Notification.objects.create(user=user, title=extra.pop("title", key), dedupe_key=key, **extra)


class InboxApiTests(APITestCase):
    def setUp(self):
        cache.clear()
        self.ana, self.ben = make_user("ana"), make_user("ben")
        self.client.force_authenticate(self.ana)

    def test_requires_authentication(self):
        self.client.force_authenticate(None)
        for path in ("", "unread-count/", "preferences/", "push/public-key/"):
            self.assertIn(self.client.get(BASE + path).status_code, (401, 403), path)
        self.assertIn(self.client.post(BASE + "read-all/").status_code, (401, 403))

    def test_list_is_paginated_and_own_only(self):
        for i in range(3):
            note(self.ana, f"a{i}", kind="deadline", url="#/planner")
        note(self.ben, "b0")
        response = self.client.get(BASE, {"page_size": 2})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["count"], 3)
        self.assertEqual(len(response.data["results"]), 2)
        item = response.data["results"][0]
        self.assertEqual(
            set(item), {"id", "kind", "title", "body", "url", "read", "read_at", "created_at"}
        )

    def test_filters(self):
        note(self.ana, "a", kind="deadline")
        read = note(self.ana, "b", kind="review")
        read.read_at = read.created_at
        read.save()
        self.assertEqual(self.client.get(BASE, {"unread": "true"}).data["count"], 1)
        self.assertEqual(self.client.get(BASE, {"kind": "review"}).data["count"], 1)

    def test_unread_count_and_mark_read(self):
        first = note(self.ana, "a")
        note(self.ana, "b")
        note(self.ben, "c")
        self.assertEqual(self.client.get(BASE + "unread-count/").data, {"count": 2})
        response = self.client.post(f"{BASE}{first.pk}/read/")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.data["read"])
        self.assertEqual(self.client.get(BASE + "unread-count/").data, {"count": 1})
        response = self.client.post(BASE + "read-all/")
        self.assertEqual(response.data, {"updated": 1})
        self.assertEqual(self.client.get(BASE + "unread-count/").data, {"count": 0})
        self.assertEqual(Notification.objects.filter(user=self.ben, read_at__isnull=True).count(), 1)

    def test_other_users_notifications_are_404(self):
        theirs = note(self.ben, "x")
        self.assertEqual(self.client.post(f"{BASE}{theirs.pk}/read/").status_code, 404)
        theirs.refresh_from_db()
        self.assertIsNone(theirs.read_at)
        self.assertEqual(self.client.post(f"{BASE}00000000-0000-0000-0000-000000000000/read/").status_code, 404)


class PreferencesApiTests(APITestCase):
    def setUp(self):
        cache.clear()
        self.user = make_user()
        self.client.force_authenticate(self.user)

    def test_get_creates_defaults(self):
        response = self.client.get(BASE + "preferences/")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.data["email_deadline_reminders"])
        self.assertTrue(response.data["timezone_auto"])
        self.assertIsNone(response.data["quiet_hours_start"])
        self.assertTrue(response.data["email_verified"])
        self.assertEqual(response.data["push_devices"], 0)
        self.assertTrue(NotificationPreference.objects.filter(user=self.user).exists())

    def test_patch(self):
        response = self.client.patch(BASE + "preferences/", {
            "weekly_progress_email": False, "timezone": "Europe/Berlin",
            "quiet_hours_start": "22:00", "quiet_hours_end": "07:00",
        }, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        pref = NotificationPreference.objects.get(user=self.user)
        self.assertFalse(pref.weekly_progress_email)
        self.assertEqual(pref.timezone, "Europe/Berlin")
        self.assertEqual(str(pref.quiet_hours_start), "22:00:00")
        self.assertEqual(response.data["quiet_hours_start"], "22:00")

        response = self.client.patch(BASE + "preferences/", {"quiet_hours_start": None, "quiet_hours_end": None}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(NotificationPreference.objects.get(user=self.user).quiet_hours_start)

    def test_validation(self):
        bad = [
            {"timezone": "Mars/Olympus"},
            {"quiet_hours_start": "22:00"},
            {"quiet_hours_start": "22:00", "quiet_hours_end": "22:00"},
            {"in_app": "maybe"},
        ]
        for body in bad:
            with self.subTest(body=body):
                self.assertEqual(self.client.patch(BASE + "preferences/", body, format="json").status_code, 400)


@override_settings(VAPID_PUBLIC_KEY="BPublicKey", VAPID_PRIVATE_KEY="private")
class TestNotificationApiTests(APITestCase):
    def setUp(self):
        cache.clear()
        self.user = make_user()
        self.client.force_authenticate(self.user)

    @mock.patch("apps.notifications.push.webpush")
    def test_sends_to_every_channel(self, webpush):
        PushSubscription.objects.create(user=self.user, endpoint="https://push.example.com/1", p256dh="p", auth="a")
        response = self.client.post(BASE + "test/")
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["push"], "sent")
        self.assertEqual(response.data["email"], "sent")
        self.assertEqual(response.data["notification"]["kind"], "system")
        webpush.assert_called_once()
        self.assertEqual(len(mail.outbox), 1)

    def test_throttled(self):
        # RATE_LIMIT_NOTIFICATIONS_TEST defaults to 5 per hour.
        codes = [self.client.post(BASE + "test/").status_code for _ in range(6)]
        self.assertEqual(codes, [201] * 5 + [429])


class PushApiTests(APITestCase):
    def setUp(self):
        cache.clear()
        self.ana, self.ben = make_user("ana"), make_user("ben")
        self.client.force_authenticate(self.ana)
        self.body = {
            "endpoint": "https://fcm.googleapis.com/fcm/send/abc",
            "keys": {"p256dh": "BNcRdreALRFXTkOOUHK1EtK2wtaz5Ry4YfYCA_0QTpQtUbVlUls0VJXg7A8u-Ts1XbjhazAkj7I99e8QcYP7DkM", "auth": "tBHItJI5svbpez7KI4CCXg"},
        }

    @override_settings(VAPID_PUBLIC_KEY="", VAPID_PRIVATE_KEY="")
    def test_public_key_when_disabled(self):
        self.assertEqual(self.client.get(BASE + "push/public-key/").data, {"enabled": False, "public_key": ""})

    @override_settings(VAPID_PUBLIC_KEY="BPublicKey", VAPID_PRIVATE_KEY="private")
    def test_public_key(self):
        self.assertEqual(self.client.get(BASE + "push/public-key/").data, {"enabled": True, "public_key": "BPublicKey"})

    def test_subscribe_upserts_by_endpoint(self):
        response = self.client.post(BASE + "push/subscribe/", self.body, format="json", HTTP_USER_AGENT="Firefox")
        self.assertEqual(response.status_code, 201)
        response = self.client.post(BASE + "push/subscribe/", self.body, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(PushSubscription.objects.count(), 1)
        sub = PushSubscription.objects.get()
        self.assertEqual((sub.user, sub.user_agent), (self.ana, "Firefox"))
        self.assertNotIn("auth", response.data)
        # The same browser signed in as someone else now belongs to them.
        self.client.force_authenticate(self.ben)
        self.client.post(BASE + "push/subscribe/", self.body, format="json")
        self.assertEqual(PushSubscription.objects.get().user, self.ben)

    def test_subscribe_validation(self):
        bad = [
            {**self.body, "endpoint": "http://insecure.example.com/x"},
            {**self.body, "endpoint": "https://127.0.0.1/x"},
            {"endpoint": self.body["endpoint"]},
            {**self.body, "keys": {"p256dh": "not base64!", "auth": "x"}},
        ]
        for body in bad:
            with self.subTest(body=body):
                self.assertEqual(self.client.post(BASE + "push/subscribe/", body, format="json").status_code, 400)

    def test_unsubscribe_only_own(self):
        PushSubscription.objects.create(user=self.ben, endpoint=self.body["endpoint"], p256dh="p", auth="a")
        response = self.client.post(BASE + "push/unsubscribe/", {"endpoint": self.body["endpoint"]}, format="json")
        self.assertEqual(response.status_code, 204)
        self.assertTrue(PushSubscription.objects.exists())
        self.client.force_authenticate(self.ben)
        self.client.post(BASE + "push/unsubscribe/", {"endpoint": self.body["endpoint"]}, format="json")
        self.assertFalse(PushSubscription.objects.exists())


class UnsubscribeTests(APITestCase):
    def setUp(self):
        cache.clear()
        self.user = make_user()

    def test_token_round_trip(self):
        token = make_unsubscribe_token(self.user, "weekly")
        self.assertEqual(read_unsubscribe_token(token), (self.user, "weekly"))

    def test_invalid_and_tampered_tokens(self):
        token = make_unsubscribe_token(self.user, "weekly")
        head, sig = token.rsplit(":", 1)
        tampered = head + ":" + ("A" if sig[0] != "A" else "B") + sig[1:]
        for value in ("", "garbage", tampered, token[:-2], "x" * 600):
            self.assertIsNone(read_unsubscribe_token(value), value[:20])
        from django.core import signing
        other_salt = signing.dumps({"u": str(self.user.pk), "c": "weekly"}, salt="something-else")
        self.assertIsNone(read_unsubscribe_token(other_salt))
        import uuid

        from apps.notifications.emails import UNSUBSCRIBE_SALT
        ghost = signing.dumps({"u": str(uuid.uuid4()), "c": "weekly"}, salt=UNSUBSCRIBE_SALT)
        self.assertIsNone(read_unsubscribe_token(ghost))
        self.user.is_active = False
        self.user.save(update_fields=["is_active"])
        self.assertIsNone(read_unsubscribe_token(token))

    def test_one_click_post_without_login(self):
        token = make_unsubscribe_token(self.user, "deadline")
        # RFC 8058: the mail client POSTs "List-Unsubscribe=One-Click" to the header URL.
        response = self.client.post(
            BASE + f"unsubscribe/?token={token}", "List-Unsubscribe=One-Click",
            content_type="application/x-www-form-urlencoded",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["category"], "deadline")
        self.assertFalse(response.data["subscribed"])
        pref = NotificationPreference.objects.get(user=self.user)
        self.assertFalse(pref.email_deadline_reminders)
        self.assertTrue(pref.weekly_progress_email)

    def test_page_unsubscribe_all_and_undo(self):
        token = make_unsubscribe_token(self.user, "all")
        response = self.client.post(BASE + "unsubscribe/", {"token": token}, format="json")
        self.assertEqual(response.status_code, 200)
        pref = NotificationPreference.objects.get(user=self.user)
        self.assertFalse(pref.email_deadline_reminders or pref.weekly_progress_email)
        response = self.client.post(BASE + "unsubscribe/", {"token": token, "action": "resubscribe"}, format="json")
        self.assertTrue(response.data["subscribed"])
        pref.refresh_from_db()
        self.assertTrue(pref.email_deadline_reminders and pref.weekly_progress_email)

    def test_invalid_token_is_400(self):
        response = self.client.post(BASE + "unsubscribe/", {"token": "nope"}, format="json")
        self.assertEqual(response.status_code, 400)
        response = self.client.post(BASE + "unsubscribe/", {"token": make_unsubscribe_token(self.user, "all"), "action": "explode"}, format="json")
        self.assertEqual(response.status_code, 400)
