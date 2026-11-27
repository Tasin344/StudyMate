"""ChromaDB vector store.

Every embedding written here carries metadata identifying its owner, course
and document.  Retrieval *always* applies a ``where`` filter built from the
authenticated user and the selected course, so a student can never retrieve
another student's material even if an id is guessed.

The collection is created with the cosine space so that ChromaDB's returned
distance is ``1 - cosine_similarity``.

Sharing the store between processes
-----------------------------------
The app runs a web process that answers the tutor and a Celery worker that
indexes documents, and both open the same ``chroma_data`` directory.  A
ChromaDB client keeps the collection's search index in memory, so a client
that was opened before the worker wrote a vector does not know that vector
and fails the search with ``Error finding id``.

The store therefore keeps a *generation* marker next to the database: every
write replaces it with a fresh token, and every read checks it.  When the
token has changed the cached client is dropped and opened again, which picks
the worker's vectors up.  The marker is written while the cross-process lock
is held, so a reader never sees a token that points at a half-written
index.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Sequence

from django.conf import settings

from .chroma_lock import chroma_lock
from .exceptions import VectorStoreError

logger = logging.getLogger("studymate.ai")

#: Name of the file that records which version of the store is on disk.
GENERATION_FILENAME = ".studymate.chroma.generation"


@dataclass
class RetrievedChunk:
    """A chunk returned by a similarity search."""

    chunk_id: str
    text: str
    document_id: str
    document_title: str
    page_number: int
    page_label: str
    similarity: float
    metadata: dict

    @property
    def citation(self) -> str:
        return f"{self.document_title} · {self.page_label} {self.page_number}"


class _LockedCollection:
    """Proxy that takes the cross-process ChromaDB lock around every call.

    ChromaDB's persistent client is not safe to use from two processes at the
    same time: concurrent writes corrupt the search index and the vectors
    stop being findable.  The app runs a web process and a Celery worker
    against the same directory, so every call has to be serialised.  See
    :mod:`apps.ai_engine.chroma_lock` for the details.

    The proxy is transparent - attribute access is forwarded to the real
    collection, and every method call is wrapped in the lock.
    """

    def __init__(self, collection, lock_dir: str):
        self._collection = collection
        self._lock_dir = lock_dir

    def __getattr__(self, name: str):
        attribute = getattr(self._collection, name)
        if not callable(attribute):
            return attribute

        def wrapper(*args, **kwargs):
            with chroma_lock(self._lock_dir):
                return attribute(*args, **kwargs)

        wrapper.__name__ = getattr(attribute, "__name__", name)
        wrapper.__doc__ = getattr(attribute, "__doc__", None)
        return wrapper

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<LockedCollection {self._collection!r}>"


class VectorStore:
    """Persistent ChromaDB collection used for retrieval.

    The Chroma client is expensive to construct, so one is shared per
    process - but only for as long as the store is unchanged.  When another
    process writes to the collection the cached client is dropped and opened
    again, because its in-memory search index does not know the new vectors.
    """

    _client = None
    _collection = None
    _collection_key = None
    _generation = None
    _lock = threading.Lock()

    def __init__(self, path: str | None = None, collection_name: str | None = None):
        self.path = str(path or settings.CHROMA_DIR)
        self.collection_name = collection_name or settings.CHROMA_COLLECTION
        self._empty_retry_used = False

    # -- client ---------------------------------------------------------
    @classmethod
    def _get_collection(cls, path: str, name: str):
        """Return the collection, opening a client if there is not one.

        The cached client is only good while the store is unchanged.  When
        another process has written to it, the client is dropped and opened
        again so that its search index knows the new vectors.
        """
        key = (str(path), str(name))
        generation = _read_generation(path)
        if cls._is_current(key, generation):
            return cls._collection

        # Opening the client is done without the class lock held, because
        # opening takes the cross-process lock and the two must never be
        # taken in the opposite order.
        client, collection = cls._open_client(path, name)

        with cls._lock:
            generation = _read_generation(path)
            if cls._is_current(key, generation):
                # Another thread opened the collection while this one was
                # opening its own; keep the first and throw this one away.
                retired = client
                client = None
            else:
                retired = cls._client
                cls._client = client
                cls._collection = _LockedCollection(collection, path)
                cls._collection_key = key
                cls._generation = generation
                logger.info("ChromaDB collection '%s' ready at %s", name, path)
        _close_client(retired)
        return cls._collection

    @staticmethod
    def _open_client(path: str, name: str):
        """Open a ChromaDB client and its collection."""
        import chromadb
        from chromadb.config import Settings as ChromaSettings

        # Opening the client touches the on-disk index, so it happens under
        # the cross-process lock as well.
        with chroma_lock(path):
            client = chromadb.PersistentClient(
                path=path,
                settings=ChromaSettings(anonymized_telemetry=False, allow_reset=True),
            )
            collection = client.get_or_create_collection(
                name=name,
                metadata={
                    # Cosine space: distance = 1 - cosine similarity.
                    "hnsw:space": "cosine",
                    # Keep the index and the metadata store in step; see
                    # CHROMA_HNSW_SYNC_THRESHOLD in the settings.
                    "hnsw:sync_threshold": settings.CHROMA_HNSW_SYNC_THRESHOLD,
                    "hnsw:batch_size": settings.CHROMA_HNSW_BATCH_SIZE,
                },
            )
        _warn_about_write_parameters(collection)
        return client, collection

    @classmethod
    def _is_current(cls, key, generation) -> bool:
        """Is the cached client still in step with what is on disk?"""
        return (
            cls._collection is not None
            and cls._collection_key == key
            and cls._generation == generation
        )

    @classmethod
    def _note_generation(cls, path: str, token: str) -> None:
        """Remember a generation this process has just written.

        Without this the very next read would see a different token and
        open a new client for no reason.
        """
        if cls._collection_key is not None and cls._collection_key[0] == str(path):
            cls._generation = token

    @property
    def collection(self):
        return self._get_collection(self.path, self.collection_name)

    @classmethod
    def reset(cls) -> None:
        """Drop the cached client/collection.

        The client is closed as well: ChromaDB keeps the database file open
        for as long as it lives, and on Windows an open file cannot be
        deleted - which matters when the test suite empties its own store
        between runs.
        """
        with cls._lock:
            client = cls._client
            cls._collection = None
            cls._collection_key = None
            cls._generation = None
            cls._client = None

        _close_client(client)

    def drop_collection(self) -> bool:
        """Delete the whole collection so that it is built again from scratch.

        This is the only way out of a state where the vectors are stored but
        no longer findable, because the damaged index cannot be repaired in
        place.

        Returns:
            True when the collection was dropped.
        """
        import chromadb
        from chromadb.config import Settings as ChromaSettings

        try:
            with chroma_lock(self.path):
                client = chromadb.PersistentClient(
                    path=self.path,
                    settings=ChromaSettings(anonymized_telemetry=False, allow_reset=True),
                )
                client.delete_collection(name=self.collection_name)
                _bump_generation(self.path)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Could not drop the collection: %s", exc)
            return False
        finally:
            type(self).reset()
        return True

    def prune_orphaned_segments(self) -> int:
        """Remove the files of collections that ChromaDB no longer knows.

        Dropping a collection removes it from ChromaDB's database but leaves
        the directory of its vector segment on disk, so a rebuild that does
        not clean up leaves the old index behind and the directory grows with
        every rebuild.

        The files of a collection that is still open cannot be removed, so
        this removes what it can and leaves the rest.

        Returns:
            The number of directories that were removed.
        """
        with chroma_lock(self.path):
            return _prune_orphaned_segments(self.path)

    # -- writing --------------------------------------------------------
    def upsert(
        self,
        *,
        ids: Sequence[str],
        embeddings: Sequence[Sequence[float]],
        documents: Sequence[str],
        metadatas: Sequence[dict],
    ) -> int:
        """Insert or replace embeddings.

        Returns:
            The number of vectors written.
        """
        if not ids:
            return 0

        try:
            # The generation is bumped while the lock is held, so a reader
            # that notices the new token also sees the finished write.
            with chroma_lock(self.path):
                self.collection.upsert(
                    ids=list(ids),
                    embeddings=[list(map(float, vec)) for vec in embeddings],
                    documents=list(documents),
                    metadatas=[_clean_metadata(m) for m in metadatas],
                )
                token = _bump_generation(self.path)
            self._note_generation(self.path, token)
        except Exception as exc:  # noqa: BLE001
            raise VectorStoreError(f"Failed to write embeddings: {exc}") from exc

        return len(ids)

    def delete_document(self, document_id: str) -> int:
        """Remove every vector belonging to one document.

        Returns:
            The number of vectors deleted.
        """
        try:
            with chroma_lock(self.path):
                result = self.collection.delete(where={"document_id": str(document_id)})
                token = _bump_generation(self.path)
            self._note_generation(self.path, token)
        except Exception as exc:  # noqa: BLE001
            raise VectorStoreError(f"Failed to delete vectors: {exc}") from exc
        return _delete_count(result)

    def retag_document(self, document_id: str, *, user_id: str, course_id: str) -> int:
        """Point a document's vectors at its (new) owner and course.

        Searches are filtered by these tags, so a vector whose tags disagree
        with its document is invisible to the document's owner. The vectors
        themselves are unchanged; only the metadata is rewritten.

        Returns:
            The number of vectors whose tags changed.
        """
        try:
            with chroma_lock(self.path):
                found = self.collection.get(where={"document_id": str(document_id)}, include=["metadatas"])
                ids, metadatas = [], []
                for vector_id, metadata in zip(found.get("ids") or [], found.get("metadatas") or []):
                    metadata = dict(metadata or {})
                    if metadata.get("user_id") == str(user_id) and metadata.get("course_id") == str(course_id):
                        continue
                    metadata["user_id"], metadata["course_id"] = str(user_id), str(course_id)
                    ids.append(vector_id)
                    metadatas.append(metadata)
                if ids:
                    self.collection.update(ids=ids, metadatas=metadatas)
                    token = _bump_generation(self.path)
                else:
                    token = None
            if token:
                self._note_generation(self.path, token)
        except Exception as exc:  # noqa: BLE001
            raise VectorStoreError(f"Failed to re-tag vectors: {exc}") from exc
        return len(ids)

    def delete_course(self, course_id: str) -> int:
        """Remove every vector belonging to one course."""
        try:
            with chroma_lock(self.path):
                result = self.collection.delete(where={"course_id": str(course_id)})
                token = _bump_generation(self.path)
            self._note_generation(self.path, token)
        except Exception as exc:  # noqa: BLE001
            raise VectorStoreError(f"Failed to delete vectors: {exc}") from exc
        return _delete_count(result)

    # -- reading --------------------------------------------------------
    def query(
        self,
        *,
        embedding: Sequence[float],
        user_id: str,
        course_id: str | None = None,
        document_ids: Sequence[str] | None = None,
        top_k: int = 6,
        where: dict | None = None,
        query_text: str | None = None,
    ) -> list[RetrievedChunk]:
        """Run a similarity search restricted to one user (and course).

        The user filter is mandatory and is always applied, so a search can
        never cross the ownership boundary even if a caller passes a bad
        ``where`` clause.

        Args:
            embedding: the query vector.
            user_id: the authenticated user's id; the search is scoped to it.
            course_id: restrict to a single course when given.
            document_ids: restrict to specific documents when given.
            top_k: number of results to return.
            where: additional metadata filter, ANDed with the mandatory ones.
            query_text: the raw query text.  When given, the score is the
                overlap coefficient rather than the cosine similarity, which
                measures how much of the question a passage covers.  The
                fallback provider uses this because its hashed vectors are
                lexical rather than semantic.

        Returns:
            A list of :class:`RetrievedChunk`, most similar first.
        """
        filters: list[dict] = [{"user_id": str(user_id)}]
        if course_id:
            filters.append({"course_id": str(course_id)})
        if document_ids:
            filters.append({"document_id": {"$in": [str(d) for d in document_ids]}})
        if where:
            filters.append(where)

        result = self._run_query(embedding, filters, top_k)

        chunks = self._parse_results(result)

        if len(chunks) < top_k:
            chunks = self._complete_from_scope(chunks, embedding, filters, top_k)

        if not chunks:
            chunks = self._retry_empty(embedding, filters, top_k)

        if query_text:
            chunks = self._rescore_by_overlap(chunks, query_text)

        return chunks

    def _complete_from_scope(self, chunks: list[RetrievedChunk], embedding, filters: list[dict],
                             top_k: int) -> list[RetrievedChunk]:
        """Add the scope's vectors the approximate index did not return.

        ChromaDB stores a new vector at once but its search index takes it in
        a moment later, so a search right after an upload (or under load) can
        miss it. Fewer results than asked for means the index may be behind;
        the student's scope is read directly (``get`` does not use the index)
        and the missing vectors are scored exactly. Capped by
        ``CHROMA_EXACT_SCAN_LIMIT`` (0 switches the check off).
        """
        limit = int(getattr(settings, "CHROMA_EXACT_SCAN_LIMIT", 2000) or 0)
        if limit <= 0:
            return chunks
        try:
            found = self.collection.get(
                where=_combine_filters(filters), include=["embeddings", "documents", "metadatas"], limit=limit
            )
        except Exception:  # noqa: BLE001 - the index's own result still stands
            logger.debug("Exact scope check failed", exc_info=True)
            return chunks
        seen = {chunk.chunk_id for chunk in chunks}
        ids = list(found.get("ids") or [])
        embeddings = found.get("embeddings")
        embeddings = list(embeddings) if embeddings is not None else []
        documents = list(found.get("documents") or [])
        metadatas = list(found.get("metadatas") or [])
        query = [float(value) for value in embedding]
        query_norm = sum(value * value for value in query) ** 0.5
        missing = {"ids": [], "documents": [], "metadatas": [], "distances": []}
        for index, chunk_id in enumerate(ids):
            if str(chunk_id) in seen or index >= len(embeddings) or embeddings[index] is None:
                continue
            vector = [float(value) for value in embeddings[index]]
            norm = sum(value * value for value in vector) ** 0.5
            similarity = (sum(a * b for a, b in zip(query, vector)) / (query_norm * norm)) if query_norm and norm else 0.0
            missing["ids"].append(chunk_id)
            missing["documents"].append(documents[index] if index < len(documents) else "")
            missing["metadatas"].append(metadatas[index] if index < len(metadatas) else {})
            missing["distances"].append(1.0 - similarity)
        if not missing["ids"]:
            return chunks
        logger.info("Vector search: %d in-scope vector(s) were not in the index yet; scored exactly.",
                    len(missing["ids"]))
        extra = self._parse_results({key: [value] for key, value in missing.items()})
        merged = sorted([*chunks, *extra], key=lambda chunk: chunk.similarity, reverse=True)
        return merged[: max(1, int(top_k))]

    def _retry_empty(self, embedding, filters: list[dict], top_k: int) -> list:
        """Look again when a search found nothing but the store is not empty.

        A client that was opened while another process was still writing
        can return an empty result instead of an error: the metadata store
        already lists the new vector, but the index does not hold it yet.
        Waiting a moment and searching again with a fresh client finds it.
        """
        if self._empty_retry_used:
            return []
        self._empty_retry_used = True
        try:
            if not self.count():
                # The collection really is empty, so there is nothing to find.
                return []
        except VectorStoreError:
            return []

        time.sleep(0.15)
        type(self).reset()
        try:
            result = self._run_query(embedding, filters, top_k)
        except VectorStoreError:
            return []
        return self._parse_results(result)

    def _run_query(self, embedding, filters: list[dict], top_k: int) -> dict:
        """Run the search, retrying against a fresh client when it fails.

        A client that was opened before another process wrote to the
        collection raises ``Error finding id``, because its in-memory index
        does not know the new vectors.  Dropping the cached client and
        running the search again fixes that.

        ChromaDB writes to a log that reaches the index a moment later, so
        a client that was opened immediately after the write can still miss
        the newest vectors.  The search is therefore repeated a few times
        with a growing pause before the result is accepted.
        """
        delays = (0.0, 0.05, 0.2, 0.5)
        last_error: Exception | None = None

        for attempt, delay in enumerate(delays):
            if delay:
                time.sleep(delay)
            try:
                return self.collection.query(
                    query_embeddings=[list(map(float, embedding))],
                    n_results=max(1, int(top_k)),
                    where=_combine_filters(filters),
                    include=["documents", "metadatas", "distances"],
                )
            except Exception as exc:  # noqa: BLE001
                last_error = exc
                logger.info(
                    "Vector search failed (%s); retrying with a fresh client.", exc
                )
                type(self).reset()

        raise VectorStoreError(f"Vector search failed: {last_error}") from last_error

    @staticmethod
    def _rescore_by_overlap(chunks: list[RetrievedChunk], query_text: str) -> list[RetrievedChunk]:
        """Re-score the results by how much of the query each passage (with its title) covers."""
        from .bm25 import titled_overlap

        for chunk in chunks:
            chunk.similarity = titled_overlap(query_text, chunk.document_title, chunk.text)

        chunks.sort(key=lambda chunk: chunk.similarity, reverse=True)
        return chunks

    def _parse_results(self, result: dict) -> list[RetrievedChunk]:
        ids = (result.get("ids") or [[]])[0]
        documents = (result.get("documents") or [[]])[0]
        metadatas = (result.get("metadatas") or [[]])[0]
        distances = (result.get("distances") or [[]])[0]

        chunks: list[RetrievedChunk] = []
        for index, chunk_id in enumerate(ids):
            metadata = dict(metadatas[index] or {}) if index < len(metadatas) else {}
            distance = float(distances[index]) if index < len(distances) else 1.0
            # Cosine space: distance = 1 - similarity.
            similarity = max(0.0, min(1.0, 1.0 - distance))
            chunks.append(
                RetrievedChunk(
                    chunk_id=str(chunk_id),
                    text=(documents[index] if index < len(documents) else "") or "",
                    document_id=str(metadata.get("document_id", "")),
                    document_title=str(metadata.get("document_title", "Unknown document")),
                    page_number=int(metadata.get("page_number", 1) or 1),
                    page_label=str(metadata.get("page_label", "Page")),
                    similarity=similarity,
                    metadata=metadata,
                )
            )
        return chunks

    def chunks_in_scope(self, *, user_id: str, course_id: str, document_ids: list[str] | None = None) -> list[RetrievedChunk]:
        """Every stored chunk of one student's course (optionally some documents).

        Scoped like :meth:`query`; the chunks are unscored (similarity 0).
        """
        filters: list[dict] = [{"user_id": str(user_id)}, {"course_id": str(course_id)}]
        if document_ids:
            filters.append({"document_id": {"$in": [str(d) for d in document_ids]}})
        try:
            found = self.collection.get(where=_combine_filters(filters), include=["documents", "metadatas"])
        except Exception as exc:  # noqa: BLE001
            raise VectorStoreError(f"Failed to read chunks: {exc}") from exc
        result = {
            "ids": [found.get("ids") or []],
            "documents": [found.get("documents") or []],
            "metadatas": [found.get("metadatas") or []],
            "distances": [[1.0] * len(found.get("ids") or [])],
        }
        return self._parse_results(result)

    # -- maintenance ----------------------------------------------------
    def count(self) -> int:
        try:
            return self.collection.count()
        except Exception as exc:  # noqa: BLE001
            raise VectorStoreError(f"Failed to count vectors: {exc}") from exc

    def count_for_document(self, document_id: str) -> int:
        try:
            result = self.collection.get(where={"document_id": str(document_id)})
            return len(result.get("ids") or [])
        except Exception as exc:  # noqa: BLE001
            raise VectorStoreError(f"Failed to count vectors: {exc}") from exc


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


def _generation_path(chroma_dir: str | os.PathLike) -> Path:
    """Return the path of the file that records the store's version."""
    return Path(chroma_dir) / GENERATION_FILENAME


def _read_generation(chroma_dir: str | os.PathLike) -> str:
    """Read the current generation token of the store.

    An empty token means "no marker", which is what a store that has never
    been written to looks like.
    """
    try:
        return _generation_path(chroma_dir).read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _bump_generation(chroma_dir: str | os.PathLike) -> str:
    """Record a new version of the store.

    Readers compare the token they last saw with the one on disk; a
    difference means another process wrote to the collection and the cached
    client has to be opened again.

    Returns:
        The new token.
    """
    path = _generation_path(chroma_dir)
    token = f"{time.time_ns()}-{os.urandom(4).hex()}"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(token)
    except OSError as exc:  # noqa: PERF203
        logger.warning("Could not record the vector store generation: %s", exc)
    return token


def _close_client(client) -> None:
    """Close a ChromaDB client, ignoring failures."""
    if client is None:
        return
    try:
        client.close()
    except Exception as exc:  # noqa: BLE001
        logger.debug("Closing the ChromaDB client failed: %s", exc)


def _prune_orphaned_segments(chroma_dir: str | os.PathLike) -> int:
    """Remove the segment directories of collections that no longer exist.

    ChromaDB keeps the files of a collection in a directory named after the
    id of its segment, and dropping a collection removes the collection and
    its segment rows from ChromaDB's database *without* removing those
    directories.  Every rebuild would therefore leave the previous index
    behind and the ChromaDB directory would grow without bound.

    A directory that no live collection refers to is left over, so that is
    what is removed here.  The files of a collection that is still open are
    locked on Windows; those are removed by the next run.

    Returns:
        The number of directories that were removed.
    """
    import shutil
    import sqlite3
    import uuid

    directory = Path(chroma_dir)
    database = directory / "chroma.sqlite3"
    if not database.exists():
        return 0

    try:
        connection = sqlite3.connect(str(database))
        try:
            live = {
                str(row[0]) for row in connection.execute("select id from collections")
            }
            segments = connection.execute("select id, collection from segments").fetchall()
        finally:
            connection.close()
    except sqlite3.Error as exc:
        logger.debug("Could not read the segment list: %s", exc)
        return 0

    # The segments of the collections that still exist are the directories
    # that have to be kept.
    kept = {
        str(segment_id)
        for segment_id, collection_id in segments
        if str(collection_id) in live
    }

    removed = 0
    for entry in directory.iterdir():
        if not entry.is_dir() or entry.name in kept:
            continue
        try:
            uuid.UUID(entry.name)
        except ValueError:
            # Only the directories that ChromaDB named after a segment
            # belong to ChromaDB; anything else is left alone.
            continue
        try:
            shutil.rmtree(entry)
        except OSError as exc:
            # The files of a collection that is still open are locked on
            # Windows; they are removed by the next run.
            logger.info("Could not remove the segment directory: %s", exc)
            continue
        removed += 1
    return removed


def _warn_about_write_parameters(collection) -> None:
    """Warn when a collection still uses ChromaDB's default write parameters.

    ChromaDB only applies ``hnsw:sync_threshold`` and ``hnsw:batch_size`` when
    the collection is *created*, and it refuses to change the parameters of an
    existing collection.  A collection that was created before the app's
    settings existed therefore keeps the large defaults, under which the
    map from vector id to index label is only written to disk every thousand
    records.  A process that stops before then leaves vectors in the metadata
    store that the search index can no longer find, and the tutor answers
    "not found in your material" for material the student really did upload.

    The repair is to rebuild the collection with ``manage.py reindex_vectors
    --drop``, which recreates it with the configured parameters.
    """
    try:
        metadata = collection.metadata or {}
    except Exception:  # noqa: BLE001
        return
    if not metadata:
        return

    threshold = metadata.get("hnsw:sync_threshold")
    batch = metadata.get("hnsw:batch_size")
    if threshold == settings.CHROMA_HNSW_SYNC_THRESHOLD and batch == settings.CHROMA_HNSW_BATCH_SIZE:
        return

    logger.warning(
        "ChromaDB collection '%s' was created with the write parameters "
        "sync_threshold=%s and batch_size=%s, not the configured %s and %s. "
        "Rebuild it with 'manage.py reindex_vectors --drop' to keep the search "
        "index and the metadata store in step.",
        getattr(collection, "name", "?"),
        threshold,
        batch,
        settings.CHROMA_HNSW_SYNC_THRESHOLD,
        settings.CHROMA_HNSW_BATCH_SIZE,
    )


def _combine_filters(filters: list[dict]) -> dict:
    """AND together several metadata filters into one ``where`` clause."""
    if not filters:
        return {}
    if len(filters) == 1:
        return filters[0]
    return {"$and": filters}


def _clean_metadata(metadata: dict) -> dict:
    """ChromaDB only accepts scalar metadata values.

    Nested structures are flattened and ``None`` values are dropped, since
    Chroma rejects them.
    """
    cleaned: dict[str, Any] = {}
    for key, value in (metadata or {}).items():
        if value is None:
            continue
        if isinstance(value, (str, int, float, bool)):
            cleaned[str(key)] = value
        elif isinstance(value, (list, tuple)):
            # Store lists as a delimited string; Chroma has no list type.
            cleaned[str(key)] = "|".join(str(v) for v in value)
        else:
            cleaned[str(key)] = str(value)
    return cleaned


def _delete_count(result) -> int:
    """Extract a deleted-count from the various Chroma delete responses."""
    if result is None:
        return 0
    if isinstance(result, int):
        return result
    if isinstance(result, dict):
        for key in ("ids", "deleted", "count"):
            if key in result:
                value = result[key]
                return len(value) if isinstance(value, (list, tuple)) else int(value)
    return 0


def build_metadata(
    *,
    user_id: str,
    course_id: str,
    document_id: str,
    document_title: str,
    page_number: int,
    page_label: str,
    chunk_index: int,
    file_type: str = "",
) -> dict:
    """Build the metadata dict stored alongside each embedding."""
    return {
        "user_id": str(user_id),
        "course_id": str(course_id),
        "document_id": str(document_id),
        "document_title": document_title,
        "page_number": int(page_number),
        "page_label": page_label,
        "chunk_index": int(chunk_index),
        "file_type": file_type,
    }
