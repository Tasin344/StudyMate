"""Calendar subscription feed: token lifecycle, public .ics endpoint, ICS syntax."""
from __future__ import annotations

import datetime as dt
import re
from unittest import mock

from django.core.cache import cache
from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.planner import ics
from apps.planner.models import Assignment, CalendarFeed, Deadline, PersonalTask
from apps.planner.throttling import CalendarFeedThrottle

from .helpers import client_for, make_course, make_user

UTC = dt.timezone.utc


def unfold(text: str) -> list[str]:
    """Split an iCalendar stream into logical content lines (RFC 5545 3.1)."""
    assert text.endswith("\r\n"), "stream must end with CRLF"
    physical = text[:-2].split("\r\n")
    for line in physical:
        assert "\n" not in line and "\r" not in line, f"bare line break in {line!r}"
        assert len(line.encode("utf-8")) <= 75, f"line longer than 75 octets: {line!r}"
    logical: list[str] = []
    for line in physical:
        if line.startswith(" "):
            logical[-1] += line[1:]
        else:
            logical.append(line)
    return logical


def parse(text: str) -> tuple[dict, list[dict]]:
    """Return (calendar properties, [event properties]) from an .ics stream.

    Each component is a dict of ``NAME -> (params, value)``; nested VALARMs
    are collected under ``"VALARM"`` as a list of dicts.
    """
    lines = unfold(text)
    assert lines[0] == "BEGIN:VCALENDAR" and lines[-1] == "END:VCALENDAR"
    calendar: dict = {}
    events: list[dict] = []
    stack: list[dict] = [calendar]
    for line in lines[1:-1]:
        name_params, _, value = line.partition(":")
        name, *params = name_params.split(";")
        if name == "BEGIN":
            comp: dict = {}
            if value == "VEVENT":
                events.append(comp)
            else:
                stack[-1].setdefault(value, []).append(comp)
            stack.append(comp)
        elif name == "END":
            stack.pop()
        else:
            stack[-1][name] = (params, value)
    assert len(stack) == 1, "unbalanced BEGIN/END"
    return calendar, events


def unescape(value: str) -> str:
    return re.sub(r"\\([\\;,nN])", lambda m: "\n" if m.group(1) in "nN" else m.group(1), value)


class IcsSyntaxTests(SimpleTestCase):
    def test_escape_text(self):
        self.assertEqual(ics.escape_text("a,b;c\\d\ne\r\nf"), "a\\,b\\;c\\\\d\\ne\\nf")

    def test_short_lines_are_not_folded(self):
        self.assertEqual(ics.fold("SUMMARY:short"), "SUMMARY:short")

    def test_fold_at_75_octets_without_splitting_characters(self):
        line = "DESCRIPTION:" + "é" * 100  # 2 octets each
        folded = ics.fold(line)
        parts = folded.split("\r\n")
        self.assertGreater(len(parts), 1)
        for i, part in enumerate(parts):
            self.assertLessEqual(len(part.encode("utf-8")), 75)
            if i:
                self.assertTrue(part.startswith(" "))
        self.assertEqual("".join(p[1:] if i else p for i, p in enumerate(parts)), line)

    def test_utc_and_date_formats(self):
        aware = dt.datetime(2026, 3, 1, 9, 30, tzinfo=dt.timezone(dt.timedelta(hours=6)))
        self.assertEqual(ics.format_utc(aware), "20260301T033000Z")
        self.assertEqual(ics.format_date(dt.date(2026, 3, 1)), "20260301")


class CalendarFeedApiTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = make_user("alice")
        self.client = client_for(self.user)

    def test_requires_authentication(self):
        self.assertIn(APIClient().get("/api/calendar/feed/").status_code, (401, 403))
        self.assertIn(APIClient().post("/api/calendar/feed/regenerate/").status_code, (401, 403))

    def test_get_creates_the_token_once(self):
        first = self.client.get("/api/calendar/feed/")
        self.assertEqual(first.status_code, 200)
        second = self.client.get("/api/calendar/feed/").json()
        self.assertEqual(first.json()["url"], second["url"])
        feed = CalendarFeed.objects.get(user=self.user)
        self.assertGreaterEqual(len(feed.token), 40)
        self.assertTrue(second["url"].endswith(f"/api/calendar/{feed.token}.ics"))
        self.assertTrue(second["webcal_url"].startswith("webcal://"))
        self.assertEqual(CalendarFeed.objects.count(), 1)

    @override_settings(SITE_URL="https://studymate.example")
    def test_url_uses_the_public_site_url(self):
        url = self.client.get("/api/calendar/feed/").json()["url"]
        self.assertTrue(url.startswith("https://studymate.example/api/calendar/"))

    def test_regenerate_invalidates_the_old_link(self):
        old = self.client.get("/api/calendar/feed/").json()["url"]
        res = self.client.post("/api/calendar/feed/regenerate/")
        self.assertEqual(res.status_code, 200)
        new = res.json()["url"]
        self.assertNotEqual(old, new)
        anon = APIClient()
        self.assertEqual(anon.get(old.split("testserver")[-1]).status_code, 404)
        self.assertEqual(anon.get(new.split("testserver")[-1]).status_code, 200)

    def test_unknown_token_is_404(self):
        self.assertEqual(APIClient().get("/api/calendar/" + "x" * 43 + ".ics").status_code, 404)

    def test_public_feed_is_throttled(self):
        patcher = mock.patch.object(CalendarFeedThrottle, "rate", "2/hour", create=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        url = "/api/calendar/" + "y" * 43 + ".ics"
        anon = APIClient()
        self.assertEqual(anon.get(url).status_code, 404)
        self.assertEqual(anon.get(url).status_code, 404)
        res = anon.get(url)
        self.assertEqual(res.status_code, 429)
        self.assertIn("Retry-After", res.headers)


class CalendarFeedContentTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = make_user("alice")
        self.other = make_user("bob")
        self.course = make_course(self.user, "CSE-101")
        self.feed = CalendarFeed.objects.create(user=self.user)
        due = timezone.now() + dt.timedelta(days=3)
        self.deadline = Deadline.objects.create(
            user=self.user, course=self.course, title="Midterm, part 1; room \\ 4\nbring ID",
            kind="exam", due_at=due, notes="Chapters 1-5 " + "long text " * 20,
        )
        self.done_deadline = Deadline.objects.create(user=self.user, title="Old", due_at=due, completed=True)
        self.assignment = Assignment.objects.create(user=self.user, course=self.course, title="Lab 3", due_at=due)
        Assignment.objects.create(user=self.user, course=self.course, title="No date")
        Assignment.objects.create(user=self.user, course=self.course, title="Handed in", due_at=due, status="submitted")
        self.task = PersonalTask.objects.create(user=self.user, title="Buy notebook", due_at=due)
        PersonalTask.objects.create(user=self.user, title="Someday")
        PersonalTask.objects.create(user=self.user, title="Finished", due_at=due, status="done")
        Deadline.objects.create(user=self.other, title="Bob's exam", due_at=due)

    def fetch(self):
        res = APIClient().get(f"/api/calendar/{self.feed.token}.ics")
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res["Content-Type"].startswith("text/calendar"))
        self.assertIn("private", res["Cache-Control"])
        return res.content.decode("utf-8")

    def test_calendar_properties(self):
        calendar, _ = parse(self.fetch())
        self.assertEqual(calendar["VERSION"][1], "2.0")
        self.assertIn("StudyMate", calendar["PRODID"][1])
        self.assertIn("StudyMate", calendar["X-WR-CALNAME"][1])
        self.assertEqual(calendar["METHOD"][1], "PUBLISH")

    def test_events_are_the_users_open_dated_items(self):
        _, events = parse(self.fetch())
        uids = {e["UID"][1] for e in events}
        self.assertEqual(uids, {
            f"deadline-{self.deadline.id}@studymate",
            f"assignment-{self.assignment.id}@studymate",
            f"task-{self.task.id}@studymate",
        })

    def test_event_fields_and_escaping(self):
        _, events = parse(self.fetch())
        event = next(e for e in events if e["UID"][1].startswith("deadline-"))
        self.assertEqual(unescape(event["SUMMARY"][1]), "Exam: Midterm, part 1; room \\ 4 bring ID")
        self.assertIn("\\,", event["SUMMARY"][1])
        self.assertRegex(event["DTSTAMP"][1], r"^\d{8}T\d{6}Z$")
        self.assertRegex(event["DTSTART"][1], r"^\d{8}T\d{6}Z$")
        self.assertRegex(event["DTEND"][1], r"^\d{8}T\d{6}Z$")
        self.assertGreater(event["DTEND"][1], event["DTSTART"][1])
        self.assertEqual(event["DTSTART"][1], ics.format_utc(self.deadline.due_at))
        self.assertIn("Chapters 1-5", unescape(event["DESCRIPTION"][1]))
        alarm = event["VALARM"][0]
        self.assertEqual(alarm["ACTION"][1], "DISPLAY")
        self.assertEqual(alarm["TRIGGER"][1], "-PT1H")
        self.assertIn("DESCRIPTION", alarm)

    def test_uids_and_stamps_are_stable_between_fetches(self):
        self.assertEqual(self.fetch(), self.fetch())

    def test_fetch_records_last_access(self):
        self.assertIsNone(self.feed.last_accessed_at)
        self.fetch()
        self.feed.refresh_from_db()
        self.assertIsNotNone(self.feed.last_accessed_at)

    def test_no_authentication_or_session_is_needed(self):
        client = APIClient(enforce_csrf_checks=True)
        self.assertEqual(client.get(f"/api/calendar/{self.feed.token}.ics").status_code, 200)

    def test_login_required_download_uses_the_same_calendar(self):
        self.client.force_login(self.user)
        res = self.client.get("/planner/calendar.ics")
        self.assertEqual(res.status_code, 200)
        _, events = parse(res.content.decode("utf-8"))
        self.assertEqual(len(events), 3)
