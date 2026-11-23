"""Scanned PDFs through the document pipeline: indexing, searching, errors and background reading."""

from __future__ import annotations

import json
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from rest_framework.test import APIClient

from apps.ai_engine import ocr
from apps.ai_engine.tests_ocr import OCR_ON, FakeModelMixin, build_pdf, scanned_pdf
from apps.core.models import UsageEvent
from apps.courses.models import Course
from apps.documents.models import Chunk, Document, DocumentPage
from apps.documents.tasks import process_document_task

User = get_user_model()

LECTURE = {
    1: "Lecture 6: Linear Discriminant Analysis projects the data onto a line that separates the classes.",
    2: "Fisher's criterion maximises the between-class scatter over the within-class scatter.",
}


def lecture_reply(numbers, call_number):
    return json.dumps({"pages": [
        {"page": position, "text": LECTURE.get(number, "")} for position, number in enumerate(numbers, 1)
    ]})


PIPELINE = dict(
    OCR_ON,
    GEMINI_TEXT_MODEL="gemini-flash-lite-latest",
    AI_EMBEDDINGS="local",
    CELERY_USE_BROKER=False,
    CELERY_TASK_ALWAYS_EAGER=False,
    OCR_IN_BACKGROUND=False,
    LEARNER_BUILD_IN_THREAD=False,
)


class FakeThread:
    """Records the background thread instead of starting it."""

    started: list["FakeThread"] = []

    def __init__(self, target=None, args=(), name=None, daemon=None):
        self.target, self.args, self.name, self.daemon = target, args, name, daemon

    def start(self):
        FakeThread.started.append(self)

    def run_now(self):
        self.target(*self.args)


class ScannedDocumentMixin(FakeModelMixin):
    def setUp(self):
        super().setUp()
        self.user = User.objects.create_user(username="rafi", email="rafi@test.com", password="StrongPass123!")
        self.course = Course.objects.create(owner=self.user, code="CSE440", title="Pattern Recognition")
        FakeThread.started = []

    def scanned_document(self, data: bytes | None = None) -> Document:
        data = data or scanned_pdf(2)
        document = Document(
            owner=self.user, course=self.course, title="Lecture 6 (scanned)", original_filename="lecture6.pdf",
            file_type="pdf", file_size=len(data),
        )
        document.file.save("lecture6.pdf", ContentFile(data), save=True)
        return document


@override_settings(**PIPELINE)
class ScannedDocumentIndexingTests(ScannedDocumentMixin, TestCase):
    def test_a_scanned_pdf_is_indexed_with_its_pages_and_found_by_search(self):
        from apps.ai_engine.rag import RAGService

        models = self.fake_model(lecture_reply)
        document = self.scanned_document()
        result = process_document_task(str(document.id))
        document.refresh_from_db()
        self.assertEqual(result["status"], "ready", document.status_message)
        self.assertEqual(document.status, Document.Status.READY)
        self.assertEqual(document.page_count, 2)
        self.assertEqual(len([call for call in models.calls]), 1)
        pages = dict(DocumentPage.objects.filter(document=document).values_list("page_number", "text"))
        self.assertEqual(pages, LECTURE)
        self.assertTrue(Chunk.objects.filter(document=document, page_number=2, text__contains="Fisher").exists())

        found = RAGService().search(
            "Fisher's criterion between-class scatter", user_id=str(self.user.id), course_id=str(self.course.id),
        )
        self.assertTrue(found.chunks)
        self.assertEqual(found.chunks[0].document_id, str(document.id))
        self.assertEqual(found.chunks[0].page_number, 2)

        event = UsageEvent.objects.get(user=self.user, event_type=UsageEvent.EventType.DOCUMENT_PROCESSED)
        self.assertGreaterEqual(event.tokens_in, 1200)  # the page reading is billed with the indexing
        self.assertIn("gemini-flash-lite-latest", event.metadata["ai_usage"]["by_model"])

    def test_reprocessing_while_the_model_is_busy_keeps_the_pages_it_read_before(self):
        self.fake_model(lecture_reply)
        document = self.scanned_document()
        self.assertEqual(process_document_task(str(document.id))["status"], "ready")

        self.fake_model(lambda numbers, n: Exception("503 UNAVAILABLE. The model is overloaded."))
        result = process_document_task(str(document.id))
        document.refresh_from_db()
        self.assertEqual(result["status"], "ready", document.status_message)
        pages = dict(DocumentPage.objects.filter(document=document).values_list("page_number", "text"))
        self.assertEqual(pages, LECTURE)
        self.assertTrue(Chunk.objects.filter(document=document, page_number=2, text__contains="Fisher").exists())

    @override_settings(GEMINI_API_KEY="")
    def test_without_a_model_the_document_fails_with_a_plain_message(self):
        document = self.scanned_document()
        process_document_task(str(document.id))
        document.refresh_from_db()
        self.assertEqual(document.status, Document.Status.FAILED)
        self.assertEqual(document.status_message, ocr.UNAVAILABLE_MESSAGE)

    def test_a_failing_model_fails_the_document_with_the_same_message(self):
        self.fake_model(lambda numbers, n: Exception("403 Forbidden <!DOCTYPE html><html>Google</html>"))
        document = self.scanned_document()
        process_document_task(str(document.id))
        document.refresh_from_db()
        self.assertEqual(document.status, Document.Status.FAILED)
        self.assertEqual(document.status_message, ocr.UNAVAILABLE_MESSAGE)

    @override_settings(GEMINI_API_KEY="")
    def test_the_upload_api_shows_the_plain_message(self):
        client = APIClient()
        client.force_authenticate(self.user)
        upload = SimpleUploadedFile("lecture6.pdf", scanned_pdf(2), content_type="application/pdf")
        response = client.post(
            reverse("api:document-upload"),
            {"course": str(self.course.id), "title": "Lecture 6", "file": upload}, format="multipart",
        )
        self.assertEqual(response.status_code, 201, response.data)
        detail = client.get(reverse("api:document-detail", args=[response.data["id"]]))
        self.assertEqual(detail.data["status"], "failed")
        self.assertEqual(detail.data["status_message"], ocr.UNAVAILABLE_MESSAGE)
        self.assertNotIn("OCR", detail.data["status_message"])


@override_settings(**dict(PIPELINE, OCR_IN_BACKGROUND=True))
class BackgroundReadingTests(ScannedDocumentMixin, TestCase):
    def test_an_inline_run_reads_a_scanned_pdf_in_a_background_thread(self):
        document = self.scanned_document()
        with mock.patch("apps.documents.tasks.Thread", FakeThread), \
                self.captureOnCommitCallbacks(execute=True):
            result = process_document_task(str(document.id))
        self.assertEqual(result["status"], "processing")
        document.refresh_from_db()
        self.assertEqual(document.status, Document.Status.PROCESSING)
        self.assertEqual(len(FakeThread.started), 1)
        self.assertTrue(FakeThread.started[0].daemon)

        self.fake_model(lecture_reply)
        with mock.patch("apps.documents.tasks.connections") as connections:
            FakeThread.started[0].run_now()
        document.refresh_from_db()
        self.assertEqual(document.status, Document.Status.READY, document.status_message)
        self.assertEqual(document.page_count, 2)
        self.assertEqual(len(FakeThread.started), 1)  # the thread itself does not start another
        connections.close_all.assert_called_once()

    def test_the_upload_returns_while_the_pages_are_read(self):
        client = APIClient()
        client.force_authenticate(self.user)
        upload = SimpleUploadedFile("lecture6.pdf", scanned_pdf(2), content_type="application/pdf")
        with mock.patch("apps.documents.tasks.Thread", FakeThread), \
                self.captureOnCommitCallbacks(execute=True):
            response = client.post(
                reverse("api:document-upload"),
                {"course": str(self.course.id), "title": "Lecture 6", "file": upload}, format="multipart",
            )
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(len(FakeThread.started), 1)
        detail = client.get(reverse("api:document-detail", args=[response.data["id"]]))
        self.assertEqual(detail.data["status"], "processing")

    def test_a_pdf_with_selectable_text_is_processed_in_the_request(self):
        data = build_pdf([("text", "Support vector machines maximise the margin between the two classes.")])
        document = self.scanned_document(data)
        with mock.patch("apps.documents.tasks.Thread", FakeThread):
            result = process_document_task(str(document.id))
        self.assertEqual(result["status"], "ready")
        self.assertEqual(FakeThread.started, [])

    @override_settings(GEMINI_API_KEY="")
    def test_without_a_model_the_failure_is_reported_at_once(self):
        document = self.scanned_document()
        with mock.patch("apps.documents.tasks.Thread", FakeThread):
            result = process_document_task(str(document.id))
        self.assertEqual(result["status"], "failed")
        self.assertEqual(FakeThread.started, [])
