"""A search must not miss vectors the approximate index has not taken in yet.

ChromaDB stores a new vector at once, but its search index takes it in a
moment later; under load (four test workers, or a student asking right after
an upload) a search in that window found nothing and the tutor or the summary
answered "no material". The store now checks the student's scope directly
when the index returns fewer results than asked for.
"""

from __future__ import annotations

import math

from django.test import SimpleTestCase, override_settings

from apps.ai_engine.vector_store import VectorStore


def _unit(values):
    norm = math.sqrt(sum(v * v for v in values))
    return [v / norm for v in values]


class _Collection:
    """Index lags behind the stored rows: ``query`` misses what ``get`` has."""

    def __init__(self, rows, indexed=()):
        self.rows = rows  # id -> (embedding, text, metadata)
        self.indexed = set(indexed)
        self.get_calls = []

    def _match(self, metadata, where):
        if "$and" in where:
            return all(self._match(metadata, part) for part in where["$and"])
        (key, value), = where.items()
        if isinstance(value, dict) and "$in" in value:
            return metadata.get(key) in value["$in"]
        return metadata.get(key) == value

    def query(self, *, query_embeddings, n_results, where, include):
        hits = [i for i, (_e, _t, m) in self.rows.items() if i in self.indexed and self._match(m, where)]
        q = query_embeddings[0]
        dist = {i: 1 - sum(a * b for a, b in zip(q, self.rows[i][0])) for i in hits}
        hits.sort(key=lambda i: dist[i])
        hits = hits[:n_results]
        return {"ids": [hits], "documents": [[self.rows[i][1] for i in hits]],
                "metadatas": [[self.rows[i][2] for i in hits]], "distances": [[dist[i] for i in hits]]}

    def get(self, *, where, include, limit=None):
        self.get_calls.append(limit)
        ids = [i for i, (_e, _t, m) in self.rows.items() if self._match(m, where)][:limit]
        return {"ids": ids, "embeddings": [self.rows[i][0] for i in ids],
                "documents": [self.rows[i][1] for i in ids], "metadatas": [self.rows[i][2] for i in ids]}

    def count(self):
        return len(self.rows)


def _meta(user, course, doc="d1"):
    return {"user_id": user, "course_id": course, "document_id": doc, "document_title": "notes.pdf",
            "page_number": 1, "page_label": "Page"}


class ExactScopeCheckTests(SimpleTestCase):
    def store(self, collection):
        class _Store(VectorStore):
            pass

        _Store.collection = property(lambda _self: collection)  # a subclass: VectorStore itself is untouched
        store = _Store(path="/nonexistent", collection_name="probe")
        store._empty_retry_used = True  # isolate the new check from the empty-result retry
        return store

    def test_a_vector_the_index_has_not_taken_in_is_still_found_and_scored(self):
        rows = {
            "new": (_unit([1, 0, 0]), "fresh passage", _meta("u1", "c1")),
            "old": (_unit([0, 1, 0]), "older passage", _meta("u1", "c1")),
            "other": (_unit([1, 0, 0]), "someone else's", _meta("u2", "c2")),
        }
        store = self.store(_Collection(rows, indexed={"old", "other"}))
        chunks = store.query(embedding=_unit([1, 0.1, 0]), user_id="u1", course_id="c1", top_k=5)
        self.assertEqual([c.chunk_id for c in chunks], ["new", "old"])  # exact cosine order
        self.assertGreater(chunks[0].similarity, 0.99)
        self.assertNotIn("other", [c.chunk_id for c in chunks])  # the scope still applies

    def test_a_full_result_does_not_scan(self):
        rows = {f"r{i}": (_unit([1, i, 0]), "t", _meta("u1", "c1")) for i in range(4)}
        collection = _Collection(rows, indexed=set(rows))
        chunks = self.store(collection).query(embedding=_unit([1, 0, 0]), user_id="u1", course_id="c1", top_k=3)
        self.assertEqual(len(chunks), 3)
        self.assertEqual(collection.get_calls, [])

    @override_settings(CHROMA_EXACT_SCAN_LIMIT=2)
    def test_the_scan_is_capped(self):
        rows = {f"r{i}": (_unit([1, i, 0]), "t", _meta("u1", "c1")) for i in range(5)}
        collection = _Collection(rows, indexed=())
        chunks = self.store(collection).query(embedding=_unit([1, 0, 0]), user_id="u1", course_id="c1", top_k=4)
        self.assertEqual(collection.get_calls, [2])
        self.assertEqual(len(chunks), 2)

    @override_settings(CHROMA_EXACT_SCAN_LIMIT=0)
    def test_the_check_can_be_switched_off(self):
        rows = {"new": (_unit([1, 0, 0]), "fresh", _meta("u1", "c1"))}
        collection = _Collection(rows, indexed=())
        self.assertEqual(self.store(collection).query(embedding=_unit([1, 0, 0]), user_id="u1", course_id="c1"), [])
        self.assertEqual(collection.get_calls, [])
