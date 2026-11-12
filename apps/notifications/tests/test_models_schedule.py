"""Preference defaults, quiet hours and timezone handling."""

from __future__ import annotations

from datetime import time

from django.conf import settings
from django.db import IntegrityError, transaction
from django.test import TestCase

from apps.notifications.models import Notification, NotificationPreference, PushSubscription
from apps.notifications.schedule import in_quiet_hours, quiet_hours_end

from .helpers import make_user, utc


class PreferenceDefaultsTests(TestCase):
    def test_created_lazily_with_everything_on(self):
        user = make_user()
        self.assertFalse(NotificationPreference.objects.filter(user=user).exists())
        pref = NotificationPreference.for_user(user)
        for field in (
            "email_deadline_reminders",
            "push_deadline_reminders",
            "in_app",
            "daily_review_nudge",
            "weekly_progress_email",
            "timezone_auto",
        ):
            self.assertTrue(getattr(pref, field), field)
        self.assertIsNone(pref.quiet_hours_start)
        self.assertIsNone(pref.quiet_hours_end)
        self.assertEqual(pref.timezone, settings.TIME_ZONE)
        self.assertEqual(NotificationPreference.for_user(user).pk, pref.pk)

    def test_unknown_timezone_falls_back_to_site_zone(self):
        pref = NotificationPreference(timezone="Mars/Olympus")
        self.assertEqual(pref.tzinfo.key, settings.TIME_ZONE)

    def test_dedupe_key_is_unique_per_user_only(self):
        ana, ben = make_user("ana"), make_user("ben")
        Notification.objects.create(user=ana, title="a", dedupe_key="deadline:1:24h")
        Notification.objects.create(user=ben, title="b", dedupe_key="deadline:1:24h")
        with self.assertRaises(IntegrityError), transaction.atomic():
            Notification.objects.create(user=ana, title="c", dedupe_key="deadline:1:24h")

    def test_push_endpoint_is_unique(self):
        user = make_user()
        sub = PushSubscription.objects.create(
            user=user, endpoint="https://push.example.com/abc", p256dh="k", auth="a"
        )
        self.assertEqual(len(sub.endpoint_hash), 64)
        self.assertEqual(sub.short_endpoint, "push.example.com")
        with self.assertRaises(IntegrityError), transaction.atomic():
            PushSubscription.objects.create(
                user=user, endpoint="https://push.example.com/abc", p256dh="k", auth="a"
            )


class QuietHoursTests(TestCase):
    def pref(self, start, end, tz="Asia/Dhaka"):  # UTC+6, no DST
        return NotificationPreference(quiet_hours_start=start, quiet_hours_end=end, timezone=tz)

    def test_no_quiet_hours(self):
        pref = NotificationPreference(timezone="UTC")
        self.assertFalse(in_quiet_hours(pref, utc(2026, 11, 12, 3, 0)))

    def test_range_across_midnight(self):
        pref = self.pref(time(22, 0), time(7, 0))
        self.assertTrue(in_quiet_hours(pref, utc(2026, 11, 12, 17, 30)))  # 23:30 local
        self.assertTrue(in_quiet_hours(pref, utc(2026, 11, 12, 0, 59)))  # 06:59 local
        self.assertFalse(in_quiet_hours(pref, utc(2026, 11, 12, 1, 0)))  # 07:00 local
        self.assertFalse(in_quiet_hours(pref, utc(2026, 11, 12, 6, 0)))  # 12:00 local

    def test_range_within_a_day(self):
        pref = self.pref(time(13, 0), time(15, 0))
        self.assertTrue(in_quiet_hours(pref, utc(2026, 11, 12, 7, 0)))  # 13:00 local
        self.assertFalse(in_quiet_hours(pref, utc(2026, 11, 12, 9, 0)))  # 15:00 local

    def test_end_is_the_next_local_end_time(self):
        pref = self.pref(time(22, 0), time(7, 0))
        # 23:30 local on the 12th -> 07:00 local on the 13th = 01:00 UTC.
        self.assertEqual(quiet_hours_end(pref, utc(2026, 11, 12, 17, 30)), utc(2026, 11, 13, 1, 0))
        # 06:00 local on the 13th -> 07:00 local the same day.
        self.assertEqual(quiet_hours_end(pref, utc(2026, 11, 13, 0, 0)), utc(2026, 11, 13, 1, 0))

    def test_dst_zone(self):
        pref = self.pref(time(22, 0), time(7, 0), tz="America/New_York")
        # 2026-11-01 is the US fall-back day; 03:00 UTC is 23:00 EDT on 31 Oct.
        self.assertTrue(in_quiet_hours(pref, utc(2026, 11, 1, 3, 0)))
        # The end is 07:00 EST on 1 Nov = 12:00 UTC.
        self.assertEqual(quiet_hours_end(pref, utc(2026, 11, 1, 3, 0)), utc(2026, 11, 1, 12, 0))
