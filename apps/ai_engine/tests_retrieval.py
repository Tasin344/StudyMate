"""Tests for the retrieval behaviour and the refusal threshold.

These are the tests that matter most for the project's central claim: an
in-scope question is answered from the material, an out-of-scope question is
refused, and a student can never retrieve another student's material.
"""

from __future__ import annotations

import io

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings

from apps.ai_engine.rag import RAGService
from apps.ai_engine.vector_store import VectorStore
from apps.courses.models import Course
from apps.documents.models import Document

User = get_user_model()


def make_pdf_bytes(lines: list[tuple[str, int]]) -> bytes:
    """Build a one-page PDF with the given (text, size) lines."""
    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen import canvas

    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=letter)
    y = 750
    for text, size in lines:
        pdf.setFont("Helvetica", size)
        pdf.drawString(56, y, text)
        y -= size + 8
    pdf.showPage()
    pdf.save()
    return buffer.getvalue()


LECTURE = [
    ("Retrieval Augmented Generation grounds model answers", 13),
    ("", 0),
    ("A vector database stores embeddings for similarity search.", 11),
    ("Chunking splits a long document into overlapping fragments.", 11),
    ("Cosine similarity ranks the most relevant passages first.", 11),
    ("A similarity threshold decides whether to answer or refuse.", 11),
]


@override_settings(CELERY_USE_BROKER=False, CELERY_TASK_ALWAYS_EAGER=True)
class RetrievalTests(TestCase):
    def setUp(self):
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
        self._index(self.course, self.user)

    def _index(self, course, owner):
        from apps.documents.tasks import process_document_task

        document = Document(
            owner=owner,
            course=course,
            title="Lecture notes",
            original_filename="notes.pdf",
            file_type="pdf",
            file_size=len(make_pdf_bytes(LECTURE)),
        )
        document.file.save(
            "notes.pdf",
            SimpleUploadedFile("notes.pdf", make_pdf_bytes(LECTURE)),
            save=True,
        )
        process_document_task(str(document.id))
        document.refresh_from_db()
        return document

    # -- grounding ------------------------------------------------------
    def test_in_scope_question_is_answered(self):
        answer = RAGService().answer_question(
            "What is Retrieval Augmented Generation?",
            user_id=str(self.user.id),
            course_id=str(self.course.id),
        )
        self.assertEqual(answer.status, "grounded", answer.answer)
        self.assertTrue(answer.answer.strip())
        self.assertTrue(answer.chunks)

    def test_answer_carries_page_level_citations(self):
        answer = RAGService().answer_question(
            "How does chunking work?",
            user_id=str(self.user.id),
            course_id=str(self.course.id),
        )
        self.assertTrue(answer.chunks)
        chunk = answer.chunks[0]
        self.assertEqual(chunk.page_number, 1)
        self.assertIn("Lecture notes", chunk.document_title)

    def test_out_of_scope_question_is_refused(self):
        answer = RAGService().answer_question(
            "What is the boiling point of water?",
            user_id=str(self.user.id),
            course_id=str(self.course.id),
        )
        self.assertEqual(answer.status, "not_found")
        self.assertIn("not found in your uploaded material", answer.answer.lower())

    def test_refusal_message_is_in_bangla_when_asked_in_bangla(self):
        answer = RAGService().answer_question(
            "সম্পর্কে বলুন",
            user_id=str(self.user.id),
            course_id=str(self.course.id),
            language="bn",
        )
        self.assertEqual(answer.status, "not_found")
        # Bengali script lives in the Unicode block U+0980-U+09FF.
        has_bengali = any("ঀ" <= ch <= "৿" for ch in answer.answer)
        self.assertTrue(has_bengali, "expected Bangla characters in the refusal")

    # -- isolation ------------------------------------------------------
    def test_another_student_cannot_retrieve_the_material(self):
        result = RAGService().search(
            "Retrieval Augmented Generation",
            user_id=str(self.other.id),
            course_id=str(self.course.id),
        )
        self.assertEqual(result.chunks, [])

    def test_search_in_another_course_returns_nothing(self):
        result = RAGService().search(
            "Retrieval Augmented Generation",
            user_id=str(self.user.id),
            course_id=str(self.other_course.id),
        )
        self.assertEqual(result.chunks, [])

    def test_another_students_document_is_not_searchable(self):
        self._index(self.other_course, self.other)
        result = RAGService().search(
            "Retrieval Augmented Generation",
            user_id=str(self.user.id),
            course_id=str(self.course.id),
        )
        for chunk in result.chunks:
            self.assertNotIn(str(self.other_course.id), chunk.document_id)

    # -- class mode (apps/courses/access.py) ------------------------------
    def test_a_class_member_searches_the_shared_material_and_only_that(self):
        from apps.courses import access

        member = User.objects.create_user(username="carol", email="carol@test.com", password="StrongPass123!")
        own = Course.objects.create(owner=member, code="CSE403", title="Carol's own")
        question = "Retrieval Augmented Generation"
        # Before joining: nothing (the old isolation holds).
        self.assertEqual(RAGService().search(question, user_id=str(member.id), course_id=str(self.course.id)).chunks, [])
        access.join(member, access.share(self.course))
        found = RAGService().search(question, user_id=str(member.id), course_id=str(self.course.id))
        self.assertTrue(found.chunks)
        ids = {c.document_id for c in found.chunks}
        self.assertEqual(Document.objects.filter(pk__in=ids).exclude(course=self.course).count(), 0)
        # Her own course and an unshared stranger's course stay as before.
        self.assertEqual(RAGService().search(question, user_id=str(member.id), course_id=str(own.id)).chunks, [])
        self.assertEqual(RAGService().search(question, user_id=str(self.other.id), course_id=str(self.course.id)).chunks, [])
        # Leaving ends it at once.
        access.leave(member, self.course)
        self.assertEqual(RAGService().search(question, user_id=str(member.id), course_id=str(self.course.id)).chunks, [])

    def test_stop_sharing_ends_a_members_search(self):
        from apps.courses import access

        member = User.objects.create_user(username="dave", email="dave@test.com", password="StrongPass123!")
        access.join(member, access.share(self.course))
        access.stop_sharing(self.course)
        result = RAGService().search("Retrieval Augmented Generation", user_id=str(member.id), course_id=str(self.course.id))
        self.assertEqual(result.chunks, [])

    # -- vector store ---------------------------------------------------
    def test_deleting_a_document_removes_its_vectors(self):
        from apps.documents.models import Document as DocumentModel

        document = DocumentModel.objects.filter(owner=self.user).first()
        store = VectorStore()
        self.assertGreater(store.count_for_document(str(document.id)), 0)

        from apps.documents.services import DocumentIndexer

        DocumentIndexer().remove_from_index(document)
        self.assertEqual(store.count_for_document(str(document.id)), 0)

    def test_vectors_are_tagged_with_the_owner_and_course(self):
        from apps.documents.models import Document as DocumentModel

        document = DocumentModel.objects.filter(owner=self.user).first()
        store = VectorStore()
        result = store.collection.get(
            where={"document_id": str(document.id)}, include=["metadatas"]
        )
        self.assertTrue(result["ids"])
        metadata = result["metadatas"][0]
        self.assertEqual(str(metadata["user_id"]), str(self.user.id))
        self.assertEqual(str(metadata["course_id"]), str(self.course.id))
        self.assertEqual(metadata["page_number"], 1)
