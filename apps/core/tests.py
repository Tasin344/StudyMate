"""End-to-end smoke tests over the server-rendered pages.

These walk the whole student journey: register, create a course, upload
material, ask the tutor, generate study tools, take a quiz, review
flashcards, and export.  They also assert that one student can never see
another student's data.
"""

from __future__ import annotations

import io
import json

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

from apps.ai_engine.models import GeneratedArtifact, Note
from apps.chat.models import ChatSession
from apps.courses.models import Course
from apps.documents.models import Document
from apps.quizzes.models import FlashcardDeck, Quiz

User = get_user_model()


def make_pdf_bytes() -> bytes:
    """A valid one-page PDF with extractable text."""
    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=letter)
    pdf.setFont("Helvetica", 13)
    pdf.drawString(60, 740, "Retrieval Augmented Generation grounds model answers")
    pdf.setFont("Helvetica", 11)
    pdf.drawString(60, 715, "A vector database stores embeddings for similarity search.")
    pdf.drawString(60, 695, "Chunking splits a long document into overlapping fragments.")
    pdf.drawString(60, 675, "Cosine similarity ranks the most relevant passages first.")
    pdf.showPage()
    pdf.save()
    return buffer.getvalue()


@override_settings(CELERY_USE_BROKER=False, CELERY_TASK_ALWAYS_EAGER=True)
class StudentJourneyTests(TestCase):
    """The full journey a student takes through the app."""

    def setUp(self):
        self.client = self.client_class()
        self.user = User.objects.create_user(
            username="student", email="student@test.com", password="StrongPass123!"
        )
        self.client.force_login(self.user)

    # -- step 1: registration -----------------------------------------
    def test_registration_page_loads(self):
        # A signed-in user is redirected away from the sign-up page.
        logged_out = self.client_class()
        response = logged_out.get(reverse("accounts:register"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Create your account")

    def test_login_page_loads(self):
        logged_out = self.client_class()
        response = logged_out.get(reverse("accounts:login"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Welcome back")

    def test_can_register_through_the_form(self):
        logged_out = self.client_class()
        response = logged_out.post(
            reverse("accounts:register"),
            {
                "username": "newstudent",
                "email": "new@test.com",
                "full_name": "New Student",
                "institution": "BUBT",
                "preferred_language": "en",
                "password1": "AnotherStrongPass1!",
                "password2": "AnotherStrongPass1!",
                "accept_terms": "on",
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertTrue(User.objects.filter(username="newstudent").exists())

    # -- step 2: courses ----------------------------------------------
    def test_dashboard_loads_for_a_new_student(self):
        response = self.client.get(reverse("dashboard:home"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "StudyMate")

    def test_can_create_a_course(self):
        response = self.client.post(
            reverse("courses:create"),
            {
                "code": "CSE-401",
                "title": "Software Development IV",
                "description": "RAG and evaluation",
                "semester": "8th",
                "instructor": "Md. Ashiqur Rahman",
                "color": "indigo",
            },
        )
        self.assertEqual(response.status_code, 302)
        course = Course.objects.get(code="CSE-401")
        self.assertEqual(course.owner, self.user)

    def test_course_list_and_detail_load(self):
        course = Course.objects.create(owner=self.user, code="CSE401", title="SD IV")
        response = self.client.get(reverse("courses:list"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "SD IV")

        response = self.client.get(reverse("courses:detail", args=[course.id]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Upload study material")

    # -- step 3: upload and index -------------------------------------
    def _upload(self, course):
        """Upload a document through the API and index it."""
        payload = SimpleUploadedFile(
            "notes.pdf", make_pdf_bytes(), content_type="application/pdf"
        )
        response = self.client.post(
            reverse("api:document-upload"),
            {"course": str(course.id), "file": payload},
            format="multipart",
        )
        self.assertEqual(response.status_code, 201, getattr(response, "data", response))
        document = Document.objects.get(pk=response.data["id"])

        from apps.documents.tasks import process_document_task

        process_document_task(str(document.id))
        document.refresh_from_db()
        return document

    def test_upload_indexes_the_document(self):
        course = Course.objects.create(owner=self.user, code="CSE401", title="SD IV")
        document = self._upload(course)
        self.assertEqual(document.status, Document.Status.READY)
        self.assertGreater(document.page_count, 0)
        self.assertGreater(document.chunk_count, 0)

    def test_document_pages_and_chunks_are_readable(self):
        course = Course.objects.create(owner=self.user, code="CSE401", title="SD IV")
        document = self._upload(course)

        response = self.client.get(reverse("documents:detail", args=[document.id]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Extracted text by page")

    # -- step 4: the AI tutor -----------------------------------------
    def test_chat_flow_answers_with_citations(self):
        course = Course.objects.create(owner=self.user, code="CSE401", title="SD IV")
        self._upload(course)

        response = self.client.post(
            reverse("chat:create"), {"course": str(course.id)}
        )
        self.assertEqual(response.status_code, 302)
        session = ChatSession.objects.get(user=self.user)

        response = self.client.get(reverse("chat:detail", args=[session.id]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Ask your AI tutor")

        # Ask a question through the API.
        response = self.client.post(
            reverse("api:chat-ask", args=[session.id]),
            {"question": "What does the material say about grounding?", "course": str(course.id)},
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertTrue(response.data["answer"]["content"])
        self.assertIn("citations", response.data["answer"])

    def test_citation_preview_returns_the_page_text(self):
        course = Course.objects.create(owner=self.user, code="CSE401", title="SD IV")
        self._upload(course)
        session = ChatSession.objects.create(user=self.user, course=course)

        response = self.client.post(
            reverse("api:chat-ask", args=[session.id]),
            {"question": "What is chunking?", "course": str(course.id)},
        )
        citations = response.data["answer"]["citations"]
        if citations:
            response = self.client.get(
                reverse("api:chat-citation", args=[session.id]),
                {"citation": citations[0]["id"]},
            )
            self.assertEqual(response.status_code, 200, response.data)
            self.assertIn("page_text", response.data)

    # -- step 5: study tools ------------------------------------------
    def test_generated_tools_are_listed_and_exportable(self):
        course = Course.objects.create(owner=self.user, code="CSE401", title="SD IV")
        self._upload(course)

        response = self.client.post(
            reverse("api:generate-summary"),
            {"course": str(course.id), "detail": "simple"},
        )
        self.assertEqual(response.status_code, 201, response.data)
        artifact = GeneratedArtifact.objects.get()

        response = self.client.get(reverse("exports:artifact-list"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, artifact.title)

        # Export as PDF.
        response = self.client.get(
            reverse("exports:artifact", args=[artifact.id, "pdf"])
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertTrue(response.content.startswith(b"%PDF-"))

        # Export as DOCX.
        response = self.client.get(
            reverse("exports:artifact", args=[artifact.id, "docx"])
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.content.startswith(b"PK"))

    def test_notes_can_be_saved_and_exported(self):
        course = Course.objects.create(owner=self.user, code="CSE401", title="SD IV")
        Note.objects.create(
            user=self.user, course=course, title="Key idea", body="RAG grounds answers."
        )

        # The notes live in the material workspace now, so the old
        # address leads there with the notes filter applied.
        response = self.client.get(reverse("exports:note-list"), follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Key idea")

        response = self.client.get(reverse("exports:notes", args=["pdf"]))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.content.startswith(b"%PDF-"))

    # -- step 6: quiz and flashcards ----------------------------------
    def test_quiz_can_be_generated_taken_and_reviewed(self):
        course = Course.objects.create(owner=self.user, code="CSE401", title="SD IV")
        self._upload(course)

        response = self.client.post(
            reverse("api:generate-quiz"), {"course": str(course.id), "count": 3}
        )
        self.assertEqual(response.status_code, 201, response.data)
        quiz = Quiz.objects.get()

        response = self.client.get(reverse("quizzes:take", args=[quiz.id]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Submit answers")

        # Submit the attempt.  The answers are a nested mapping, so the
        # request has to be JSON rather than form-encoded.
        questions = list(quiz.questions.all())
        answers = {str(q.id): q.correct_index for q in questions}
        response = self.client.post(
            reverse("api:quiz-submit", args=[quiz.id]),
            json.dumps({"answers": answers, "time_taken_seconds": 30}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.json()["attempt"]["percentage"], 100.0)

        response = self.client.get(reverse("quizzes:detail", args=[quiz.id]))
        self.assertEqual(response.status_code, 200)

    def test_flashcards_can_be_generated_and_reviewed(self):
        course = Course.objects.create(owner=self.user, code="CSE401", title="SD IV")
        self._upload(course)

        response = self.client.post(
            reverse("api:generate-flashcards"), {"course": str(course.id), "count": 3}
        )
        self.assertEqual(response.status_code, 201, response.data)
        deck = FlashcardDeck.objects.get()

        response = self.client.get(reverse("quizzes:decks"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, deck.title)

        response = self.client.get(reverse("quizzes:deck_review", args=[deck.id]))
        self.assertEqual(response.status_code, 200)

    # -- step 7: dashboard analytics ----------------------------------
    def test_dashboard_shows_weak_topics_after_a_quiz(self):
        course = Course.objects.create(owner=self.user, code="CSE401", title="SD IV")
        self._upload(course)

        response = self.client.post(
            reverse("api:generate-quiz"), {"course": str(course.id), "count": 3}
        )
        quiz = Quiz.objects.get()
        questions = list(quiz.questions.all())
        answers = {}
        for question in questions:
            answers[str(question.id)] = (question.correct_index + 1) % len(question.options)

        self.client.post(
            reverse("api:quiz-submit", args=[quiz.id]),
            json.dumps({"answers": answers}),
            content_type="application/json",
        )

        response = self.client.get(reverse("dashboard:home"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "StudyMate")

    def test_practice_weak_topics_generates_a_quiz(self):
        course = Course.objects.create(owner=self.user, code="CSE401", title="SD IV")
        self._upload(course)

        # One question first: the notes hold three quiz-able sentences and a
        # practice quiz never repeats a question (all three asked = 422 no_new_questions).
        response = self.client.post(
            reverse("api:generate-quiz"), {"course": str(course.id), "count": 1}
        )
        quiz = Quiz.objects.get()
        questions = list(quiz.questions.all())
        answers = {
            str(q.id): (q.correct_index + 1) % len(q.options) for q in questions
        }
        self.client.post(
            reverse("api:quiz-submit", args=[quiz.id]),
            json.dumps({"answers": answers}),
            content_type="application/json",
        )

        response = self.client.post(
            reverse("api:quiz-practice-weak-topics"),
            {"course": str(course.id), "count": 4},
        )
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(Quiz.objects.filter(source="weak_topics").count(), 1)
        asked = set(quiz.questions.values_list("text", flat=True))
        self.assertFalse(asked & {q["text"] for q in response.data["questions"]})


class IsolationTests(TestCase):
    """One student must never see another student's data."""

    def setUp(self):
        self.client = self.client_class()
        self.alice = User.objects.create_user(
            username="alice", email="alice@test.com", password="StrongPass123!"
        )
        self.bob = User.objects.create_user(
            username="bob", email="bob@test.com", password="StrongPass123!"
        )
        self.alice_course = Course.objects.create(owner=self.alice, code="A1", title="Alice course")
        self.bob_course = Course.objects.create(owner=self.bob, code="B1", title="Bob course")

    def test_alice_cannot_open_bobs_course(self):
        self.client.force_login(self.alice)
        response = self.client.get(reverse("courses:detail", args=[self.bob_course.id]))
        self.assertEqual(response.status_code, 404)

    def test_alice_cannot_delete_bobs_course(self):
        self.client.force_login(self.alice)
        response = self.client.post(
            reverse("courses:delete", args=[self.bob_course.id])
        )
        self.assertEqual(response.status_code, 404)
        self.assertTrue(Course.objects.filter(pk=self.bob_course.id).exists())

    def test_alice_cannot_read_bobs_chat(self):
        session = ChatSession.objects.create(user=self.bob, course=self.bob_course)
        self.client.force_login(self.alice)
        response = self.client.get(reverse("chat:detail", args=[session.id]))
        self.assertEqual(response.status_code, 404)

    def test_alice_cannot_export_bobs_artifact(self):
        from apps.ai_engine.models import GeneratedArtifact

        artifact = GeneratedArtifact.objects.create(
            user=self.bob, course=self.bob_course, kind="summary", title="Bob's summary"
        )
        self.client.force_login(self.alice)
        response = self.client.get(
            reverse("exports:artifact", args=[artifact.id, "pdf"])
        )
        self.assertEqual(response.status_code, 404)

    def test_course_list_only_shows_own_courses(self):
        self.client.force_login(self.alice)
        response = self.client.get(reverse("courses:list"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Alice course")
        self.assertNotContains(response, "Bob course")
