"""Regression tests for the issues found in the code review.

Each test here pins down one specific defect that was fixed, so that the fix
cannot silently regress.  The tests are grouped by the area they cover.
"""

from __future__ import annotations

import json
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from apps.courses.models import Course
from apps.documents.models import Document
from apps.quizzes.models import Flashcard, FlashcardDeck, Question, Quiz, QuizAttempt

User = get_user_model()


def make_pdf_bytes(text: str = "Retrieval Augmented Generation grounds model answers") -> bytes:
    """A valid one-page PDF with extractable text."""
    import io

    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen import canvas

    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=letter)
    pdf.setFont("Helvetica", 13)
    pdf.drawString(60, 740, text)
    pdf.setFont("Helvetica", 11)
    pdf.drawString(60, 715, "A vector database stores embeddings for similarity search.")
    pdf.showPage()
    pdf.save()
    return buffer.getvalue()


def make_pdf_bytes_with_a_blank_page(
    text: str = "Retrieval Augmented Generation grounds model answers",
) -> bytes:
    """A two-page PDF whose second page has no text on it."""
    import io

    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen import canvas

    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=letter)
    pdf.setFont("Helvetica", 13)
    pdf.drawString(60, 740, text)
    pdf.showPage()
    # ReportLab drops a trailing empty page, so the blank page is given a
    # white stroke: it is written to the file but carries no text.
    pdf.setStrokeColorRGB(1, 1, 1)
    pdf.line(10, 10, 20, 20)
    pdf.save()
    return buffer.getvalue()


# --------------------------------------------------------------------------
# Upload isolation: the uploaded file must not be publicly readable
# --------------------------------------------------------------------------
class PrivateUploadTests(TestCase):
    """Uploaded material may only be reached through an authenticated view."""

    def setUp(self):
        self.user = User.objects.create_user(
            username="uploader", email="uploader@test.com", password="StrongPass123!"
        )
        self.course = Course.objects.create(
            owner=self.user, code="CSE401", title="SD IV"
        )
        self.client.force_login(self.user)

    def _upload(self):
        payload = SimpleUploadedFile(
            "secret-notes.pdf", make_pdf_bytes(), content_type="application/pdf"
        )
        response = self.client.post(
            reverse("api:document-upload"),
            {"course": str(self.course.id), "file": payload},
            format="multipart",
        )
        self.assertEqual(response.status_code, 201, response.data)
        return Document.objects.get(pk=response.data["id"])

    def test_the_uploaded_file_is_not_under_media_root(self):
        from django.conf import settings

        document = self._upload()
        self.assertFalse(
            str(settings.MEDIA_ROOT) in document.file.path,
            "the upload landed under MEDIA_ROOT, where the debug static "
            "handler would publish it without authentication",
        )
        self.assertIn(str(settings.PRIVATE_UPLOAD_ROOT), document.file.path)

    def test_the_media_url_does_not_serve_the_upload(self):
        document = self._upload()
        guessed = "/media/" + document.file.name
        response = self.client.get(guessed)
        self.assertIn(response.status_code, (404, 302, 301))

    def test_the_download_endpoint_is_authenticated(self):
        document = self._upload()

        logged_out = self.client_class()
        response = logged_out.get(reverse("api:document-download", args=[document.id]))
        self.assertIn(response.status_code, (401, 302, 403))

    def test_the_download_endpoint_serves_the_owner(self):
        document = self._upload()
        response = self.client.get(reverse("api:document-download", args=[document.id]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertTrue(b"".join(response.streaming_content).startswith(b"%PDF-"))

    def test_another_student_cannot_download_the_file(self):
        document = self._upload()
        other = User.objects.create_user(
            username="other", email="other@test.com", password="StrongPass123!"
        )
        self.client.force_login(other)
        response = self.client.get(reverse("api:document-download", args=[document.id]))
        self.assertEqual(response.status_code, 404)


# --------------------------------------------------------------------------
# Course counts
# --------------------------------------------------------------------------
class CourseCountTests(TestCase):
    """``document_count``/``quiz_count`` are annotated in the list views.

    Django writes an annotation onto the instance with ``setattr``, so the
    model attribute has to have a setter; a read-only property would raise
    ``AttributeError`` the moment the annotated queryset was evaluated.
    """

    def setUp(self):
        self.user = User.objects.create_user(
            username="student", email="student@test.com", password="StrongPass123!"
        )
        self.course = Course.objects.create(
            owner=self.user, code="CSE401", title="SD IV"
        )

    def test_the_counts_fall_back_to_a_query(self):
        self.assertEqual(self.course.document_count, 0)
        self.assertEqual(self.course.quiz_count, 0)

    def test_an_annotation_overrides_the_property(self):
        from django.db.models import Count

        annotated = (
            Course.objects.filter(owner=self.user)
            .annotate(
                document_count=Count("documents", distinct=True),
                quiz_count=Count("quizzes", distinct=True),
            )
            .get(pk=self.course.pk)
        )
        self.assertEqual(annotated.document_count, 0)
        self.assertEqual(annotated.quiz_count, 0)

    def test_the_course_list_renders_the_counts(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("courses:list"))
        self.assertEqual(response.status_code, 200)

    def test_the_create_response_carries_the_counts(self):
        self.client.force_login(self.user)
        response = self.client.post(
            reverse("api:course-list"),
            {"code": "CSE402", "title": "SD V", "color": "teal"},
        )
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["document_count"], 0)
        self.assertEqual(response.data["quiz_count"], 0)

    def test_the_dashboard_annotates_the_courses(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("dashboard:home"))
        self.assertEqual(response.status_code, 200)


# --------------------------------------------------------------------------
# Quiz creation
# --------------------------------------------------------------------------
class QuizCreationTests(TestCase):
    """``Quiz.user`` is non-nullable, so creating a quiz has to set it."""

    def setUp(self):
        self.user = User.objects.create_user(
            username="student", email="student@test.com", password="StrongPass123!"
        )
        self.course = Course.objects.create(
            owner=self.user, code="CSE401", title="SD IV"
        )
        self.client.force_login(self.user)

    def test_creating_a_quiz_over_the_api_sets_the_owner(self):
        response = self.client.post(
            reverse("api:quiz-list"),
            {"course": str(self.course.id), "title": "My quiz", "difficulty": "medium"},
        )
        self.assertEqual(response.status_code, 201, response.data)
        quiz = Quiz.objects.get()
        self.assertEqual(quiz.user, self.user)

    def test_another_students_course_cannot_be_quizzed(self):
        other = User.objects.create_user(
            username="other", email="other@test.com", password="StrongPass123!"
        )
        other_course = Course.objects.create(owner=other, code="X1", title="Other")

        response = self.client.post(
            reverse("api:quiz-list"),
            {"course": str(other_course.id), "title": "Sneaky", "difficulty": "medium"},
        )
        self.assertEqual(response.status_code, 400, response.data)


# --------------------------------------------------------------------------
# Notes
# --------------------------------------------------------------------------
class NoteOwnershipTests(TestCase):
    """A note may only be built from the requester's own message or artefact."""

    def setUp(self):
        self.user = User.objects.create_user(
            username="student", email="student@test.com", password="StrongPass123!"
        )
        self.other = User.objects.create_user(
            username="other", email="other@test.com", password="StrongPass123!"
        )
        self.course = Course.objects.create(
            owner=self.user, code="CSE401", title="SD IV"
        )
        self.client.force_login(self.user)

    def test_a_note_cannot_be_saved_from_another_students_message(self):
        from apps.chat.models import ChatSession, Message

        other_course = Course.objects.create(owner=self.other, code="X1", title="Other")
        session = ChatSession.objects.create(user=self.other, course=other_course)
        message = Message.objects.create(
            session=session, role=Message.Role.ASSISTANT, content="Bob's answer"
        )

        response = self.client.post(
            reverse("api:note-from-message"), {"message": str(message.id)}
        )
        # The message does not belong to the requester, so it is reported as
        # missing rather than as somebody else's data.
        self.assertEqual(response.status_code, 404, response.data)

    def test_a_missing_message_is_rejected_not_a_crash(self):
        response = self.client.post(
            reverse("api:note-from-message"), {"message": "not-a-uuid"}
        )
        self.assertEqual(response.status_code, 400, response.data)

    def test_a_note_can_be_saved_from_the_owners_message(self):
        from apps.chat.models import ChatSession, Message

        session = ChatSession.objects.create(user=self.user, course=self.course)
        message = Message.objects.create(
            session=session, role=Message.Role.ASSISTANT, content="My answer"
        )

        response = self.client.post(
            reverse("api:note-from-message"), {"message": str(message.id)}
        )
        self.assertEqual(response.status_code, 201, response.data)


# --------------------------------------------------------------------------
# Flashcards
# --------------------------------------------------------------------------
class FlashcardScheduleTests(TestCase):
    """The interval index is the repetition count minus one.

    Using the repetition count directly skipped the first interval, so a card
    that was answered correctly once jumped straight to a two-day wait.
    """

    def setUp(self):
        self.user = User.objects.create_user(
            username="student", email="student@test.com", password="StrongPass123!"
        )
        self.course = Course.objects.create(
            owner=self.user, code="CSE401", title="SD IV"
        )
        self.deck = FlashcardDeck.objects.create(
            user=self.user, course=self.course, title="Deck"
        )
        self.card = Flashcard.objects.create(
            deck=self.deck, user=self.user, front="Q?", back="A."
        )

    def test_the_first_correct_answer_uses_the_first_interval(self):
        self.card.schedule(True)
        self.assertEqual(self.card.interval_days, 1)

    def test_the_second_correct_answer_uses_the_second_interval(self):
        self.card.schedule(True)
        first = self.card.interval_days
        self.card.schedule(True)
        self.assertGreaterEqual(self.card.interval_days, first)

    def test_a_missed_card_returns_to_the_first_interval(self):
        self.card.schedule(True)
        self.card.schedule(True)
        self.card.schedule(False)
        self.assertEqual(self.card.interval_days, 1)
        self.assertEqual(self.card.repetitions, 0)
        self.assertEqual(self.card.lapses, 1)

    def test_the_interval_grows_with_repeated_correct_answers(self):
        prev = 0
        for _ in range(3):
            self.card.schedule(True)
            self.assertGreaterEqual(self.card.interval_days, prev)
            prev = self.card.interval_days


# --------------------------------------------------------------------------
# Document processing
# --------------------------------------------------------------------------
@override_settings(CELERY_USE_BROKER=False, CELERY_TASK_ALWAYS_EAGER=True)
class DocumentProcessingTests(TestCase):
    """The processing task has to record when it finished."""

    def setUp(self):
        self.user = User.objects.create_user(
            username="student", email="student@test.com", password="StrongPass123!"
        )
        self.course = Course.objects.create(
            owner=self.user, code="CSE401", title="SD IV"
        )
        self.client.force_login(self.user)

    def test_processed_at_is_set_when_the_document_is_ready(self):
        payload = SimpleUploadedFile(
            "notes.pdf", make_pdf_bytes(), content_type="application/pdf"
        )
        response = self.client.post(
            reverse("api:document-upload"),
            {"course": str(self.course.id), "file": payload},
            format="multipart",
        )
        document = Document.objects.get(pk=response.data["id"])

        from apps.documents.tasks import process_document_task

        process_document_task(str(document.id))
        document.refresh_from_db()

        self.assertEqual(document.status, Document.Status.READY)
        self.assertIsNotNone(document.processed_at)


# --------------------------------------------------------------------------
# Throttling
# --------------------------------------------------------------------------
class ScopedThrottleTests(TestCase):
    """The scoped throttle has to resolve its rate at request time.

    DRF's ``SimpleRateThrottle.__init__`` reads the *class-level* scope
    when the throttle is constructed, so mutating ``self.scope`` later
    changes the cache key but leaves the rate at the default.  That made
    every scoped endpoint share one bucket.
    """

    def _request(self):
        from django.contrib.auth.models import AnonymousUser
        from django.test import RequestFactory

        request = RequestFactory().get("/")
        request.user = AnonymousUser()
        return request

    def test_the_rate_is_resolved_from_the_view(self):
        from apps.api.throttling import ScopedRateThrottle

        class View:
            throttle_scope = "chat"

        throttle = ScopedRateThrottle()
        throttle.allow_request(self._request(), View())
        self.assertEqual(throttle.scope, "chat")
        self.assertEqual(throttle.rate, "30/hour")

    def test_a_view_without_a_scope_falls_back_to_the_default(self):
        from apps.api.throttling import ScopedRateThrottle

        class View:
            pass

        throttle = ScopedRateThrottle()
        throttle.allow_request(self._request(), View())
        self.assertEqual(throttle.scope, "default")

    def test_the_generation_throttle_uses_its_own_rate(self):
        from apps.api.throttling import GenerationRateThrottle

        throttle = GenerationRateThrottle()
        self.assertEqual(throttle.scope, "generate")
        self.assertEqual(throttle.num_requests, 20)


# --------------------------------------------------------------------------
# Exports
# --------------------------------------------------------------------------
class EmptyExportTests(TestCase):
    """A table with no rows must not break the PDF renderer."""

    def setUp(self):
        self.user = User.objects.create_user(
            username="student", email="student@test.com", password="StrongPass123!"
        )
        self.client.force_login(self.user)

    def test_exporting_an_empty_note_list_works(self):
        response = self.client.get(reverse("exports:notes", args=["pdf"]))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.content.startswith(b"%PDF-"))

    def test_exporting_an_empty_note_list_as_docx_works(self):
        response = self.client.get(reverse("exports:notes", args=["docx"]))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.content.startswith(b"PK"))


# --------------------------------------------------------------------------
# Rate limiting
# --------------------------------------------------------------------------
class CredentialThrottleTests(TestCase):
    """A client must not be able to choose its own rate-limit bucket.

    DRF's ``get_ident`` returns the whole ``X-Forwarded-For`` header when
    ``NUM_PROXIES`` is not set, so a client that sent a new value with
    every request was given a new bucket every time and the limit never
    bit.  The login and register endpoints also had no limit of their own.
    """

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def _login(self, username="victim", forwarded=None):
        extra = {}
        if forwarded is not None:
            extra["HTTP_X_FORWARDED_FOR"] = forwarded
        return self.client.post(
            reverse("api:login"),
            data=json.dumps({"username": username, "password": "wrong"}),
            content_type="application/json",
            **extra,
        )

    def test_the_number_of_trusted_proxies_is_configured(self):
        from django.conf import settings

        self.assertEqual(settings.REST_FRAMEWORK.get("NUM_PROXIES"), 0)

    def test_rotating_the_forwarded_header_does_not_reset_the_limit(self):
        for index in range(20):
            response = self._login(forwarded=f"10.0.0.{index}")
            self.assertEqual(response.status_code, 401, response.data)

        response = self._login(forwarded="10.0.0.20")
        self.assertEqual(response.status_code, 429, response.data)
        self.assertEqual(response.data["error"]["code"], "rate_limited")

    def test_each_account_has_its_own_bucket(self):
        for index in range(20):
            self._login(username="victim", forwarded=f"10.0.0.{index}")

        # The first account is blocked ...
        self.assertEqual(self._login(username="victim").status_code, 429)
        # ... but another account is not.
        self.assertEqual(self._login(username="other").status_code, 401)

    def test_registering_is_limited_as_well(self):
        payload = json.dumps(
            {
                "username": "newuser",
                "email": "newuser@test.com",
                "password": "StrongPass123!",
            }
        )
        for _ in range(20):
            response = self.client.post(
                reverse("api:register"),
                data=payload,
                content_type="application/json",
            )
            self.assertIn(response.status_code, (201, 400), response.data)

        response = self.client.post(
            reverse("api:register"),
            data=payload,
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 429, response.data)


# --------------------------------------------------------------------------
# Weak topics
# --------------------------------------------------------------------------
class WeakTopicAggregationTests(TestCase):
    """The weak topics of all courses are merged by topic name.

    The dashboard used to list the topics of every course one after the
    other, so a topic the student struggled with in two courses appeared
    twice, and the number of queries grew with the number of attempts.
    """

    def setUp(self):
        self.user = User.objects.create_user(
            username="student", email="student@test.com", password="StrongPass123!"
        )
        self.courses = [
            Course.objects.create(owner=self.user, code=f"CSE40{index}", title=f"Course {index}")
            for index in range(2)
        ]
        self.client.force_login(self.user)

    def _attempt(self, course, topic, correct=False):
        quiz = Quiz.objects.create(
            user=self.user, course=course, title=f"Quiz for {course.code}"
        )
        question = Question.objects.create(
            quiz=quiz,
            text="What does Bayes' theorem state?",
            options=["A", "B"],
            correct_index=0,
            topic=topic,
        )
        QuizAttempt.objects.create(
            quiz=quiz,
            user=self.user,
            course=course,
            answers={str(question.id): 0 if correct else 1},
            score=0,
            total_points=1,
            correct_count=1 if correct else 0,
            question_count=1,
            percentage=100.0 if correct else 0.0,
        )
        return quiz

    def test_the_same_topic_in_two_courses_is_one_entry(self):
        from apps.dashboard.analytics import weak_topics_for

        self._attempt(self.courses[0], "Bayes' theorem", correct=False)
        self._attempt(self.courses[1], "Bayes' theorem", correct=False)

        topics = weak_topics_for(self.user)
        self.assertEqual(len(topics), 1)
        self.assertEqual(topics[0]["topic"], "Bayes' theorem")
        self.assertEqual(topics[0]["incorrect"], 2)

    def test_the_api_merges_the_topics_of_every_course(self):
        self._attempt(self.courses[0], "Bayes' theorem", correct=False)
        self._attempt(self.courses[1], "Bayes' theorem", correct=False)

        response = self.client.get(reverse("api:dashboard-weak-topics"))
        self.assertEqual(response.status_code, 200)
        topics = response.json()["topics"]
        self.assertEqual(len(topics), 1)
        self.assertEqual(topics[0]["incorrect"], 2)

    def test_the_number_of_queries_does_not_grow_with_the_attempts(self):
        from apps.dashboard.analytics import weak_topics_for

        self._attempt(self.courses[0], "Bayes' theorem", correct=False)
        with CaptureQueriesContext(connection) as few:
            weak_topics_for(self.user)

        for _ in range(4):
            self._attempt(self.courses[0], "Bayes' theorem", correct=False)
        with CaptureQueriesContext(connection) as many:
            weak_topics_for(self.user)

        self.assertEqual(
            len(few.captured_queries),
            len(many.captured_queries),
            "the weak topics cost more queries as the student answered more",
        )

    def test_the_mastery_endpoint_aggregates_every_course(self):
        self._attempt(self.courses[0], "Bayes' theorem", correct=False)
        self._attempt(self.courses[1], "Bayes' theorem", correct=True)

        response = self.client.get(reverse("api:dashboard-mastery"))
        self.assertEqual(response.status_code, 200)
        topics = response.json()["topics"]
        self.assertEqual(len(topics), 1)
        self.assertEqual(topics[0]["correct"], 1)
        self.assertEqual(topics[0]["incorrect"], 1)
        self.assertEqual(topics[0]["score"], 50)


# --------------------------------------------------------------------------
# Quiz time limit
# --------------------------------------------------------------------------
class QuizTimeLimitTests(TestCase):
    """The time limit of a quiz is enforced on the server.

    The limit used to exist only as a timer in the browser, so a student
    could send a smaller ``time_taken_seconds`` and have the attempt
    scored as if it had been answered in time.
    """

    def setUp(self):
        self.user = User.objects.create_user(
            username="student", email="student@test.com", password="StrongPass123!"
        )
        self.course = Course.objects.create(
            owner=self.user, code="CSE401", title="SD IV"
        )
        self.quiz = Quiz.objects.create(
            user=self.user,
            course=self.course,
            title="Timed quiz",
            time_limit_seconds=30,
        )
        self.question = Question.objects.create(
            quiz=self.quiz,
            text="What does Bayes' theorem state?",
            options=["A", "B"],
            correct_index=0,
            topic="Bayes' theorem",
        )
        self.client.force_login(self.user)

    def _submit(self, seconds):
        return self.client.post(
            reverse("api:quiz-submit", args=[self.quiz.id]),
            data=json.dumps(
                {
                    "answers": {str(self.question.id): 0},
                    "time_taken_seconds": seconds,
                }
            ),
            content_type="application/json",
        )

    def test_a_submission_in_time_is_accepted(self):
        response = self._submit(5)
        self.assertEqual(response.status_code, 201, response.data)

    def test_a_reported_time_beyond_the_limit_is_refused(self):
        response = self._submit(300)
        self.assertEqual(response.status_code, 409, response.data)
        self.assertEqual(response.data["error"]["code"], "time_limit_exceeded")
        self.assertEqual(QuizAttempt.objects.count(), 0)

    def test_the_servers_own_clock_is_used_when_the_quiz_was_opened(self):
        # The browser clock cannot be trusted, so the server uses the time
        # it stamped when the quiz page was served.
        session = self.client.session
        session["quiz_started_at"] = {
            str(self.quiz.id): (timezone.now() - timedelta(minutes=5)).isoformat()
        }
        session.save()

        response = self._submit(1)
        self.assertEqual(response.status_code, 409, response.data)
        self.assertEqual(response.data["error"]["code"], "time_limit_exceeded")

    def test_an_untimed_quiz_accepts_any_time(self):
        self.quiz.time_limit_seconds = 0
        self.quiz.save(update_fields=["time_limit_seconds"])

        response = self._submit(100000)
        self.assertEqual(response.status_code, 201, response.data)


# --------------------------------------------------------------------------
# The quiz clock
# --------------------------------------------------------------------------
class QuizClockTests(TestCase):
    """The browser and the server have to agree on when the attempt began.

    The server stamps the attempt and enforces the limit, so the countdown
    in the browser is anchored to that stamp.  Without this the two clocks
    drift apart by the page load time, and the server refuses the
    browser's own auto submit as being late.
    """

    def setUp(self):
        self.user = User.objects.create_user(
            username="student", email="student@test.com", password="StrongPass123!"
        )
        self.course = Course.objects.create(
            owner=self.user, code="CSE401", title="SD IV"
        )
        self.quiz = Quiz.objects.create(
            user=self.user,
            course=self.course,
            title="Timed quiz",
            time_limit_seconds=30,
        )
        Question.objects.create(
            quiz=self.quiz,
            text="What does Bayes' theorem state?",
            options=["A", "B"],
            correct_index=0,
            topic="Bayes' theorem",
        )
        self.client.force_login(self.user)

    def _take(self):
        return self.client.get(reverse("quizzes:take", args=[self.quiz.id]))

    def _submit(self, seconds=5):
        question = self.quiz.questions.first()
        return self.client.post(
            reverse("api:quiz-submit", args=[self.quiz.id]),
            data=json.dumps(
                {
                    "answers": {str(question.id): 0},
                    "time_taken_seconds": seconds,
                }
            ),
            content_type="application/json",
        )

    @staticmethod
    def _remaining(body: str) -> int:
        import re

        match = re.search(r"remaining:\s*(\d+)", body)
        assert match, "the page does not hand the remaining time to the browser"
        return int(match.group(1))

    def test_the_take_page_stamps_the_start_of_the_attempt(self):
        self._take()
        started = self.client.session.get("quiz_started_at") or {}
        self.assertIn(str(self.quiz.id), started)

    def test_the_countdown_is_anchored_to_the_server_clock(self):
        body = self._take().content.decode()
        self.assertIn("startTime:", body)
        self.assertIn("serverNow:", body)
        # The browser is told how much time is left, not the full limit, so
        # the two clocks start from the same point.
        self.assertGreaterEqual(self._remaining(body), 28)
        self.assertLessEqual(self._remaining(body), 30)

    def test_the_timer_is_shown_as_minutes_and_seconds(self):
        body = self._take().content.decode()
        self.assertIn("0:3", body)

    def test_reloading_the_page_does_not_hand_out_a_new_clock(self):
        self._take()

        session = self.client.session
        started = session.get("quiz_started_at") or {}
        started[str(self.quiz.id)] = (timezone.now() - timedelta(seconds=20)).isoformat()
        session["quiz_started_at"] = started
        session.save()

        body = self._take().content.decode()
        remaining = self._remaining(body)
        # The twenty seconds that had already gone by are not handed back.
        self.assertGreaterEqual(remaining, 8)
        self.assertLessEqual(remaining, 10)

    def test_a_finished_attempt_clears_the_clock(self):
        self._take()
        self._submit(5)

        started = self.client.session.get("quiz_started_at") or {}
        self.assertNotIn(str(self.quiz.id), started)

    def test_an_expired_attempt_gets_a_new_clock(self):
        self._take()

        session = self.client.session
        started = session.get("quiz_started_at") or {}
        started[str(self.quiz.id)] = (timezone.now() - timedelta(hours=2)).isoformat()
        session["quiz_started_at"] = started
        session.save()

        body = self._take().content.decode()
        # The old attempt had run out of time, so this is a fresh one.
        self.assertGreaterEqual(self._remaining(body), 28)


class MmssFilterTests(TestCase):
    """The quiz timer shows ``m:ss`` rather than a raw number of seconds."""

    def test_the_filter_formats_the_seconds(self):
        from apps.core.templatetags.sm_extras import mmss

        self.assertEqual(mmss(0), "0:00")
        self.assertEqual(mmss(9), "0:09")
        self.assertEqual(mmss(65), "1:05")
        self.assertEqual(mmss(600), "10:00")

    def test_the_filter_copes_with_nonsense(self):
        from apps.core.templatetags.sm_extras import mmss

        self.assertEqual(mmss(None), "0:00")
        self.assertEqual(mmss("abc"), "0:00")
        self.assertEqual(mmss(-5), "0:00")


# --------------------------------------------------------------------------
# API pagination
# --------------------------------------------------------------------------
class ApiPaginationTests(TestCase):
    """The list endpoints that grow without bound are paginated."""

    def setUp(self):
        self.user = User.objects.create_user(
            username="student", email="student@test.com", password="StrongPass123!"
        )
        self.course = Course.objects.create(
            owner=self.user, code="CSE401", title="SD IV"
        )
        self.client.force_login(self.user)

    def test_the_quiz_list_is_paginated(self):
        response = self.client.get(reverse("api:quiz-list"))
        self.assertEqual(response.status_code, 200)
        self.assertIn("results", response.json())

    def test_the_chat_list_is_paginated(self):
        response = self.client.get(reverse("api:chat-list"))
        self.assertEqual(response.status_code, 200)
        self.assertIn("results", response.json())

    def test_the_document_chunks_are_paginated(self):
        from apps.documents.tasks import process_document_task

        payload = SimpleUploadedFile(
            "notes.pdf", make_pdf_bytes(), content_type="application/pdf"
        )
        response = self.client.post(
            reverse("api:document-upload"),
            {"course": str(self.course.id), "file": payload},
            format="multipart",
        )
        document = Document.objects.get(pk=response.data["id"])
        process_document_task(str(document.id))

        response = self.client.get(
            reverse("api:document-chunks", args=[document.id])
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("results", response.json())


# --------------------------------------------------------------------------
# Document page count
# --------------------------------------------------------------------------
@override_settings(CELERY_USE_BROKER=False, CELERY_TASK_ALWAYS_EAGER=True)
class PageCountTests(TestCase):
    """The page count is the number of pages the document has.

    Only the pages that carry text were counted, so a 10-page PDF with
    three blank pages claimed to have seven pages while its citations
    pointed at page 9.
    """

    def setUp(self):
        self.user = User.objects.create_user(
            username="student", email="student@test.com", password="StrongPass123!"
        )
        self.course = Course.objects.create(
            owner=self.user, code="CSE401", title="SD IV"
        )
        self.client.force_login(self.user)

    def test_a_blank_page_is_still_counted(self):
        payload = SimpleUploadedFile(
            "notes.pdf",
            make_pdf_bytes_with_a_blank_page(),
            content_type="application/pdf",
        )
        response = self.client.post(
            reverse("api:document-upload"),
            {"course": str(self.course.id), "file": payload},
            format="multipart",
        )
        self.assertEqual(response.status_code, 201, response.data)
        document = Document.objects.get(pk=response.data["id"])

        from apps.documents.tasks import process_document_task

        process_document_task(str(document.id))
        document.refresh_from_db()

        self.assertEqual(document.status, Document.Status.READY)
        self.assertEqual(document.page_count, 2)


# --------------------------------------------------------------------------
# Text normalisation
# --------------------------------------------------------------------------
class WhitespaceTests(TestCase):
    """Invisible characters have to be removed from the extracted text.

    A non-breaking space and a zero-width space both survive PDF text
    extraction and neither is matched by the whitespace pattern, so they
    ended up in the stored chunks.
    """

    def test_a_non_breaking_space_becomes_a_space(self):
        from apps.core.utils import normalize_whitespace

        self.assertEqual(normalize_whitespace("in the end"), "in the end")

    def test_a_zero_width_space_is_removed(self):
        from apps.core.utils import normalize_whitespace

        self.assertEqual(normalize_whitespace("in the​ end"), "in the end")
