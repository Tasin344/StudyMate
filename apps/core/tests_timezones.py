"""Per-user time zones: the student's own "today" and day boundaries."""
from __future__ import annotations

import datetime as dt
from decimal import Decimal
from unittest import mock
from zoneinfo import ZoneInfo

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.core import timezones, usage
from apps.core.models import UsageEvent
from apps.notifications.models import NotificationPreference

User = get_user_model()

UTC = dt.timezone.utc
NEW_YORK = ZoneInfo("America/New_York")
DHAKA = ZoneInfo("Asia/Dhaka")
#: 23:30 on Nov 11 in New York (UTC-5), 10:30 on Nov 12 in Dhaka (UTC+6).
NOW = dt.datetime(2026, 11, 12, 4, 30, tzinfo=UTC)


def frozen(now=NOW):
    return mock.patch("django.utils.timezone.now", return_value=now)


def make_user(username: str, zone: str | None = None):
    user = User.objects.create_user(username, f"{username}@example.com", "pw-12345678")
    if zone is not None:
        NotificationPreference.objects.create(user=user, timezone=zone)
    return User.objects.get(pk=user.pk)


@override_settings(TIME_ZONE="Asia/Dhaka")
class UserTimezoneTests(TestCase):
    def test_preference_zone_is_used(self):
        self.assertEqual(timezones.user_timezone(make_user("ny", "America/New_York")), NEW_YORK)

    def test_without_a_preference_the_site_zone_is_used(self):
        self.assertEqual(timezones.user_timezone(make_user("plain")), DHAKA)

    def test_an_unknown_zone_name_falls_back_to_the_site_zone(self):
        self.assertEqual(timezones.user_timezone(make_user("bad", "Mars/Olympus_Mons")), DHAKA)

    def test_anonymous_and_missing_users_get_the_site_zone(self):
        self.assertEqual(timezones.user_timezone(None), DHAKA)
        self.assertEqual(timezones.user_timezone(AnonymousUser()), DHAKA)

    def test_zone_is_looked_up_once_per_user_object(self):
        user = make_user("cached", "America/New_York")
        with self.assertNumQueries(1):
            for _ in range(5):
                timezones.user_timezone(user)

    def test_select_related_preference_needs_no_query(self):
        make_user("joined", "America/New_York")
        user = User.objects.select_related("notification_preference").get(username="joined")
        with self.assertNumQueries(0):
            self.assertEqual(timezones.user_timezone(user), NEW_YORK)
        plain = make_user("joined-plain")
        plain = User.objects.select_related("notification_preference").get(pk=plain.pk)
        with self.assertNumQueries(0):
            self.assertEqual(timezones.user_timezone(plain), DHAKA)

    def test_changing_the_preference_is_seen_by_a_cached_user(self):
        user = make_user("mover", "America/New_York")
        self.assertEqual(timezones.user_timezone(user), NEW_YORK)
        pref = NotificationPreference.objects.get(user=user)
        pref.timezone = "Asia/Dhaka"
        pref.save()
        self.assertEqual(timezones.user_timezone(user), DHAKA)

    def test_notification_preference_tzinfo_uses_the_same_fallback(self):
        pref = NotificationPreference(timezone="Not/AZone")
        self.assertEqual(pref.tzinfo, DHAKA)
        pref.timezone = "America/New_York"
        self.assertEqual(pref.tzinfo, NEW_YORK)


@override_settings(TIME_ZONE="Asia/Dhaka")
class UserTodayTests(TestCase):
    def setUp(self):
        self.ny = make_user("ny", "America/New_York")
        self.dhaka = make_user("dhaka", "Asia/Dhaka")

    def test_today_is_the_users_local_date_around_midnight(self):
        with frozen():
            self.assertEqual(timezones.user_today(self.ny), dt.date(2026, 11, 11))
            self.assertEqual(timezones.user_today(self.dhaka), dt.date(2026, 11, 12))
        # Half an hour later it is the 12th in New York too.
        with frozen(NOW + dt.timedelta(minutes=30)):
            self.assertEqual(timezones.user_today(self.ny), dt.date(2026, 11, 12))

    def test_day_bounds_are_local_midnights(self):
        start, end = timezones.user_day_bounds(self.ny, dt.date(2026, 11, 11))
        self.assertEqual(start, dt.datetime(2026, 11, 11, 5, 0, tzinfo=UTC))
        self.assertEqual(end, dt.datetime(2026, 11, 12, 5, 0, tzinfo=UTC))
        start, end = timezones.user_day_bounds(self.dhaka, dt.date(2026, 11, 12))
        self.assertEqual(start, dt.datetime(2026, 11, 11, 18, 0, tzinfo=UTC))
        self.assertEqual(end, dt.datetime(2026, 11, 12, 18, 0, tzinfo=UTC))

    def test_day_bounds_follow_daylight_saving_changes(self):
        # 2026-11-01: New York falls back, so that day lasts 25 hours.
        start, end = timezones.user_day_bounds(self.ny, dt.date(2026, 11, 1))
        self.assertEqual(end.astimezone(UTC) - start.astimezone(UTC), dt.timedelta(hours=25))


@override_settings(
    TIME_ZONE="Asia/Dhaka",
    AI_DAILY_QUESTION_LIMIT=1,
    AI_DAILY_GENERATION_LIMIT=10,
    AI_DAILY_COST_LIMIT_USD=100,
)
class QuotaDayWindowTests(TestCase):
    def setUp(self):
        self.ny = make_user("ny", "America/New_York")
        self.dhaka = make_user("dhaka", "Asia/Dhaka")

    def ask_at(self, user, when: dt.datetime):
        event = UsageEvent.objects.create(user=user, event_type=usage.QUESTION_EVENT_TYPE, cost_usd=Decimal("0"))
        UsageEvent.objects.filter(pk=event.pk).update(created_at=when)

    def test_quota_window_and_reset_follow_the_users_zone(self):
        # 01:00 on Nov 11 in New York = 13:00 on Nov 11 in Dhaka.
        asked = dt.datetime(2026, 11, 11, 6, 0, tzinfo=UTC)
        self.ask_at(self.ny, asked)
        self.ask_at(self.dhaka, asked)
        with frozen():
            ny = usage.get_quota_status(self.ny)
            dhaka = usage.get_quota_status(self.dhaka)
        # Still Nov 11 in New York: the question counts.
        self.assertEqual(ny.questions_used, 1)
        self.assertEqual(ny.resets_at, dt.datetime(2026, 11, 12, 5, 0, tzinfo=UTC))
        self.assertEqual(ny.as_dict()["timezone"], "America/New_York")
        # Already Nov 12 in Dhaka: yesterday's question no longer counts.
        self.assertEqual(dhaka.questions_used, 0)
        self.assertEqual(dhaka.resets_at, dt.datetime(2026, 11, 12, 18, 0, tzinfo=UTC))
        self.assertEqual(dhaka.as_dict()["timezone"], "Asia/Dhaka")

    def test_quota_message_names_the_users_reset_time(self):
        self.ask_at(self.ny, dt.datetime(2026, 11, 11, 6, 0, tzinfo=UTC))
        with frozen():
            with self.assertRaises(usage.QuotaExceeded) as caught:
                usage.enforce_quota(self.ny, usage.QUESTION)
            self.assertEqual(caught.exception.retry_after, 30 * 60)
        self.assertIn("00:00 (America/New_York)", caught.exception.message)

    def test_site_report_window_is_unchanged(self):
        with frozen():
            start, end = usage.day_window()
        self.assertEqual(start, dt.datetime(2026, 11, 11, 18, 0, tzinfo=UTC))
        self.assertEqual(end - start, dt.timedelta(days=1))


@override_settings(TIME_ZONE="Asia/Dhaka")
class StreakAndActivityTests(TestCase):
    def test_streak_counts_days_in_the_users_zone(self):
        user = make_user("streaker", "America/New_York")
        with frozen():
            user.touch_activity()
        user.refresh_from_db()
        self.assertEqual(user.last_active_date, dt.date(2026, 11, 11))
        with frozen(NOW + dt.timedelta(hours=1)):
            self.assertTrue(user.touch_activity())
        user.refresh_from_db()
        self.assertEqual((user.last_active_date, user.streak_days), (dt.date(2026, 11, 12), 2))

    def test_activity_calendar_buckets_by_the_users_day(self):
        from apps.dashboard.analytics import activity_series

        user = make_user("active", "America/New_York")
        event = UsageEvent.objects.create(user=user, event_type="login")
        # 22:00 on Nov 11 in New York (already Nov 12 in Dhaka).
        UsageEvent.objects.filter(pk=event.pk).update(created_at=dt.datetime(2026, 11, 12, 3, 0, tzinfo=UTC))
        with frozen():
            series = activity_series(user, days=2)
        self.assertEqual(series, [{"date": "2026-11-10", "count": 0}, {"date": "2026-11-11", "count": 1}])


@override_settings(TIME_ZONE="Asia/Dhaka")
class ProfileTimezoneTests(TestCase):
    def test_profile_exposes_the_zone_read_only(self):
        user = make_user("prof", "America/New_York")
        client = APIClient()
        client.force_authenticate(user)
        res = client.get("/api/auth/profile/")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.json()["timezone"], "America/New_York")
        client.patch("/api/auth/profile/", {"timezone": "Europe/Paris"}, format="json")
        self.assertEqual(NotificationPreference.objects.get(user=user).timezone, "America/New_York")
