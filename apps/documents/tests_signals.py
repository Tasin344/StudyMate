"""The ``post_delete`` receivers of ``Document`` clean up after the row is gone."""

from __future__ import annotations

from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase, override_settings

from apps.ai_engine.vector_store import VectorStore, build_metadata
from apps.courses.models import Course
from apps.documents.models import Document


@override_settings(CHROMA_COLLECTION="signals_delete_vectors")
class DeletedDocumentVectorsTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="vectors", email="vectors@example.com", password="x-Pass-12345")
        self.course = Course.objects.create(owner=self.user, title="Vectors", code="VEC 1")
        self.document = Document.objects.create(owner=self.user, course=self.course, title="Notes",
                                                original_filename="notes.txt", file_type="txt", file_size=5)
        self.document_id = str(self.document.pk)
        metadata = build_metadata(user_id=str(self.user.pk), course_id=str(self.course.pk), document_id=self.document_id,
                                  document_title="Notes", page_number=1, page_label="Section", chunk_index=0)
        VectorStore().upsert(ids=[f"v-{self.document_id}"], embeddings=[[0.1] * 8], documents=["text"], metadatas=[metadata])
        self.assertEqual(VectorStore().count_for_document(self.document_id), 1)

    def tearDown(self):
        VectorStore().delete_document(self.document_id)

    def test_deleting_a_course_removes_its_documents_vectors(self):
        """A cascade (course delete, ``seed_showcase --reset``) removes the vectors once the delete commits.

        Django clears the primary key of every deleted instance before the commit callbacks run, so
        the receiver has to remember the id when the signal fires.
        """
        with self.captureOnCommitCallbacks(execute=True):
            self.course.delete()
        self.assertEqual(VectorStore().count_for_document(self.document_id), 0)

    def test_deleting_a_document_removes_its_vectors(self):
        with self.captureOnCommitCallbacks(execute=True):
            Document.objects.filter(pk=self.document_id).delete()
        self.assertEqual(VectorStore().count_for_document(self.document_id), 0)



@override_settings(CHROMA_COLLECTION="signals_retag_vectors")
class VectorOwnershipTagTests(TestCase):
    """Every vector carries its document's owner and course: the tutor's search
    is filtered by them (privacy), so a stale tag hides the material and every
    question is answered "not found in your uploaded material"."""

    def setUp(self):
        users = get_user_model().objects
        self.user = users.create_user(username="first", email="first@example.com", password="x-Pass-12345")
        self.other = users.create_user(username="second", email="second@example.com", password="x-Pass-12345")
        self.course = Course.objects.create(owner=self.user, title="Biology", code="BIO 1")
        self.other_course = Course.objects.create(owner=self.other, title="Chemistry", code="CHE 1")
        self.document = Document.objects.create(owner=self.user, course=self.course, title="Proposal",
                                                original_filename="p.txt", file_type="txt", file_size=5)
        self.document_id = str(self.document.pk)
        self._store_vector(user_id=str(self.user.pk), course_id=str(self.course.pk))

    def tearDown(self):
        VectorStore().delete_document(self.document_id)

    def _store_vector(self, *, user_id, course_id):
        metadata = build_metadata(user_id=user_id, course_id=course_id, document_id=self.document_id,
                                  document_title="Proposal", page_number=1, page_label="Page", chunk_index=0)
        VectorStore().upsert(ids=[f"v-{self.document_id}"], embeddings=[[0.1] * 8], documents=["text"], metadatas=[metadata])

    def _tags(self):
        got = VectorStore().collection.get(where={"document_id": self.document_id}, include=["metadatas"])
        return {(m["user_id"], m["course_id"]) for m in got["metadatas"]}

    def test_the_store_can_retag_a_documents_vectors(self):
        updated = VectorStore().retag_document(self.document_id, user_id=str(self.other.pk), course_id=str(self.other_course.pk))
        self.assertEqual(updated, 1)
        self.assertEqual(self._tags(), {(str(self.other.pk), str(self.other_course.pk))})

    def test_moving_a_document_to_another_owner_or_course_retags_its_vectors(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.document.owner = self.other
            self.document.course = self.other_course
            self.document.save()
        self.assertEqual(self._tags(), {(str(self.other.pk), str(self.other_course.pk))})

    def test_an_ordinary_save_does_not_touch_the_vectors(self):
        with mock_retag() as retag, self.captureOnCommitCallbacks(execute=True):
            self.document.title = "Proposal v2"
            self.document.save()
        retag.assert_not_called()

    def test_vector_status_reports_and_repairs_mis_tagged_vectors(self):
        # As after the SQLite -> MySQL move: the document now belongs to another account.
        Document.objects.filter(pk=self.document.pk).update(owner=self.other, course=self.other_course)
        out = StringIO()
        call_command("vector_status", stdout=out)
        self.assertIn("mis-tagged", out.getvalue())
        self.assertIn("Proposal", out.getvalue())
        self.assertEqual(self._tags(), {(str(self.user.pk), str(self.course.pk))})  # report only

        out = StringIO()
        call_command("vector_status", "--repair", stdout=out)
        self.assertIn("Re-tagged 1", out.getvalue())
        self.assertEqual(self._tags(), {(str(self.other.pk), str(self.other_course.pk))})


def mock_retag():
    from unittest import mock

    return mock.patch.object(VectorStore, "retag_document")
