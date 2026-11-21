"""API integration tests.

These exercise the REST API end to end against a real (temporary) database
and a real ChromaDB collection, including the isolation guarantees.
"""

from __future__ import annotations

import os
import tempfile
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from rest_framework.test import APIClient, APITransactionTestCase

from apps.ai_engine.models import GeneratedArtifact
from apps.ai_engine.vector_store import VectorStore
from apps.chat.models import ChatSession, Message
from apps.courses.models import Course
from apps.documents.models import Document

User = get_user_model()


def make_pdf_bytes() -> bytes:
    """A valid one-page PDF with extractable text.

    Built with reportlab rather than hand-written bytes so the fixture is a
    genuine PDF that pypdf can parse and extract text from.
    """
    import io

    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen import canvas

    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=letter)
    pdf.setFont("Helvetica", 14)
    pdf.drawString(72, 720, "Retrieval Augmented Generation grounds answers")
    pdf.setFont("Helvetica", 11)
    pdf.drawString(72, 690, "Vector databases store embeddings for similarity search.")
    pdf.drawString(72, 670, "Cosine similarity ranks the most relevant passages.")
    pdf.drawString(72, 650, "Chunking splits a document into overlapping fragments.")
    pdf.showPage()
    pdf.save()
    return buffer.getvalue()


@override_settings(CELERY_USE_BROKER=False, CELERY_TASK_ALWAYS_EAGER=True)
class APITestCase(TestCase):
    """Base class that gives each test a clean user, course and document.

    The broker is disabled so uploads are processed inline rather than
    waiting for a Redis connection that is not there.
    """

    def setUp(self):
        self.client = APIClient()
        self.user = User.objects.create_user(
            username="alice", email="alice@test.com", password="StrongPass123!"
        )
        self.other = User.objects.create_user(
            username="bob", email="bob@test.com", password="StrongPass123!"
        )
        self.course = Course.objects.create(
            owner=self.user, code="CSE401", title="Software Development IV"
        )
        self.other_course = Course.objects.create(
            owner=self.other, code="CSE402", title="Other Course"
        )
        self.client.force_authenticate(self.user)

    def upload_document(self, course=None, filename="notes.pdf", client=None):
        """Upload and index a document, returning it."""
        course = course or self.course
        client = client or self.client
        payload = SimpleUploadedFile(
            filename,
            make_pdf_bytes(),
            content_type="application/pdf",
        )
        response = client.post(
            reverse("api:document-upload"),
            {"course": str(course.id), "title": "Lecture notes", "file": payload},
            format="multipart",
        )
        self.assertEqual(response.status_code, 201, response.data)

        document = Document.objects.get(pk=response.data["id"])

        # Run the pipeline inline so the document is indexed.
        from apps.documents.tasks import process_document_task

        process_document_task(str(document.id))
        document.refresh_from_db()
        return document


class AuthenticationTests(APITestCase):
    def test_register_creates_user_and_returns_token(self):
        client = APIClient()
        response = client.post(
            reverse("api:register"),
            {
                "username": "newbie",
                "email": "newbie@test.com",
                "password": "AnotherStrongPass1!",
                "password_confirm": "AnotherStrongPass1!",
                "full_name": "New Bie",
                "accept_terms": True,
            },
        )
        self.assertEqual(response.status_code, 201, response.data)
        self.assertIn("token", response.data)
        self.assertTrue(User.objects.filter(username="newbie").exists())

    def test_register_rejects_mismatched_passwords(self):
        client = APIClient()
        response = client.post(
            reverse("api:register"),
            {
                "username": "mismatch",
                "email": "mismatch@test.com",
                "password": "StrongPass123!",
                "password_confirm": "Different123!",
            },
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("password_confirm", response.data)

    def test_register_rejects_weak_password(self):
        client = APIClient()
        response = client.post(
            reverse("api:register"),
            {
                "username": "weak",
                "email": "weak@test.com",
                "password": "123",
                "password_confirm": "123",
            },
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("password", response.data)

    def test_login_with_wrong_password_fails(self):
        client = APIClient()
        response = client.post(
            reverse("api:login"),
            {"username": "alice", "password": "wrong-password"},
        )
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.data["error"]["code"], "invalid_credentials")

    def test_login_succeeds(self):
        client = APIClient()
        response = client.post(
            reverse("api:login"),
            {"username": "alice", "password": "StrongPass123!"},
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertIn("token", response.data)

    def test_unauthenticated_request_is_rejected(self):
        client = APIClient()
        response = client.get(reverse("api:course-list"))
        self.assertEqual(response.status_code, 401)

    def test_profile_returns_current_user(self):
        response = self.client.get(reverse("api:profile"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["username"], "alice")


@override_settings(CELERY_USE_BROKER=False, CELERY_TASK_ALWAYS_EAGER=True)
class TransactionalAPITestCase(TransactionTestCase):
    """Transactional variant of APITestCase for tests that need on_commit hooks."""

    def setUp(self):
        self.client = APIClient()
        self.user = User.objects.create_user(
            username="alice", email="alice@test.com", password="StrongPass123!"
        )
        self.other = User.objects.create_user(
            username="bob", email="bob@test.com", password="StrongPass123!"
        )
        self.course = Course.objects.create(
            owner=self.user, code="CSE401", title="Software Development IV"
        )
        self.other_course = Course.objects.create(
            owner=self.other, code="CSE402", title="Other Course"
        )
        self.client.force_authenticate(self.user)

    def upload_document(self, course=None, filename="notes.pdf", client=None):
        course = course or self.course
        client = client or self.client
        payload = SimpleUploadedFile(
            filename,
            make_pdf_bytes(),
            content_type="application/pdf",
        )
        response = client.post(
            reverse("api:document-upload"),
            {"course": str(course.id), "title": "Lecture notes", "file": payload},
            format="multipart",
        )
        self.assertEqual(response.status_code, 201, response.data)
        return Document.objects.get(pk=response.data["id"])


class CourseTests(TransactionalAPITestCase):
    def test_list_only_returns_own_courses(self):
        response = self.client.get(reverse("api:course-list"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data), 1)
        self.assertEqual(response.data[0]["code"], "CSE401")
        self.assertEqual(response.data[0]["document_count"], 0)
        self.assertEqual(response.data[0]["quiz_count"], 0)

    def test_create_course(self):
        response = self.client.post(
            reverse("api:course-list"),
            {"code": "math101", "title": "Mathematics", "description": "Maths"},
        )
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["code"], "MATH101")

    def test_duplicate_code_rejected(self):
        response = self.client.post(
            reverse("api:course-list"),
            {"code": "CSE401", "title": "Duplicate"},
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("code", response.data)

    def test_cannot_read_another_users_course(self):
        response = self.client.get(
            reverse("api:course-detail", args=[str(self.other_course.id)])
        )
        self.assertEqual(response.status_code, 404)

    def test_cannot_delete_another_users_course(self):
        response = self.client.delete(
            reverse("api:course-detail", args=[str(self.other_course.id)])
        )
        self.assertEqual(response.status_code, 404)
        self.assertTrue(Course.objects.filter(pk=self.other_course.id).exists())

    def test_a_row_added_while_the_course_is_deleted_does_not_fail_the_delete(self):
        # The course page's tutor opens its chat in another tab at the moment the course is
        # deleted: the database refuses the first delete (a new row points at the course).
        from django.db import IntegrityError

        real_delete = Course.delete
        calls = []

        def racing_delete(course, *args, **kwargs):
            calls.append(1)
            if len(calls) == 1:
                ChatSession.objects.create(user=self.user, course=course, title="Course tutor")
                raise IntegrityError(1451, "Cannot delete or update a parent row: a foreign key constraint fails")
            return real_delete(course, *args, **kwargs)

        with mock.patch.object(Course, "delete", racing_delete):
            response = self.client.delete(reverse("api:course-detail", args=[str(self.course.id)]))
        self.assertEqual(response.status_code, 204)
        self.assertEqual(len(calls), 2)
        self.assertFalse(Course.objects.filter(pk=self.course.id).exists())
        # The chat that raced the delete went with the course (on_delete=CASCADE).
        self.assertFalse(ChatSession.objects.filter(course_id=self.course.id).exists())

    def test_statistics_are_scoped_to_the_user(self):
        response = self.client.get(
            reverse("api:course-statistics", args=[str(self.course.id)])
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["documents"], 0)

    def test_deleting_a_course_removes_its_files_and_vectors(self):
        """A course delete has to clean up what the cascade does not."""
        from apps.ai_engine.vector_store import VectorStore

        document = self.upload_document()
        store = VectorStore()
        self.assertGreater(store.count_for_document(str(document.id)), 0)
        file_name = document.file.name
        self.assertTrue(document.file.storage.exists(file_name))

        response = self.client.delete(
            reverse("api:course-detail", args=[str(self.course.id)])
        )

        self.assertEqual(response.status_code, 204)
        self.assertFalse(Course.objects.filter(pk=self.course.id).exists())
        self.assertEqual(
            store.count_for_document(str(document.id)),
            0,
            "the course's vectors were left behind in the index",
        )
        self.assertFalse(
            document.file.storage.exists(file_name),
            "the course's uploaded file was left behind in storage",
        )


class DocumentTests(APITestCase):
    def test_upload_creates_document(self):
        response = self.client.post(
            reverse("api:document-upload"),
            {
                "course": str(self.course.id),
                "title": "Lecture notes",
                "file": SimpleUploadedFile(
                    "notes.pdf", make_pdf_bytes(), content_type="application/pdf"
                ),
            },
            format="multipart",
        )
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["file_type"], "pdf")

    def test_upload_rejects_unsupported_extension(self):
        response = self.client.post(
            reverse("api:document-upload"),
            {
                "course": str(self.course.id),
                "file": SimpleUploadedFile(
                    "malware.exe", b"MZ\x90\x00", content_type="application/octet-stream"
                ),
            },
            format="multipart",
        )
        self.assertEqual(response.status_code, 400)

    def test_upload_rejects_fake_pdf(self):
        """A file whose contents are not a PDF must be rejected."""
        response = self.client.post(
            reverse("api:document-upload"),
            {
                "course": str(self.course.id),
                "file": SimpleUploadedFile(
                    "fake.pdf", b"this is definitely not a pdf", content_type="application/pdf"
                ),
            },
            format="multipart",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("error", response.data)

    def test_upload_rejects_another_users_course(self):
        response = self.client.post(
            reverse("api:document-upload"),
            {
                "course": str(self.other_course.id),
                "file": SimpleUploadedFile(
                    "notes.pdf", make_pdf_bytes(), content_type="application/pdf"
                ),
            },
            format="multipart",
        )
        self.assertEqual(response.status_code, 400)

    def test_list_only_returns_own_documents(self):
        self.upload_document()
        response = self.client.get(reverse("api:document-list"))
        self.assertEqual(response.status_code, 200)
        results = response.data.get("results", response.data)
        self.assertEqual(len(results), 1)

    def test_cannot_read_another_users_document(self):
        """A document owned by another student must not be readable."""
        other_client = APIClient()
        other_client.force_authenticate(self.other)

        # The other student uploads their own document.
        other_client.post(
            reverse("api:document-upload"),
            {
                "course": str(self.other_course.id),
                "title": "Bob's notes",
                "file": SimpleUploadedFile(
                    "bob.pdf", make_pdf_bytes(), content_type="application/pdf"
                ),
            },
            format="multipart",
        )
        document = Document.objects.filter(owner=self.other).first()
        self.assertIsNotNone(document)

        response = other_client.get(
            reverse("api:document-detail", args=[str(document.id)])
        )
        self.assertEqual(response.status_code, 200)

        # The first student must not be able to read it.
        response = self.client.get(
            reverse("api:document-detail", args=[str(document.id)])
        )
        self.assertEqual(response.status_code, 404)

    def test_status_reports_progress(self):
        document = self.upload_document()
        response = self.client.get(
            reverse("api:document-status", args=[str(document.id)])
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn(response.data["status"], {"ready", "processing", "pending"})

    def test_delete_removes_document(self):
        document = self.upload_document()
        response = self.client.delete(
            reverse("api:document-remove", args=[str(document.id)])
        )
        self.assertEqual(response.status_code, 204)
        self.assertFalse(Document.objects.filter(pk=document.id).exists())


class ClipApiTests(APITestCase):
    """POST /api/documents/clip/ turns a web page into a TXT document."""

    PAGE_BODY = "Photosynthesis converts light energy into chemical energy. " * 6

    def clip(self, course_id, url="https://example.com/notes"):
        return self.client.post(
            reverse("api:document-clip"),
            {"course": course_id, "url": url},
            format="json",
        )

    def test_clip_creates_a_txt_document_in_the_course(self):
        from unittest import mock

        with mock.patch(
            "apps.documents.clip_views._fetch_text",
            return_value=("Photosynthesis basics", self.PAGE_BODY),
        ) as fetch:
            response = self.clip(str(self.course.id))

        self.assertEqual(response.status_code, 201, response.data)
        fetch.assert_called_once_with("https://example.com/notes")
        document = Document.objects.get(pk=response.data["id"])
        self.assertEqual(document.course, self.course)
        self.assertEqual(document.owner, self.user)
        self.assertEqual(document.file_type, "txt")
        self.assertEqual(document.title, "Photosynthesis basics")

    def test_clip_refuses_another_users_course_without_fetching(self):
        from unittest import mock

        with mock.patch("apps.documents.clip_views._fetch_text") as fetch:
            response = self.clip(str(self.other_course.id))

        self.assertEqual(response.status_code, 400)
        fetch.assert_not_called()
        self.assertFalse(Document.objects.filter(course=self.other_course).exists())

    def test_clip_rejects_a_malformed_course_id(self):
        response = self.clip("not-a-uuid")
        self.assertEqual(response.status_code, 400)

    def test_clip_reports_fetch_errors_as_400(self):
        from unittest import mock

        with mock.patch(
            "apps.documents.clip_views._fetch_text",
            side_effect=ValueError("Unsupported content type: application/pdf"),
        ):
            response = self.clip(str(self.course.id))

        self.assertEqual(response.status_code, 400)
        self.assertIn("Unsupported content type", response.data["error"]["message"])

    def test_clip_rejects_pages_without_enough_text(self):
        from unittest import mock

        with mock.patch(
            "apps.documents.clip_views._fetch_text", return_value=("Empty", "too short")
        ):
            response = self.clip(str(self.course.id))

        self.assertEqual(response.status_code, 400)
        self.assertEqual(Document.objects.filter(course=self.course).count(), 0)

    def test_clip_blocks_loopback_hosts(self):
        # No mock: the real SSRF guard must refuse before any request is made.
        response = self.clip(str(self.course.id), url="http://127.0.0.1:8000/admin/")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(Document.objects.filter(course=self.course).count(), 0)


class ChatTests(APITestCase):
    def setUp(self):
        super().setUp()
        self.document = self.upload_document()
        self.session = ChatSession.objects.create(
            user=self.user, course=self.course, title="Test session"
        )

    def test_ask_returns_answer_with_citations(self):
        response = self.client.post(
            reverse("api:chat-ask", args=[str(self.session.id)]),
            {"question": "What does the material say about grounding?", "course": str(self.course.id)},
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertIn("answer", response.data)
        self.assertTrue(response.data["answer"]["content"])

    def test_question_is_stored(self):
        self.client.post(
            reverse("api:chat-ask", args=[str(self.session.id)]),
            {"question": "What is RAG?", "course": str(self.course.id)},
        )
        self.assertTrue(
            Message.objects.filter(session=self.session, role="user").exists()
        )

    def test_the_sessions_answer_style_is_used_when_the_request_names_none(self):
        """The stored preference has to win over the serializer default.

        The serializer field carries a default, so the value was always
        present in the validated data and the session's own setting was
        never reached.
        """
        self.session.answer_style = "detailed"
        self.session.save(update_fields=["answer_style", "updated_at"])

        response = self.client.post(
            reverse("api:chat-ask", args=[str(self.session.id)]),
            {"question": "What is RAG?", "course": str(self.course.id)},
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["answer"]["answer_style"], "detailed")

    def test_the_sessions_language_is_used_when_the_request_names_none(self):
        self.session.language = "bn"
        self.session.save(update_fields=["language", "updated_at"])

        response = self.client.post(
            reverse("api:chat-ask", args=[str(self.session.id)]),
            {"question": "What is RAG?", "course": str(self.course.id)},
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["answer"]["language"], "bn")

    def test_an_explicit_style_overrides_the_sessions_one(self):
        self.session.answer_style = "detailed"
        self.session.save(update_fields=["answer_style", "updated_at"])

        response = self.client.post(
            reverse("api:chat-ask", args=[str(self.session.id)]),
            {
                "question": "What is RAG?",
                "course": str(self.course.id),
                "answer_style": "exam",
            },
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["answer"]["answer_style"], "exam")

    def test_cannot_ask_about_another_users_course(self):
        response = self.client.post(
            reverse("api:chat-ask", args=[str(self.session.id)]),
            {"question": "Hello", "course": str(self.other_course.id)},
        )
        self.assertEqual(response.status_code, 400)

    def test_cannot_use_another_users_session(self):
        other_client = APIClient()
        other_client.force_authenticate(self.other)
        response = other_client.post(
            reverse("api:chat-ask", args=[str(self.session.id)]),
            {"question": "Hello", "course": str(self.course.id)},
        )
        self.assertEqual(response.status_code, 404)

    def test_empty_question_rejected(self):
        response = self.client.post(
            reverse("api:chat-ask", args=[str(self.session.id)]),
            {"question": "   ", "course": str(self.course.id)},
        )
        self.assertEqual(response.status_code, 400)

    def test_feedback_is_recorded(self):
        response = self.client.post(
            reverse("api:chat-ask", args=[str(self.session.id)]),
            {"question": "What is RAG?", "course": str(self.course.id)},
        )
        message_id = response.data["answer"]["id"]

        feedback = self.client.post(
            reverse("api:chat-feedback", args=[str(self.session.id)]),
            {"message": message_id, "rating": "helpful"},
        )
        self.assertEqual(feedback.status_code, 200, feedback.data)
        self.assertEqual(feedback.data["rating"], "helpful")

    def test_invalid_feedback_rating_rejected(self):
        ask = self.client.post(
            reverse("api:chat-ask", args=[str(self.session.id)]),
            {"question": "What is RAG?", "course": str(self.course.id)},
        )
        message_id = ask.data["answer"]["id"]

        response = self.client.post(
            reverse("api:chat-feedback", args=[str(self.session.id)]),
            {"message": message_id, "rating": "excellent"},
        )
        self.assertEqual(response.status_code, 400)

    def test_search_only_returns_own_material(self):
        response = self.client.get(
            reverse("api:search-material"),
            {"q": "grounding", "course": str(self.course.id)},
        )
        self.assertEqual(response.status_code, 200, response.data)
        for result in response.data["results"]:
            self.assertEqual(result["document_id"], str(self.document.id))


class GenerationTests(APITestCase):
    def setUp(self):
        super().setUp()
        self.upload_document()

    def test_summary_is_generated_and_stored(self):
        response = self.client.post(
            reverse("api:generate-summary"),
            {"course": str(self.course.id), "detail": "simple"},
        )
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["kind"], "summary")
        self.assertTrue(response.data["text"])

    def test_quiz_is_generated_with_questions(self):
        response = self.client.post(
            reverse("api:generate-quiz"),
            {"course": str(self.course.id), "count": 3},
        )
        self.assertEqual(response.status_code, 201, response.data)
        self.assertTrue(response.data["questions"])
        for question in response.data["questions"]:
            self.assertGreaterEqual(len(question["options"]), 2)

    def test_flashcards_are_generated(self):
        response = self.client.post(
            reverse("api:generate-flashcards"),
            {"course": str(self.course.id), "count": 3},
        )
        self.assertEqual(response.status_code, 201, response.data)
        self.assertGreaterEqual(response.data["card_count"], 1)

    def test_glossary_is_generated(self):
        response = self.client.post(
            reverse("api:generate-glossary"),
            {"course": str(self.course.id)},
        )
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["kind"], "glossary")

    def test_viva_is_generated(self):
        response = self.client.post(
            reverse("api:generate-viva"),
            {"course": str(self.course.id), "count": 3},
        )
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["kind"], "viva")

    def test_answer_evaluation_returns_score(self):
        response = self.client.post(
            reverse("api:generate-evaluate-answer"),
            {
                "course": str(self.course.id),
                "question": "What is RAG?",
                "student_answer": (
                    "Retrieval Augmented Generation grounds the model answers in "
                    "the students own documents by retrieving relevant passages first."
                ),
            },
        )
        self.assertEqual(response.status_code, 201, response.data)
        self.assertIn("score", response.data["payload"])
        self.assertIn("model_answer", response.data["payload"])

    def test_short_answer_rejected(self):
        response = self.client.post(
            reverse("api:generate-evaluate-answer"),
            {"course": str(self.course.id), "student_answer": "no"},
        )
        self.assertEqual(response.status_code, 400)

    def test_generation_on_another_users_course_rejected(self):
        response = self.client.post(
            reverse("api:generate-summary"),
            {"course": str(self.other_course.id)},
        )
        self.assertEqual(response.status_code, 400)

    def test_generation_without_material_returns_error(self):
        """A course with no documents cannot produce a summary."""
        empty = Course.objects.create(owner=self.user, code="EMPTY", title="Empty")
        response = self.client.post(
            reverse("api:generate-summary"),
            {"course": str(empty.id)},
        )
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.data["error"]["code"], "generation_failed")


class QuizTests(APITestCase):
    def setUp(self):
        super().setUp()
        self.upload_document()
        response = self.client.post(
            reverse("api:generate-quiz"),
            {"course": str(self.course.id), "count": 3},
        )
        self.assertEqual(response.status_code, 201, response.data)
        self.quiz_id = response.data["id"]
        from apps.quizzes.models import Question

        self.questions = [
            {"id": str(q.id), "correct_index": q.correct_index, "options": q.options}
            for q in Question.objects.filter(quiz_id=self.quiz_id)
        ]

    def test_submit_scores_the_attempt(self):
        answers = {
            q["id"]: q["correct_index"] for q in self.questions
        }
        response = self.client.post(
            reverse("api:quiz-submit", args=[self.quiz_id]),
            {"answers": answers, "time_taken_seconds": 45},
        )
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["attempt"]["percentage"], 100.0)
        self.assertEqual(response.data["attempt"]["correct_count"], len(self.questions))

    def test_wrong_answers_are_recorded_as_incorrect_topics(self):
        answers = {}
        for index, question in enumerate(self.questions):
            wrong = (question["correct_index"] + 1) % len(question["options"])
            answers[question["id"]] = wrong
        response = self.client.post(
            reverse("api:quiz-submit", args=[self.quiz_id]),
            {"answers": answers},
        )
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["attempt"]["percentage"], 0.0)
        self.assertTrue(response.data["incorrect_topics"])

    def test_empty_answers_rejected(self):
        response = self.client.post(
            reverse("api:quiz-submit", args=[self.quiz_id]),
            {"answers": {}},
        )
        self.assertEqual(response.status_code, 400)

    def test_cannot_submit_to_another_users_quiz(self):
        other_client = APIClient()
        other_client.force_authenticate(self.other)
        response = other_client.post(
            reverse("api:quiz-submit", args=[self.quiz_id]),
            {"answers": {self.questions[0]["id"]: 0}},
        )
        self.assertEqual(response.status_code, 404)


class DashboardTests(APITestCase):
    def test_summary_reports_zeroes_for_a_new_user(self):
        response = self.client.get(reverse("api:dashboard-summary"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["documents"], 0)
        self.assertEqual(response.data["attempts"], 0)

    def test_weak_topics_requires_activity(self):
        response = self.client.get(reverse("api:dashboard-weak-topics"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["topics"], [])

    def test_weak_topics_url_path_is_hyphenated(self):
        """The documented path is ``/api/dashboard/weak-topics/``.

        DRF's ``url_name`` is dashed but the URL *path* is whatever
        ``url_path`` says, so an action without one keeps the method's
        underscore.  Pin the path so the docs, the templates and the API
        agree.
        """
        self.assertEqual(
            reverse("api:dashboard-weak-topics"), "/api/dashboard/weak-topics/"
        )
        response = self.client.get("/api/dashboard/weak-topics/")
        self.assertEqual(response.status_code, 200)

    def test_activity_series_has_30_days(self):
        response = self.client.get(reverse("api:dashboard-activity"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data["activity"]), 30)

    def test_notes_can_be_created(self):
        response = self.client.post(
            reverse("api:note-list"),
            {"course": str(self.course.id), "title": "My note", "body": "Content"},
        )
        self.assertEqual(response.status_code, 201, response.data)

    def test_notes_on_another_users_course_rejected(self):
        response = self.client.post(
            reverse("api:note-list"),
            {"course": str(self.other_course.id), "title": "Nope", "body": "x"},
        )
        self.assertEqual(response.status_code, 400)


class WorkspaceSearchTests(APITestCase):
    """The command palette's search.

    It searches the places the student owns and returns them as a flat
    list, so the palette can group them itself.
    """

    def test_an_empty_query_returns_nothing(self):
        response = self.client.get(reverse("api:search-workspace"), {"q": ""})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["results"], [])

    def test_a_course_is_found_by_its_code(self):
        response = self.client.get(reverse("api:search-workspace"), {"q": "CSE401"})

        self.assertEqual(response.status_code, 200)
        kinds = [result["kind"] for result in response.data["results"]]
        self.assertIn("course", kinds)

    def test_the_results_carry_a_label_and_a_url(self):
        response = self.client.get(reverse("api:search-workspace"), {"q": "CSE401"})

        for result in response.data["results"]:
            self.assertTrue(result["label"], "a result without a label")
            self.assertTrue(result["url"].startswith("/"), "a result without a URL")

    def test_another_students_material_is_not_found(self):
        course = Course.objects.create(
            owner=self.other, code="CSE999", title="Private Material"
        )
        GeneratedArtifact.objects.create(
            user=self.other,
            course=course,
            kind="summary",
            title="Confidential summary",
            text="Nothing to see.",
        )

        response = self.client.get(
            reverse("api:search-workspace"), {"q": "Confidential"}
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["results"], [])

    def test_the_search_needs_no_course(self):
        """The palette searches across the whole workspace."""
        response = self.client.get(reverse("api:search-workspace"), {"q": "Software"})

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.data["results"])


class RoutingTests(SimpleTestCase):
    """The URL paths the README documents must actually resolve.

    DRF derives a route's path from the action's ``url_path`` and its
    ``reverse`` name from the method name.  The two can drift apart, and a
    client following the documented path would get a 404 without noticing
    the name still works, so every documented path is pinned here.
    """

    #: (url name, expected path) for every action the README lists.
    #: ``<uuid:pk>`` marks a detail route, which is reversed with a real id.
    EXPECTED_PATHS = [
        ("api:course-list", "/api/courses/"),
        ("api:course-detail", "/api/courses/<uuid:pk>/"),
        ("api:course-statistics", "/api/courses/<uuid:pk>/statistics/"),
        ("api:course-archive", "/api/courses/<uuid:pk>/archive/"),
        ("api:document-list", "/api/documents/"),
        ("api:document-upload", "/api/documents/upload/"),
        ("api:document-status", "/api/documents/<uuid:pk>/status/"),
        ("api:document-pages", "/api/documents/<uuid:pk>/pages/"),
        ("api:document-chunks", "/api/documents/<uuid:pk>/chunks/"),
        ("api:document-remove", "/api/documents/<uuid:pk>/remove/"),
        ("api:document-download", "/api/documents/<uuid:pk>/download/"),
        ("api:chat-list", "/api/chats/"),
        ("api:chat-ask", "/api/chats/<uuid:pk>/ask/"),
        ("api:chat-feedback", "/api/chats/<uuid:pk>/feedback/"),
        ("api:chat-citation", "/api/chats/<uuid:pk>/citation/"),
        ("api:chat-web-search", "/api/chats/web_search/"),
        ("api:quiz-list", "/api/quizzes/"),
        ("api:quiz-submit", "/api/quizzes/<uuid:pk>/submit/"),
        ("api:quiz-attempts", "/api/quizzes/<uuid:pk>/attempts/"),
        ("api:quiz-practice-weak-topics", "/api/quizzes/practice-weak-topics/"),
        ("api:deck-list", "/api/decks/"),
        ("api:deck-cards", "/api/decks/<uuid:pk>/cards/"),
        ("api:deck-due", "/api/decks/<uuid:pk>/due/"),
        ("api:deck-review", "/api/decks/<uuid:pk>/review/"),
        ("api:note-list", "/api/notes/"),
        ("api:note-from-message", "/api/notes/from-message/"),
        ("api:note-from-artifact", "/api/notes/from-artifact/"),
        ("api:artifact-list", "/api/artifacts/"),
        ("api:generate-summary", "/api/generate/summary/"),
        ("api:generate-quiz", "/api/generate/quiz/"),
        ("api:generate-flashcards", "/api/generate/flashcards/"),
        ("api:generate-viva", "/api/generate/viva/"),
        ("api:generate-glossary", "/api/generate/glossary/"),
        ("api:generate-evaluate-answer", "/api/generate/evaluate-answer/"),
        ("api:dashboard-summary", "/api/dashboard/summary/"),
        ("api:dashboard-weak-topics", "/api/dashboard/weak-topics/"),
        ("api:dashboard-mastery", "/api/dashboard/mastery/"),
        ("api:dashboard-activity", "/api/dashboard/activity/"),
        ("api:dashboard-scores", "/api/dashboard/scores/"),
        ("api:dashboard-recent-activity", "/api/dashboard/recent-activity/"),
        ("api:search-material", "/api/search/material/"),
        ("api:search-workspace", "/api/search/workspace/"),
    ]

    def test_documented_paths_match_the_routes(self):
        pk = "00000000-0000-0000-0000-000000000001"
        for name, expected in self.EXPECTED_PATHS:
            with self.subTest(name=name):
                if "<uuid:pk>" in expected:
                    actual = reverse(name, args=[pk])
                    expected_path = expected.replace("<uuid:pk>", pk)
                else:
                    actual = reverse(name)
                    expected_path = expected
                self.assertEqual(actual, expected_path)
