"""Exam-prep dates follow the student's own time zone, not the site's."""
from __future__ import annotations

import datetime as dt
from unittest import mock

from django.core.cache import cache
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext

from apps.notifications.models import NotificationPreference
from apps.planner import study_plan
from apps.planner.models import Deadline, StudyPlan, StudySession

from .helpers import client_for, make_course, make_user

UTC = dt.timezone.utc
#: 23:30 on Nov 11 in New York (UTC-5), 10:30 on Nov 12 in Dhaka (UTC+6).
NOW = dt.datetime(2026, 11, 12, 4, 30, tzinfo=UTC)
NOV_11, NOV_12 = dt.date(2026, 11, 11), dt.date(2026, 11, 12)


def with_zone(username: str, zone: str):
    user = make_user(username)
    NotificationPreference.objects.create(user=user, timezone=zone)
    return user


@override_settings(TIME_ZONE="Asia/Dhaka")
@mock.patch("django.utils.timezone.now", return_value=NOW)
class StudyPlanTimezoneTests(TestCase):
    def setUp(self):
        cache.clear()
        self.ny = with_zone("newyork", "America/New_York")
        self.dhaka = with_zone("dhaka", "Asia/Dhaka")

    def test_local_today_uses_the_users_zone(self, _now):
        self.assertEqual(study_plan.local_today(self.ny), NOV_11)
        self.assertEqual(study_plan.local_today(self.dhaka), NOV_12)

    def test_generated_plan_starts_on_the_users_today(self, _now):
        for user, today in ((self.ny, NOV_11), (self.dhaka, NOV_12)):
            res = client_for(user).post(
                "/api/study-plans/", {"title": "Final", "exam_date": "2026-11-20"}, format="json"
            )
            self.assertEqual(res.status_code, 201, res.content)
            data = res.json()
            self.assertEqual(data["start_date"], str(today), user.username)
            self.assertEqual(data["sessions"][0]["date"], str(today), user.username)
            self.assertEqual(data["days_left"], (dt.date(2026, 11, 20) - today).days, user.username)

    def test_exam_date_from_a_deadline_is_the_users_local_date(self, _now):
        # 03:00 UTC on Nov 20 is still the evening of Nov 19 in New York.
        due = dt.datetime(2026, 11, 20, 3, 0, tzinfo=UTC)
        for user, expected in ((self.ny, "2026-11-19"), (self.dhaka, "2026-11-20")):
            exam = Deadline.objects.create(user=user, title="Exam", kind="exam", due_at=due)
            res = client_for(user).post("/api/study-plans/", {"exam": str(exam.id)}, format="json")
            self.assertEqual(res.status_code, 201, res.content)
            self.assertEqual(res.json()["exam_date"], expected, user.username)
            plan = StudyPlan.objects.get(pk=res.json()["id"])
            study_plan.regenerate_plan(plan)
            plan.refresh_from_db()
            self.assertEqual(str(plan.exam_date), expected, user.username)

    def test_today_endpoint_lists_the_users_local_day(self, _now):
        course = make_course(self.ny, "NY-1")
        plan = StudyPlan.objects.create(
            user=self.ny, title="Final", course=course, exam_date=dt.date(2026, 11, 20), start_date=NOV_11
        )
        StudySession.objects.create(plan=plan, date=NOV_11, order=0, kind="read", topic="Graphs", duration_minutes=30)
        StudySession.objects.create(plan=plan, date=NOV_12, order=0, kind="read", topic="Trees", duration_minutes=30)
        data = client_for(self.ny).get("/api/study-plans/today/").json()
        self.assertEqual(data["date"], str(NOV_11))
        self.assertEqual([s["topic"] for s in data["sessions"]], ["Graphs"])
        self.assertEqual(client_for(self.ny).get(f"/api/study-plans/{plan.id}/").json()["days_left"], 9)

    def test_days_left_in_a_list_needs_one_zone_lookup(self, _now):
        for n in range(3):
            StudyPlan.objects.create(user=self.ny, title=f"P{n}", exam_date=dt.date(2026, 11, 20), start_date=NOV_11)
        fresh = type(self.ny).objects.get(pk=self.ny.pk)  # nothing cached on it yet
        with CaptureQueriesContext(connection) as queries:
            res = client_for(fresh).get("/api/study-plans/")
        self.assertEqual({p["days_left"] for p in res.json()["results"]}, {9})
        zone_lookups = [q for q in queries.captured_queries if "notificationpreference" in q["sql"].lower()]
        self.assertEqual(len(zone_lookups), 1)
