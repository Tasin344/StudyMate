"""The ``post_delete`` receivers of ``Document`` clean up after the row is gone."""

from __future__ import annotations

from django.contrib.auth import get_user_model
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
