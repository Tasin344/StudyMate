"""Tests for the retry behaviour of the document-processing task.

A worker that loses a document to a momentary API failure is a support
ticket, so a transient failure has to put the job back on the queue.  A
failure that will not fix itself has to be reported straight away
instead.
"""

from __future__ import annotations

from unittest import mock

from celery.exceptions import Retry
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings

from apps.ai_engine.exceptions import (
    AIEngineError,
    GeminiError,
    RateLimitError,
    StructuredOutputError,
)
from apps.ai_engine.extractors import ExtractionError
from apps.courses.models import Course
from apps.documents.models import Document
from apps.documents.tasks import _is_transient, process_document_task

User = get_user_model()


def make_file(name: str = "notes.txt") -> SimpleUploadedFile:
    return SimpleUploadedFile(
        name, b"Retrieval Augmented Generation grounds model answers.", content_type="text/plain"
    )


class TransientFailureTests(TestCase):
    """Which failures are worth another attempt."""

    def test_a_rate_limit_is_transient(self):
        self.assertTrue(_is_transient(RateLimitError("slow down", retryable=True)))

    def test_a_retryable_gemini_error_is_transient(self):
        self.assertTrue(_is_transient(GeminiError("flaky", retryable=True)))

    def test_a_plain_gemini_error_is_not_transient(self):
        self.assertFalse(_is_transient(GeminiError("bad request")))

    def test_a_structured_output_error_is_not_transient(self):
        self.assertFalse(_is_transient(StructuredOutputError("not json")))

    def test_a_plain_engine_error_is_not_transient(self):
        self.assertFalse(_is_transient(AIEngineError("no key")))


@override_settings(CELERY_USE_BROKER=False, CELERY_TASK_ALWAYS_EAGER=True)
class DocumentRetryTests(TestCase):
    """The task itself."""

    def setUp(self):
        self.user = User.objects.create_user(
            username="student", email="student@test.com", password="StrongPass123!"
        )
        self.course = Course.objects.create(
            owner=self.user, code="CSE401", title="Software Development IV"
        )
        self.document = Document(
            owner=self.user,
            course=self.course,
            title="Lecture notes",
            original_filename="notes.txt",
            file_type="txt",
        )
        self.document.file.save("notes.txt", make_file(), save=True)

    def _run_with_error(self, error):
        """Run the task as a worker would, with the indexer failing."""
        with mock.patch(
            "apps.documents.services.DocumentIndexer.index_document", side_effect=error
        ):
            return process_document_task.apply(
                args=(str(self.document.id),), throw=True
            )

    def test_a_transient_failure_asks_for_a_retry(self):
        error = RateLimitError("the API is busy", retryable=True, status_code=429)
        with self.assertRaises(Retry):
            self._run_with_error(error)

    def test_a_transient_failure_does_not_lose_the_document(self):
        error = RateLimitError("the API is busy", retryable=True, status_code=429)
        with self.assertRaises(Retry):
            self._run_with_error(error)

        self.document.refresh_from_db()
        self.assertNotEqual(self.document.status, "failed")

    def test_a_permanent_failure_is_reported_at_once(self):
        error = GeminiError("the request was rejected")
        result = self._run_with_error(error)

        self.assertEqual(result.result["status"], "failed")
        self.document.refresh_from_db()
        self.assertEqual(self.document.status, "failed")
        self.assertIn("rejected", self.document.status_message or "")

    def test_a_file_that_cannot_be_read_is_reported_at_once(self):
        result = self._run_with_error(ExtractionError("not a PDF"))

        self.assertEqual(result.result["status"], "failed")
        self.document.refresh_from_db()
        self.assertEqual(self.document.status, "failed")

    def test_a_document_that_no_longer_exists_is_skipped(self):
        document_id = str(self.document.id)
        self.document.delete()

        result = process_document_task.apply(args=(document_id,), throw=True)
        self.assertEqual(result.result["status"], "missing")

    def test_the_inline_path_reports_the_failure_instead_of_retrying(self):
        """Without a worker there is nobody to hand the retry to."""
        error = RateLimitError("the API is busy", retryable=True, status_code=429)
        with mock.patch(
            "apps.documents.services.DocumentIndexer.index_document", side_effect=error
        ):
            result = process_document_task(str(self.document.id))

        self.assertEqual(result["status"], "failed")
        self.document.refresh_from_db()
        self.assertEqual(self.document.status, "failed")
