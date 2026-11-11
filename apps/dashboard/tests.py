"""Tests for the dashboard analytics.

The activity chart buckets events by the local date, so the window it
reads has to start at local midnight as well; otherwise the oldest day
is cut short and its events are dropped.
"""

from __future__ import annotations

from datetime import datetime, time, timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.core.models import UsageEvent
from apps.core.navigation import SESSION_KEY
from apps.courses.models import Course
from apps.quizzes.models import Flashcard, FlashcardDeck

User = get_user_model()


class ActivitySeriesTests(TestCase):
    """The activity window has to start at local midnight."""

    def setUp(self):
        self.user = User.objects.create_user(
            username="student", email="student@test.com", password="StrongPass123!"
        )
        self.course = Course.objects.create(
            owner=self.user, code="CSE401", title="Software Development IV"
        )

    def _event_at(self, moment) -> UsageEvent:
        event = UsageEvent.objects.create(
            user=self.user,
            course=self.course,
            event_type=UsageEvent.EventType.LOGIN,
            description="Signed in",
        )
        # ``created_at`` is auto-set, so it is written back explicitly to
        # place the event on the day under test.
        UsageEvent.objects.filter(pk=event.pk).update(created_at=moment)
        return event

    def test_the_oldest_day_covers_a_whole_local_day(self):
        from apps.dashboard.analytics import activity_series

        today = timezone.localdate()
        oldest = today - timedelta(days=29)

        # An event a minute after local midnight of the oldest day has to
        # be counted.  A UTC-based window would start several hours later
        # and drop it.
        moment = timezone.make_aware(
            datetime.combine(oldest, time.min) + timedelta(minutes=1),
            timezone.get_current_timezone(),
        )
        self._event_at(moment)

        series = activity_series(self.user, days=30)

        self.assertEqual(len(series), 30)
        first = series[0]
        self.assertEqual(first["date"], oldest.strftime("%Y-%m-%d"))
        self.assertEqual(
            first["count"], 1, "the oldest bucket did not cover the whole local day"
        )

    def test_the_series_covers_every_day_up_to_today(self):
        from apps.dashboard.analytics import activity_series

        series = activity_series(self.user, days=30)
        self.assertEqual(len(series), 30)
        self.assertEqual(
            series[-1]["date"], timezone.localdate().strftime("%Y-%m-%d")
        )


class CourseDashboardTests(TestCase):
    """The course-scoped dashboard has to report the real due-card count."""

    def setUp(self):
        self.user = User.objects.create_user(
            username="student", email="student@test.com", password="StrongPass123!"
        )
        self.course = Course.objects.create(
            owner=self.user, code="CSE401", title="Software Development IV"
        )
        self.other_course = Course.objects.create(
            owner=self.user, code="CSE402", title="Software Development V"
        )

    def _card(self, course, due: bool) -> Flashcard:
        deck = FlashcardDeck.objects.create(
            user=self.user, course=course, title="Deck"
        )
        return Flashcard.objects.create(
            deck=deck,
            user=self.user,
            front="What is RAG?",
            back="Retrieval Augmented Generation.",
            next_review_at=timezone.now() - timedelta(days=1)
            if due
            else timezone.now() + timedelta(days=1),
        )

    def test_the_course_dashboard_reports_the_due_cards(self):
        self._card(self.course, due=True)
        self._card(self.course, due=True)
        self._card(self.course, due=False)
        # A card of another course must not be counted here.
        self._card(self.other_course, due=True)

        self.client.force_login(self.user)
        response = self.client.get(reverse("dashboard:course", args=[self.course.id]))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["due_cards"], 2)


class ActiveCourseSwitcherTests(TestCase):
    """The course switcher in the top bar.

    The switcher is the one place where a student names a course, so it
    has to refuse a course that is not theirs and it must not be turned
    into an open redirect by the ``next`` field.
    """

    def setUp(self):
        self.user = User.objects.create_user(
            username="student", email="student@test.com", password="StrongPass123!"
        )
        self.other = User.objects.create_user(
            username="other", email="other@test.com", password="StrongPass123!"
        )
        self.course = Course.objects.create(
            owner=self.user, code="CSE401", title="Software Development IV"
        )
        self.foreign = Course.objects.create(
            owner=self.other, code="CSE499", title="Somebody Else's Course"
        )
        self.client.force_login(self.user)

    def test_switching_to_an_owned_course_remembers_it(self):
        response = self.client.post(
            reverse("dashboard:set-active-course"),
            {"course": str(self.course.id), "next": reverse("exports:material")},
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.client.session[SESSION_KEY], str(self.course.id))

    def test_switching_to_nothing_clears_the_course(self):
        self.client.post(
            reverse("dashboard:set-active-course"),
            {"course": str(self.course.id), "next": reverse("exports:material")},
        )

        self.client.post(
            reverse("dashboard:set-active-course"),
            {"course": "", "next": reverse("exports:material")},
        )

        self.assertNotIn(SESSION_KEY, self.client.session)

    def test_another_students_course_is_refused(self):
        response = self.client.post(
            reverse("dashboard:set-active-course"),
            {"course": str(self.foreign.id), "next": reverse("exports:material")},
        )

        self.assertEqual(response.status_code, 302)
        self.assertNotIn(SESSION_KEY, self.client.session)

    def test_the_switcher_returns_to_the_page_it_was_used_on(self):
        response = self.client.post(
            reverse("dashboard:set-active-course"),
            {"course": str(self.course.id), "next": "/courses/?q=os"},
        )

        self.assertEqual(response["Location"], "/courses/?q=os")

    def test_an_external_redirect_target_is_refused(self):
        """The ``next`` field must not become an open redirect."""
        response = self.client.post(
            reverse("dashboard:set-active-course"),
            {"course": str(self.course.id), "next": "https://example.com/evil"},
        )

        self.assertEqual(response["Location"], reverse("dashboard:home"))

    def test_a_protocol_relative_redirect_target_is_refused(self):
        response = self.client.post(
            reverse("dashboard:set-active-course"),
            {"course": str(self.course.id), "next": "//example.com/evil"},
        )

        self.assertEqual(response["Location"], reverse("dashboard:home"))

    def test_the_switcher_only_accepts_a_post(self):
        response = self.client.get(reverse("dashboard:set-active-course"))

        self.assertEqual(response.status_code, 405)


class AdminConsoleTests(TestCase):
    """The platform console.

    The console reads the whole platform, so it is the one page of the
    application that a student must not be able to open.  Everything else
    about it is about being useful: the numbers have to be the real ones,
    and the two states that need a human - a document that failed and a
    material that is not searchable - have to be visible.
    """

    def setUp(self):
        self.student = User.objects.create_user(
            username="student", email="student@test.com", password="StrongPass123!"
        )
        self.other_student = User.objects.create_user(
            username="other", email="other@test.com", password="StrongPass123!"
        )
        self.admin = User.objects.create_user(
            username="platform-admin",
            email="admin@test.com",
            password="StrongPass123!",
            role=User.Role.ADMIN,
        )
        self.course = Course.objects.create(
            owner=self.student, code="CSE401", title="Software Development IV"
        )
        self.foreign_course = Course.objects.create(
            owner=self.other_student, code="CSE499", title="Another Student"
        )

    def test_a_student_cannot_open_the_console(self):
        self.client.force_login(self.student)

        response = self.client.get(reverse("dashboard:admin-console"))

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response["Location"], reverse("dashboard:home"))

    def test_an_anonymous_visitor_is_sent_to_the_login_page(self):
        response = self.client.get(reverse("dashboard:admin-console"))

        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("accounts:login"), response["Location"])

    def test_an_administrator_sees_the_console(self):
        self.client.force_login(self.admin)

        response = self.client.get(reverse("dashboard:admin-console"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Platform console")
        self.assertContains(response, "Document pipeline")

    def test_the_console_counts_the_whole_platform(self):
        """A student is not invisible from the console."""
        self.client.force_login(self.admin)

        response = self.client.get(reverse("dashboard:admin-console"))

        counters = {entry["key"]: entry for entry in response.context["counters"]}
        self.assertEqual(counters["students"]["value"], 2)
        self.assertEqual(counters["courses"]["value"], 2)

    def test_a_failed_document_is_listed_with_its_message(self):
        from apps.documents.models import Document

        document = Document.objects.create(
            owner=self.student,
            course=self.course,
            title="Broken slides",
            original_filename="broken.pdf",
            file="documents/broken.pdf",
            file_type="pdf",
            status=Document.Status.FAILED,
            status_message="The file could not be read.",
        )

        self.client.force_login(self.admin)
        response = self.client.get(reverse("dashboard:admin-console"))

        self.assertEqual(response.context["pipeline"]["failed"], 1)
        self.assertIn(document, response.context["failed_documents"])
        self.assertContains(response, "The file could not be read.")

    def test_the_console_reports_the_refusals(self):
        from apps.chat.models import ChatSession, Message

        session = ChatSession.objects.create(user=self.student, course=self.course)
        Message.objects.create(
            session=session,
            role=Message.Role.ASSISTANT,
            content="I could not find that in your material.",
            answer_status=Message.AnswerStatus.NOT_FOUND,
        )
        Message.objects.create(
            session=session,
            role=Message.Role.ASSISTANT,
            content="Here is the answer.",
            answer_status=Message.AnswerStatus.GROUNDED,
        )

        self.client.force_login(self.admin)
        response = self.client.get(reverse("dashboard:admin-console"))

        refusals = response.context["refusals"]
        self.assertEqual(refusals["answers"], 2)
        self.assertEqual(refusals["refused"], 1)
        self.assertEqual(refusals["percent_refused"], 50)

    def test_the_console_reports_the_health_of_the_platform(self):
        self.client.force_login(self.admin)

        response = self.client.get(reverse("dashboard:admin-console"))

        health = response.context["health"]
        self.assertIn("database", [check["key"] for check in health["checks"]])
        self.assertIn("vector_store", [check["key"] for check in health["checks"]])

    def test_the_pipeline_adds_up_the_pages_and_the_chunks(self):
        """The pipeline reports the *sum* over the documents, not the count."""
        from apps.documents.models import Document

        for pages, chunks in ((42, 310), (8, 60)):
            Document.objects.create(
                owner=self.student,
                course=self.course,
                title="Lecture",
                original_filename="lecture.pdf",
                file="documents/lecture.pdf",
                file_type="pdf",
                status=Document.Status.READY,
                page_count=pages,
                chunk_count=chunks,
            )

        self.client.force_login(self.admin)
        response = self.client.get(reverse("dashboard:admin-console"))

        pipeline = response.context["pipeline"]
        self.assertEqual(pipeline["total"], 2)
        self.assertEqual(pipeline["pages"], 50)
        self.assertEqual(pipeline["chunks"], 370)
        self.assertEqual(pipeline["percent_ready"], 100)

    def test_the_console_ranks_the_students_by_their_questions(self):
        from apps.chat.models import ChatSession, Message

        session = ChatSession.objects.create(user=self.student, course=self.course)
        for _ in range(3):
            Message.objects.create(
                session=session, role=Message.Role.USER, content="What is RAG?"
            )

        self.client.force_login(self.admin)
        response = self.client.get(reverse("dashboard:admin-console"))

        students = response.context["top_students"]
        self.assertEqual(len(students), 1)
        self.assertEqual(students[0]["user"], self.student)
        self.assertEqual(students[0]["questions"], 3)
        self.assertEqual(students[0]["recent_questions"], 3)
        self.assertEqual(students[0]["courses"], 1)
