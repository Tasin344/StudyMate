"""Exam-prep study plans: topic collection, the deterministic generator, API."""
from __future__ import annotations

import datetime as dt
from collections import defaultdict
from unittest import mock

from django.core.cache import cache
from django.test import SimpleTestCase, TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.documents.models import Document
from apps.planner import study_plan
from apps.planner.models import CalendarFeed, Deadline, StudyPlan, StudySession
from apps.quizzes.models import Flashcard, FlashcardDeck, Question, Quiz, QuizAttempt

from .helpers import client_for, make_course, make_user
from .test_calendar import parse

TODAY = dt.date(2026, 3, 2)


def schedule(topics, days=10, minutes=60, done=(), today=TODAY):
    exam = today + dt.timedelta(days=days)
    return study_plan.build_schedule(
        topics=[(t, w) for t, w in topics], start=today, exam_date=exam, daily_minutes=minutes, done=list(done)
    )


class SplitMinutesTests(SimpleTestCase):
    def test_sessions_add_up_to_the_budget(self):
        for total in (15, 20, 45, 60, 75, 90, 120, 480):
            parts = study_plan.split_minutes(total)
            self.assertEqual(sum(parts), total, total)
            self.assertTrue(all(p >= 10 for p in parts))
        self.assertEqual(study_plan.split_minutes(60), [30, 30])
        self.assertEqual(study_plan.split_minutes(5), [])


class GeneratorTests(SimpleTestCase):
    topics = [("Graphs", 1.0), ("Sorting", 3.0), ("Hashing", 1.0), ("Trees", 1.0)]

    def test_sessions_fill_every_day_before_the_exam_and_respect_daily_minutes(self):
        specs = schedule(self.topics, days=10, minutes=60)
        per_day = defaultdict(int)
        for s in specs:
            per_day[s.date] += s.duration_minutes
        self.assertEqual(sorted(per_day), [TODAY + dt.timedelta(days=i) for i in range(10)])
        self.assertTrue(all(total == 60 for total in per_day.values()))

    def test_is_deterministic_and_independent_of_input_order(self):
        a = schedule(self.topics)
        b = schedule(list(reversed(self.topics)))
        self.assertEqual(a, b)
        self.assertEqual(a, schedule(self.topics))

    def test_weak_topics_come_first_then_read_quiz_review(self):
        specs = schedule(self.topics, days=10, minutes=90)
        self.assertEqual((specs[0].kind, specs[0].topic), ("read", "Sorting"))
        order = [(s.kind, s.topic) for s in specs]
        for topic, _ in self.topics:
            read = order.index(("read", topic))
            quiz = order.index(("quiz", topic))
            review = order.index(("review", topic))
            self.assertLess(read, quiz)
            self.assertLess(quiz, review)

    def test_last_two_days_are_full_review(self):
        specs = schedule(self.topics, days=10)
        exam = TODAY + dt.timedelta(days=10)
        final = [s for s in specs if s.date >= exam - dt.timedelta(days=2)]
        self.assertTrue(final)
        self.assertTrue(all(s.topic.startswith(("Full review", "Mock exam", "Mixed quiz")) for s in final))
        self.assertIn("practice", {s.kind for s in final})
        earlier = [s for s in specs if s.date < exam - dt.timedelta(days=2)]
        self.assertFalse(any(s.topic.startswith("Full review") for s in earlier))

    def test_short_runway_ends_with_one_review_day(self):
        specs = schedule(self.topics, days=3)
        last = [s for s in specs if s.date == TODAY + dt.timedelta(days=2)]
        self.assertTrue(all(s.topic.startswith(("Full review", "Mock exam", "Mixed quiz")) for s in last))
        self.assertEqual(schedule(self.topics, days=1)[0].topic[:11], "Full review")

    def test_spare_capacity_repeats_weak_topics(self):
        specs = schedule([("Sorting", 3.0), ("Graphs", 1.0)], days=12, minutes=60)
        sorting = [s for s in specs if s.topic == "Sorting"]
        graphs = [s for s in specs if s.topic == "Graphs"]
        self.assertGreater(len(sorting), 3)
        self.assertGreaterEqual(len(sorting), len(graphs))

    def test_every_topic_is_read_when_there_is_room_for_it(self):
        five = [("A topic", 1.0), ("B topic", 1.0), ("C topic", 1.0), ("D topic", 1.0), ("E topic", 1.0)]
        specs = schedule(five, days=6, minutes=90)  # 4 learning days x 3 sessions
        reads = {s.topic for s in specs if s.kind == "read"}
        self.assertEqual(reads, {name for name, _ in five})

    def test_more_topics_than_time_keeps_the_weakest(self):
        many = [(f"Topic {i:02d}", 1.0) for i in range(40)] + [("Weak", 5.0)]
        specs = schedule(many, days=3, minutes=30)
        self.assertIn("Weak", {s.topic for s in specs})

    def test_done_work_is_not_scheduled_again_and_reduces_todays_budget(self):
        done = [study_plan.DoneWork(date=TODAY, kind="read", topic="Sorting", minutes=30)]
        specs = schedule(self.topics, days=10, minutes=60, done=done)
        self.assertNotIn(("read", "Sorting"), [(s.kind, s.topic) for s in specs])
        self.assertEqual(sum(s.duration_minutes for s in specs if s.date == TODAY), 30)

    def test_exam_today_or_past(self):
        today_exam = schedule(self.topics, days=0)
        self.assertTrue(today_exam and all(s.date == TODAY for s in today_exam))
        self.assertEqual(study_plan.build_schedule(
            topics=self.topics, start=TODAY, exam_date=TODAY - dt.timedelta(days=1), daily_minutes=60, done=[]
        ), [])


class TopicCollectionTests(TestCase):
    def setUp(self):
        self.user = make_user("alice")
        self.other = make_user("bob")
        self.course = make_course(self.user, "CSE-1")
        other_course = make_course(self.user, "OTHER-1")
        Document.objects.create(owner=self.user, course=self.course, title="Lecture 1", status="ready",
                                key_terms=["Big O", "Recursion"])
        Document.objects.create(owner=self.user, course=self.course, title="Draft", status="pending", key_terms=["Ignored"])
        Document.objects.create(owner=self.user, course=other_course, title="Other", status="ready", key_terms=["Elsewhere"])
        deck = FlashcardDeck.objects.create(user=self.user, course=self.course, title="Deck")
        Flashcard.objects.create(deck=deck, user=self.user, front="f", back="b", topic="Hash tables")
        quiz = Quiz.objects.create(user=self.user, course=self.course, title="Q")
        Question.objects.create(quiz=quiz, text="?", options=["a", "b"], topic="Sorting")
        QuizAttempt.objects.create(quiz=quiz, user=self.user, course=self.course, incorrect_topics=["Sorting", "recursion"])
        bob_course = make_course(self.other, "CSE-1")
        Document.objects.create(owner=self.other, course=bob_course, title="Bob", status="ready", key_terms=["Bob topic"])

    def test_collects_the_courses_topics_with_mistakes_weighted_higher(self):
        topics = study_plan.collect_topics(self.user, self.course)
        names = [name for name, _ in topics]
        self.assertEqual(set(names), {"Big O", "Recursion", "Hash tables", "Sorting"})
        self.assertEqual(names[:2], ["Recursion", "Sorting"])
        weights = dict(topics)
        self.assertGreater(weights["Sorting"], weights["Big O"])

    def test_without_material_falls_back_to_the_course(self):
        empty = make_course(self.user, "EMPTY-1", "Databases")
        self.assertEqual(study_plan.collect_topics(self.user, empty), [("Databases", 1.0)])


@mock.patch("apps.planner.study_plan.local_today", return_value=TODAY)
class StudyPlanApiTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = make_user("alice")
        self.other = make_user("bob")
        self.course = make_course(self.user, "CSE-1", "Algorithms")
        self.client = client_for(self.user)
        exam_at = timezone.make_aware(dt.datetime.combine(TODAY + dt.timedelta(days=7), dt.time(9, 0)))
        self.exam = Deadline.objects.create(user=self.user, course=self.course, title="Algorithms final", kind="exam", due_at=exam_at)

    def create(self, **body):
        return self.client.post("/api/study-plans/", body, format="json")

    def test_create_from_an_exam_deadline(self, _today):
        res = self.create(exam=str(self.exam.id), daily_minutes=60)
        self.assertEqual(res.status_code, 201, res.content)
        data = res.json()
        self.assertEqual(data["title"], "Algorithms final")
        self.assertEqual(data["exam_date"], str(TODAY + dt.timedelta(days=7)))
        self.assertEqual(data["course"], str(self.course.id))
        self.assertEqual(data["days_left"], 7)
        self.assertEqual(data["progress"]["total"], len(data["sessions"]))
        self.assertTrue(data["sessions"])
        self.assertEqual(data["sessions"][0]["date"], str(TODAY))
        self.assertEqual(data["sessions"][0]["link"], f"#/courses/{self.course.id}")

    def test_create_from_name_and_date(self, _today):
        res = self.create(title="Stats midterm", exam_date=str(TODAY + dt.timedelta(days=4)))
        self.assertEqual(res.status_code, 201, res.content)
        self.assertIsNone(res.json()["course"])
        self.assertEqual(res.json()["daily_minutes"], 60)

    def test_validation(self, _today):
        theirs = Deadline.objects.create(user=self.other, title="x", due_at=self.exam.due_at)
        their_course = make_course(self.other, "THEIRS")
        cases = [
            {},
            {"title": "No date"},
            {"title": "Past", "exam_date": str(TODAY - dt.timedelta(days=1))},
            {"title": "Far", "exam_date": str(TODAY + dt.timedelta(days=400))},
            {"exam": str(theirs.id)},
            {"title": "x", "exam_date": str(TODAY + dt.timedelta(days=3)), "course": str(their_course.id)},
            {"title": "x", "exam_date": str(TODAY + dt.timedelta(days=3)), "daily_minutes": 5},
            {"title": "x", "exam_date": str(TODAY + dt.timedelta(days=3)), "daily_minutes": 1000},
        ]
        for body in cases:
            self.assertEqual(self.create(**body).status_code, 400, body)
        self.assertFalse(StudyPlan.objects.exists())

    def test_other_users_plans_and_sessions_are_404(self, _today):
        plan_id = self.create(exam=str(self.exam.id)).json()["id"]
        session = StudySession.objects.filter(plan_id=plan_id).first()
        bob = client_for(self.other)
        self.assertEqual(bob.get(f"/api/study-plans/{plan_id}/").status_code, 404)
        self.assertEqual(bob.post(f"/api/study-plans/{plan_id}/regenerate/").status_code, 404)
        self.assertEqual(bob.patch(f"/api/study-plans/{plan_id}/", {"daily_minutes": 30}).status_code, 404)
        self.assertEqual(bob.delete(f"/api/study-plans/{plan_id}/").status_code, 404)
        self.assertEqual(bob.patch(f"/api/study-sessions/{session.id}/", {"done": True}).status_code, 404)
        self.assertEqual(bob.get("/api/study-plans/").json()["results"], [])
        self.assertEqual(bob.get("/api/study-plans/today/").json()["sessions"], [])
        self.assertIn(APIClient().get("/api/study-plans/").status_code, (401, 403))

    def test_checking_off_a_session(self, _today):
        plan_id = self.create(exam=str(self.exam.id)).json()["id"]
        session = StudySession.objects.filter(plan_id=plan_id).first()
        res = self.client.patch(f"/api/study-sessions/{session.id}/", {"done": True, "topic": "hacked"}, format="json")
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.json()["done"])
        self.assertIsNotNone(res.json()["done_at"])
        session.refresh_from_db()
        self.assertNotEqual(session.topic, "hacked")
        res = self.client.patch(f"/api/study-sessions/{session.id}/", {"done": False}, format="json")
        self.assertIsNone(res.json()["done_at"])
        plan = self.client.get(f"/api/study-plans/{plan_id}/").json()
        self.assertEqual(plan["progress"]["done"], 0)

    def test_regenerate_keeps_done_sessions(self, today_mock):
        plan_id = self.create(exam=str(self.exam.id), daily_minutes=60).json()["id"]
        first_two = list(StudySession.objects.filter(plan_id=plan_id).order_by("date", "order")[:2])
        for s in first_two:
            self.client.patch(f"/api/study-sessions/{s.id}/", {"done": True}, format="json")
        today_mock.return_value = TODAY + dt.timedelta(days=1)
        res = self.client.post(f"/api/study-plans/{plan_id}/regenerate/")
        self.assertEqual(res.status_code, 200, res.content)
        sessions = StudySession.objects.filter(plan_id=plan_id)
        for s in first_two:
            self.assertTrue(sessions.filter(id=s.id, done=True).exists())
        self.assertFalse(sessions.filter(date__gte=TODAY + dt.timedelta(days=1), done=True).exists())
        self.assertEqual(sessions.filter(date=TODAY + dt.timedelta(days=1)).count(), 2)
        # Material already read is not scheduled for reading again.
        done_reads = {(s.kind, s.topic) for s in first_two if s.kind == "read"}
        self.assertTrue(done_reads)
        new = {(s.kind, s.topic) for s in sessions.filter(done=False)}
        self.assertFalse(done_reads & new)

    def test_regenerate_is_deterministic(self, _today):
        plan_id = self.create(exam=str(self.exam.id)).json()["id"]

        def snapshot():
            return list(StudySession.objects.filter(plan_id=plan_id).order_by("date", "order")
                        .values_list("date", "order", "kind", "topic", "duration_minutes"))

        before = snapshot()
        self.client.post(f"/api/study-plans/{plan_id}/regenerate/")
        self.assertEqual(before, snapshot())

    def test_changing_daily_minutes_regenerates(self, _today):
        plan_id = self.create(exam=str(self.exam.id), daily_minutes=60).json()["id"]
        res = self.client.patch(f"/api/study-plans/{plan_id}/", {"daily_minutes": 120}, format="json")
        self.assertEqual(res.status_code, 200)
        total = sum(StudySession.objects.filter(plan_id=plan_id, date=TODAY).values_list("duration_minutes", flat=True))
        self.assertEqual(total, 120)

    def test_regenerate_after_the_exam_is_rejected(self, today_mock):
        plan_id = self.create(exam=str(self.exam.id)).json()["id"]
        today_mock.return_value = TODAY + dt.timedelta(days=30)
        self.assertEqual(self.client.post(f"/api/study-plans/{plan_id}/regenerate/").status_code, 400)

    def test_today(self, _today):
        self.create(exam=str(self.exam.id))
        res = self.client.get("/api/study-plans/today/")
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["date"], str(TODAY))
        self.assertTrue(data["sessions"])
        self.assertTrue(all(s["date"] == str(TODAY) for s in data["sessions"]))
        self.assertEqual(data["sessions"][0]["plan_title"], "Algorithms final")
        self.assertEqual(data["sessions"][0]["course_code"], "CSE-1")

    def test_calendar_feed_has_all_day_study_events(self, _today):
        plan_id = self.create(exam=str(self.exam.id)).json()["id"]
        feed = CalendarFeed.objects.create(user=self.user)
        with mock.patch("apps.planner.calendar_feed.timezone.now",
                        return_value=timezone.make_aware(dt.datetime.combine(TODAY, dt.time(8)))):
            body = APIClient().get(f"/api/calendar/{feed.token}.ics").content.decode()
        _, events = parse(body)
        days = [e for e in events if e["UID"][1].startswith("studyday-")]
        self.assertEqual(len(days), 7)
        first = days[0]
        self.assertEqual(first["UID"][1], f"studyday-{plan_id}-{TODAY:%Y%m%d}@studymate")
        self.assertEqual(first["DTSTART"], (["VALUE=DATE"], f"{TODAY:%Y%m%d}"))
        self.assertEqual(first["DTEND"], (["VALUE=DATE"], f"{TODAY + dt.timedelta(days=1):%Y%m%d}"))
        self.assertNotIn("VALARM", first)
