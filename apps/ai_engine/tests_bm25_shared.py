"""The BM25 index is shared between worker processes through the cache.

Each test uses two ``LocalIndexCache`` objects to stand in for two gunicorn
workers: they share the Django cache (as workers share Redis) but not their
in-process indexes.
"""

from __future__ import annotations

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings

from apps.ai_engine import bm25
from apps.courses.models import Course
from apps.documents.models import Chunk, Document

User = get_user_model()


class SharedBM25Tests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user("bm", "bm@example.com", "pw-12345678")
        self.course = Course.objects.create(owner=self.user, code="OS101", title="Operating systems")
        self.worker_a = bm25.LocalIndexCache()
        self.worker_b = bm25.LocalIndexCache()
        self.document = self._document("Scheduling", ["round robin scheduling uses a time quantum"])

    def _document(self, title, texts, course=None, owner=None):
        owner = owner or self.user
        course = course or self.course
        # The version is bumped once the transaction commits.
        with self.captureOnCommitCallbacks(execute=True):
            document = Document.objects.create(
                owner=owner, course=course, title=title, original_filename=f"{title}.txt",
                file=f"documents/{title}.txt", file_type="txt", status=Document.Status.READY,
            )
            Chunk.objects.bulk_create(
                Chunk(document=document, owner=owner, course=course, index=i, text=text, page_number=1)
                for i, text in enumerate(texts)
            )
            # Processing finishes by saving the document, which bumps the version.
            document.save()
        return document

    def _search(self, worker, query, user=None, course=None):
        user = user or self.user
        course = course or self.course
        index = bm25.get_bm25_index(user.id, course.id, local_cache=worker)
        return [hit.text for hit in index.search(query, top_k=5)]

    def test_both_workers_see_a_document_added_through_either(self):
        self.assertEqual(self._search(self.worker_a, "quantum"), ["round robin scheduling uses a time quantum"])
        self.assertEqual(self._search(self.worker_b, "paging"), [])

        self._document("Memory", ["paging divides memory into fixed size frames"])

        self.assertEqual(self._search(self.worker_a, "paging"), ["paging divides memory into fixed size frames"])
        self.assertEqual(self._search(self.worker_b, "paging"), ["paging divides memory into fixed size frames"])

    def test_deleting_a_document_drops_it_from_every_worker(self):
        self._search(self.worker_a, "quantum")
        self._search(self.worker_b, "quantum")
        with self.captureOnCommitCallbacks(execute=True):
            self.document.delete()
        self.assertEqual(self._search(self.worker_a, "quantum"), [])
        self.assertEqual(self._search(self.worker_b, "quantum"), [])

    def test_a_second_worker_builds_from_the_shared_corpus_without_the_database(self):
        self._search(self.worker_a, "quantum")
        with self.assertNumQueries(0):
            hits = self._search(self.worker_b, "quantum")
        self.assertEqual(hits, ["round robin scheduling uses a time quantum"])

    def test_a_fresh_index_is_reused_without_rebuilding(self):
        self._search(self.worker_a, "quantum")
        first = bm25.get_bm25_index(self.user.id, self.course.id, local_cache=self.worker_a)
        second = bm25.get_bm25_index(self.user.id, self.course.id, local_cache=self.worker_a)
        self.assertIs(first, second)

    def test_a_cache_flush_forces_a_rebuild(self):
        self._search(self.worker_a, "quantum")
        cache.clear()
        Chunk.objects.filter(document=self.document).update(text="semaphores guard critical sections")
        self.assertEqual(self._search(self.worker_a, "semaphores"), ["semaphores guard critical sections"])

    def test_versions_are_scoped_per_user_and_course(self):
        other_course = Course.objects.create(owner=self.user, code="DB101", title="Databases")
        before = bm25.index_version(self.user.id, self.course.id)
        self._document("Joins", ["a hash join builds a table"], course=other_course)
        self.assertEqual(bm25.index_version(self.user.id, self.course.id), before)
        self.assertEqual(self._search(self.worker_a, "hash", course=other_course), ["a hash join builds a table"])
        self.assertEqual(self._search(self.worker_a, "hash"), [])

    @override_settings(BM25_LOCAL_CACHE_SIZE=2)
    def test_the_local_cache_is_a_bounded_lru(self):
        courses = [Course.objects.create(owner=self.user, code=f"C{i}", title=f"C{i}") for i in range(3)]
        for course in courses:
            self._search(self.worker_a, "anything", course=course)
        self.assertEqual(len(self.worker_a), 2)
        self.assertNotIn((str(self.user.id), str(courses[0].id)), self.worker_a)

    def test_the_version_is_not_bumped_before_the_change_commits(self):
        before = bm25.index_version(self.user.id, self.course.id)
        with self.captureOnCommitCallbacks(execute=False) as callbacks:
            self.document.save()
            self.assertEqual(bm25.index_version(self.user.id, self.course.id), before)
        self.assertTrue(callbacks)

    def test_explicit_invalidation_bumps_the_shared_version(self):
        before = bm25.index_version(self.user.id, self.course.id)
        with self.captureOnCommitCallbacks(execute=True):
            bm25.invalidate(user_id=self.user.id, course_id=self.course.id)
        self.assertNotEqual(bm25.index_version(self.user.id, self.course.id), before)

    def test_other_users_chunks_are_never_returned(self):
        stranger = User.objects.create_user("st", "st@example.com", "pw-12345678")
        their_course = Course.objects.create(owner=stranger, code="X1", title="X")
        self._document("Secret", ["quantum secrets of the stranger"], course=their_course, owner=stranger)
        self.assertEqual(self._search(self.worker_a, "secrets"), [])
