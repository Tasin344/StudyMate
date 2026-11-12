"""The reader's endpoints: inline download and single-page text."""

from __future__ import annotations

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from rest_framework.test import APIClient

from apps.courses.models import Course
from apps.documents.models import Document, DocumentPage

from .tests_question_types import make_pdf_bytes

User = get_user_model()


@override_settings(CELERY_USE_BROKER=False, CELERY_TASK_ALWAYS_EAGER=True)
class ReaderEndpointTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.user = User.objects.create_user("reader", "reader@example.com", "pw-12345678")
        self.other = User.objects.create_user("intruder", "intruder@example.com", "pw-12345678")
        self.course = Course.objects.create(owner=self.user, code="CSE401", title="SD IV")
        self.client.force_authenticate(self.user)
        self.other_client = APIClient()
        self.other_client.force_authenticate(self.other)

    def _upload(self, name, data, content_type):
        response = self.client.post(
            reverse("api:document-upload"),
            {"course": str(self.course.id), "title": name, "file": SimpleUploadedFile(name, data, content_type=content_type)},
            format="multipart",
        )
        self.assertEqual(response.status_code, 201, response.data)
        from apps.documents.tasks import process_document_task

        process_document_task(response.data["id"])
        return Document.objects.get(pk=response.data["id"])

    def test_inline_download_is_shown_in_the_browser(self):
        document = self._upload("notes.pdf", make_pdf_bytes(), "application/pdf")
        url = reverse("api:document-download", args=[document.id])
        inline = self.client.get(url, {"inline": "1"})
        self.assertEqual(inline.status_code, 200)
        self.assertEqual(inline["Content-Type"], "application/pdf")
        self.assertTrue(inline["Content-Disposition"].startswith("inline"))
        self.assertEqual(inline["X-Content-Type-Options"], "nosniff")
        self.assertIn("private", inline["Cache-Control"])
        self.assertTrue(b"".join(inline.streaming_content).startswith(b"%PDF"))

        attachment = self.client.get(url)
        self.assertTrue(attachment["Content-Disposition"].startswith("attachment"))
        # Read the stream instead of calling close(): close() fires request_finished,
        # which closes the MySQL connection inside the test transaction.
        b"".join(attachment.streaming_content)

    def test_other_users_get_404_for_inline_download_and_pages(self):
        document = self._upload("notes.pdf", make_pdf_bytes(), "application/pdf")
        download = self.other_client.get(reverse("api:document-download", args=[document.id]), {"inline": "1"})
        self.assertEqual(download.status_code, 404)
        pages = self.other_client.get(reverse("api:document-pages", args=[document.id]), {"page": "1"})
        self.assertEqual(pages.status_code, 404)
        anonymous = APIClient().get(reverse("api:document-download", args=[document.id]), {"inline": "1"})
        self.assertIn(anonymous.status_code, (401, 403))

    def test_single_page_text(self):
        text = "First page about recursion.\n\nSecond paragraph on stacks."
        document = self._upload("notes.txt", text.encode(), "text/plain")
        url = reverse("api:document-pages", args=[document.id])
        response = self.client.get(url, {"page": "1"})
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["page_number"], 1)
        self.assertIn("recursion", response.data["text"])
        self.assertGreaterEqual(response.data["page_count"], 1)
        self.assertEqual(response.data["label"], "Page")

        self.assertEqual(self.client.get(url, {"page": "999"}).status_code, 404)
        self.assertEqual(self.client.get(url, {"page": "abc"}).status_code, 400)
        self.assertEqual(self.client.get(url, {"page": "0"}).status_code, 400)

        inline = self.client.get(reverse("api:document-download", args=[document.id]), {"inline": "1"})
        self.assertEqual(inline["Content-Type"], "text/plain; charset=utf-8")
        b"".join(inline.streaming_content)

    def test_page_list_without_a_page_number_still_lists_pages(self):
        document = self._upload("notes.pdf", make_pdf_bytes(), "application/pdf")
        response = self.client.get(reverse("api:document-pages", args=[document.id]))
        self.assertEqual(response.status_code, 200)
        rows = response.data["results"] if isinstance(response.data, dict) else response.data
        self.assertEqual(len(rows), DocumentPage.objects.filter(document=document).count())
