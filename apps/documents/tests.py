"""Tests for the document cleanup: orphaned files and orphaned vectors.

Both the uploaded file and the ChromaDB vectors outlive the row they
belong to unless they are removed explicitly, so these tests pin down
that the cleanup actually happens.

The last class covers the ``vector_status`` command, which is the tool an
operator uses to find out whether the tutor can still reach a student's
material.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import SimpleTestCase, TestCase, TransactionTestCase, override_settings

from apps.courses.models import Course
from apps.documents.models import Document

User = get_user_model()


def make_file(name: str = "notes.txt") -> SimpleUploadedFile:
    """A small text file that can stand in for an uploaded document."""
    return SimpleUploadedFile(
        name, b"Retrieval Augmented Generation grounds model answers.", content_type="text/plain"
    )


@override_settings(CELERY_USE_BROKER=False, CELERY_TASK_ALWAYS_EAGER=True)
class DocumentFileCleanupTests(TransactionTestCase):
    """Deleting a document must remove its file from storage."""

    def setUp(self):
        self.user = User.objects.create_user(
            username="student", email="student@test.com", password="StrongPass123!"
        )
        self.course = Course.objects.create(
            owner=self.user, code="CSE401", title="Software Development IV"
        )

    def _document(self) -> Document:
        document = Document(
            owner=self.user,
            course=self.course,
            title="Lecture notes",
            original_filename="notes.txt",
            file_type="txt",
        )
        document.file.save("notes.txt", make_file(), save=True)
        return document

    def test_the_file_is_removed_when_the_document_is_deleted(self):
        document = self._document()
        name = document.file.name
        path = document.file.path
        self.assertTrue(document.file.storage.exists(name))

        document.delete()

        self.assertFalse(
            document.file.storage.exists(name),
            "the uploaded file was left behind in the private upload root",
        )
        self.assertFalse(os.path.exists(path))

    def test_the_file_is_removed_when_the_course_is_deleted(self):
        document = self._document()
        name = document.file.name

        self.course.delete()

        self.assertFalse(
            document.file.storage.exists(name),
            "the uploaded file survived the deletion of its course",
        )

    def test_the_file_is_removed_through_the_api(self):
        from django.urls import reverse

        document = self._document()
        name = document.file.name

        self.client.force_login(self.user)
        response = self.client.delete(
            reverse("api:document-remove", args=[str(document.id)])
        )

        self.assertEqual(response.status_code, 204)
        self.assertFalse(document.file.storage.exists(name))


class OrphanVectorCleanupTests(TestCase):
    """The cleanup task has to look past the first batch of vectors."""

    def setUp(self):
        self.user = User.objects.create_user(
            username="student", email="student@test.com", password="StrongPass123!"
        )
        self.course = Course.objects.create(
            owner=self.user, code="CSE401", title="Software Development IV"
        )
        # A document that really exists, so its id is in the task's set of
        # known ids and its vector is treated as a keeper.
        self.document = Document(
            owner=self.user,
            course=self.course,
            title="Lecture notes",
            original_filename="notes.txt",
            file_type="txt",
        )
        self.document.file.save("notes.txt", make_file(), save=True)

    @staticmethod
    def _fake_collection(records):
        """A collection that behaves like ChromaDB's: it pages and it shrinks.

        ``get`` returns the window of records that starts at ``offset``, and
        ``delete`` removes the records for good, so the ones behind them
        move down.  That is what makes the offset arithmetic observable.
        """
        class FakeCollection:
            def __init__(self):
                self.records = list(records)
                self.reads = []
                self.deleted = []

            def get(self, limit=None, offset=0, include=None):
                self.reads.append(offset)
                window = self.records[offset : offset + limit]
                return {
                    "ids": [record[0] for record in window],
                    "metadatas": [record[1] for record in window],
                }

            def delete(self, ids=None):
                ids = list(ids or [])
                self.deleted.extend(ids)
                self.records = [r for r in self.records if r[0] not in ids]
                return None

        return FakeCollection()

    @staticmethod
    def _fake_store(collection):
        class FakeStore:
            def __init__(self):
                self.collection = collection

        return FakeStore()

    def test_the_scan_advances_past_the_records_it_deleted(self):
        """An orphan behind the first batch must still be found.

        The old code always read the first ``limit`` records, so an orphan
        that was not among them was never examined.  The first batch here
        is full (so it is not the end of the collection) and holds one
        orphan, which shifts the records behind it down by one place.
        """
        from unittest.mock import patch

        from apps.documents.tasks import cleanup_orphan_vectors

        known = str(self.document.id)
        limit = 1000
        records = [("orphan-1", {"document_id": "does-not-exist"})]
        records += [
            (f"keeper-{index}", {"document_id": known}) for index in range(limit)
        ]
        records.append(("orphan-2", {"document_id": "does-not-exist"}))

        collection = self._fake_collection(records)

        with patch(
            "apps.ai_engine.vector_store.VectorStore",
            return_value=self._fake_store(collection),
        ):
            result = cleanup_orphan_vectors()

        self.assertEqual(result["status"], "ok", result)
        self.assertEqual(result["removed"], 2)
        self.assertEqual(collection.deleted, ["orphan-1", "orphan-2"])
        # The second batch is only reachable if the offset advanced past the
        # records that were deleted.
        self.assertEqual(collection.reads, [0, 0, 1000, 0, 1000])

    def test_the_scan_stops_when_a_batch_has_no_orphans(self):
        """A batch without orphans ends the scan instead of spinning."""
        from unittest.mock import patch

        from apps.documents.tasks import cleanup_orphan_vectors

        known = str(self.document.id)
        records = [
            (f"keeper-{index}", {"document_id": known}) for index in range(1000)
        ]

        collection = self._fake_collection(records)

        with patch(
            "apps.ai_engine.vector_store.VectorStore",
            return_value=self._fake_store(collection),
        ):
            result = cleanup_orphan_vectors()

        self.assertEqual(result["removed"], 0)
        self.assertEqual(collection.reads, [0, 1000])


class RunEvaluationCommandTests(SimpleTestCase):
    """The evaluation command has to run and to write a readable report.

    The command is the deliverable of the proposal's objective (g), so it is
    worth a test that runs it end to end over the sample material and reads
    the report it wrote.
    """

    def test_the_command_writes_a_report(self):
        from io import StringIO

        from django.conf import settings as django_settings

        output = Path(django_settings.BASE_DIR) / ".evaluation_test_reports"
        output.mkdir(parents=True, exist_ok=True)
        try:
            stdout = StringIO()
            call_command(
                "run_evaluation",
                "--no-sweep",
                "--quiz-questions",
                "5",
                "--output",
                str(output),
                stdout=stdout,
            )

            reports = list(output.glob("evaluation-*.md"))
            self.assertEqual(len(reports), 1, "the command wrote no report")

            text = reports[0].read_text(encoding="utf-8")
            self.assertIn("# StudyMate AI — evaluation report", text)
            self.assertIn("## Results", text)
            self.assertIn("Answer correctness (in scope)", text)
            self.assertIn("## Limitations", text)
        finally:
            shutil.rmtree(output, ignore_errors=True)

    def test_the_command_refuses_to_run_without_material(self):
        from io import StringIO

        from django.core.management.base import CommandError

        with self.assertRaises(CommandError):
            call_command(
                "run_evaluation",
                "--corpus",
                "does-not-exist",
                "--no-sweep",
                stdout=StringIO(),
            )


@override_settings(CELERY_USE_BROKER=False, CELERY_TASK_ALWAYS_EAGER=True)
class VectorStatusTests(TestCase):
    """The command has to name the material the tutor cannot reach.

    A plain sample of the collection is blind to the problem: the vectors
    that are missing from the search index are usually the newest ones, and
    the newest ones are the ones a student is waiting for.  The command
    therefore checks the vectors of the chunks in the database one by one.
    """

    def setUp(self):
        # An empty store of its own: the verdict must not depend on the
        # vectors other tests left in the shared test store.
        import tempfile

        from apps.ai_engine.vector_store import VectorStore

        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(override_settings(CHROMA_DIR=directory))
        VectorStore.reset()
        self.addCleanup(VectorStore.reset)  # closes the client before the directory goes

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

    def test_a_damaged_sample_still_names_the_unreachable_material(self):
        """The per-chunk report is what an admin needs most when the index is damaged."""
        from unittest import mock

        from apps.documents.management.commands.vector_status import Command

        self._index()
        with mock.patch.object(Command, "_check_findable", return_value=(0, 1, 1)):
            report = self._status()
        self.assertIn("NOT findable", report)
        self.assertIn("Expected   : 1 vectors", report)
        self.assertNotIn("The index looks healthy.", report)

    def _index(self):
        from apps.documents.tasks import process_document_task

        process_document_task(str(self.document.id))
        self.document.refresh_from_db()

    def _status(self) -> str:
        from io import StringIO

        out = StringIO()
        call_command("vector_status", stdout=out)
        return out.getvalue()

    def test_a_reachable_chunk_is_reported_as_reachable(self):
        self._index()
        report = self._status()
        self.assertIn("Reachable  : 1/1", report)
        self.assertIn("The index looks healthy.", report)

    def test_a_chunk_that_is_not_in_the_store_is_reported(self):
        """A chunk without a vector is named, not just counted."""
        from apps.documents.models import Chunk

        chunk = Chunk.objects.create(
            document=self.document,
            owner=self.user,
            course=self.course,
            index=0,
            text="Retrieval Augmented Generation grounds model answers.",
            page_number=1,
            char_start=0,
            char_end=60,
        )
        report = self._status()
        self.assertIn("Expected   : 1 vectors", report)
        self.assertIn("are not in the store at all", report)
        self.assertNotIn("The index looks healthy.", report)
        self.assertTrue(chunk.pk)


class YouTubeCaptionXmlTests(SimpleTestCase):
    """Caption XML comes from the internet: parse text, never DTDs or entities."""

    def test_plain_caption_xml_is_parsed(self):
        from apps.documents.youtube import _parse_xml_transcript

        xml = '<transcript><text start="0">Photosynthesis makes glucose.</text><text start="2">It needs light.</text></transcript>'
        self.assertIn("Photosynthesis makes glucose.", _parse_xml_transcript(xml))

    def test_documents_with_a_dtd_or_entities_are_refused(self):
        from apps.documents.youtube import _parse_xml_transcript

        bombs = [
            '<?xml version="1.0"?><!DOCTYPE t [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;&a;">]><t><text>&b;</text></t>',
            '<?xml version="1.0"?><!DOCTYPE t [<!ENTITY x SYSTEM "file:///etc/passwd">]><t><text>&x;</text></t>',
            '<!doctype t><t><text>hi</text></t>',
        ]
        for xml in bombs:
            with self.subTest(xml=xml[:40]):
                self.assertEqual(_parse_xml_transcript(xml), "")

