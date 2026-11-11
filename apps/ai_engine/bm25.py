"""In-memory BM25 index built over the existing ``Chunk`` table.

The relational ``Chunk`` rows remain the source of truth: this module only
holds a transient, per-scope (user, course) BM25 index in process memory so
that a lexical retriever can run alongside the dense (ChromaDB) one.  A new
upload invalidates the cached index and it is rebuilt lazily on the next
search.
"""

from __future__ import annotations

import logging
import threading
from typing import Any, Iterable, Sequence

from django.conf import settings

logger = logging.getLogger("studymate.ai")

#: Cached indexes keyed by (user_id, course_id).
_INDEX_CACHE: dict[tuple[str, str], "BM25Index"] = {}
_CACHE_LOCK = threading.Lock()


def _tokenize(text: str) -> list[str]:
    """Tokenise and stem text for BM25."""
    try:
        from .dev_provider import tokenize as _tokenize_text
    except Exception:  # noqa: BLE001
        _tokenize_text = None
    if _tokenize_text is None:
        import re

        tokens = re.findall(r"\w+", (text or "").lower())
    else:
        tokens = _tokenize_text(text or "")
    try:
        from .stemmer import stem as _stem

        tokens = [_stem(tok) for tok in tokens]
    except Exception:  # noqa: BLE001
        pass
    return [str(tok) for tok in tokens if tok]


def _page_label(document) -> str:
    file_type = getattr(document, "file_type", "") or ""
    if str(file_type).lower() == "pptx":
        return "Slide"
    if str(file_type).lower() == "txt":
        return "Section"
    return "Page"


def _chunk_to_retrieved(chunk, score: float, *, max_score: float = 1.0) -> Any:
    from .vector_store import RetrievedChunk

    document = getattr(chunk, "document", None)
    document_id = str(getattr(chunk, "document_id", "") or getattr(document, "id", "") or "")
    document_title = ""
    if document is not None:
        document_title = getattr(document, "title", "") or ""
    if not document_title:
        document_title = str(getattr(chunk, "document_title", "Unknown document") or "Unknown document")

    page_number = int(getattr(chunk, "page_number", 1) or 1)
    page_label = _page_label(document) if document is not None else "Page"
    metadata = {
        "user_id": str(getattr(chunk, "owner_id", "") or ""),
        "course_id": str(getattr(chunk, "course_id", "") or ""),
        "document_id": document_id,
        "document_title": document_title,
        "page_number": page_number,
        "page_label": page_label,
        "chunk_index": int(getattr(chunk, "index", 0) or 0),
    }

    similarity = 0.0
    try:
        if max_score and max_score > 0:
            similarity = float(score) / float(max_score)
    except (TypeError, ValueError, ZeroDivisionError):
        similarity = 0.0
    similarity = max(0.0, min(1.0, similarity))

    chunk_id = str(getattr(chunk, "id", "") or getattr(chunk, "chunk_id", "") or "")
    # Align with ChromaDB's stable ids so dense and lexical hits for the
    # same passage deduplicate during RRF fusion.
    try:
        from apps.core.utils import stable_id

        document_id_for_stable = document_id
        if document is not None and getattr(document, "id", None) is not None:
            document_id_for_stable = str(document.id)
        if document_id_for_stable and hasattr(chunk, "index"):
            chunk_id = stable_id(
                document_id_for_stable,
                getattr(chunk, "index", 0),
                page_number,
                getattr(chunk, "char_start", 0),
            )
    except Exception:  # noqa: BLE001
        pass

    return RetrievedChunk(
        chunk_id=chunk_id,
        text=str(getattr(chunk, "text", "") or ""),
        document_id=document_id,
        document_title=document_title,
        page_number=page_number,
        page_label=page_label,
        similarity=similarity,
        metadata=metadata,
    )


class BM25Index:
    """A lazily-built, in-memory BM25 index for one (user, course) scope."""

    def __init__(
        self,
        user_id: Any = None,
        course_id: Any = None,
        *,
        chunks: Sequence[Any] | None = None,
        store: Any = None,
        **kwargs,
    ):
        # Accept a variety of keyword names used by callers.
        if user_id is None:
            user_id = kwargs.get("user") or kwargs.get("owner_id") or kwargs.get("owner")
        if course_id is None:
            course_id = kwargs.get("course") or kwargs.get("course_id")
        if chunks is None:
            chunks = kwargs.get("documents") or kwargs.get("corpus")
        self.user_id = None if user_id is None else str(user_id)
        self.course_id = None if course_id is None else str(course_id)
        self.store = store
        self._provided_chunks = list(chunks) if chunks is not None else None
        self._chunks: list[Any] = []
        self._bm25: Any = None
        self._generation: Any = None
        self._lock = threading.Lock()

    # -- building -------------------------------------------------------
    def _current_generation(self, user_id: str, course_id: str) -> Any:
        try:
            from apps.documents.models import Chunk

            qs = Chunk.objects.filter(owner_id=user_id, course_id=course_id)
            count = qs.count()
            # Use the latest created_at as a generation marker too.
            latest = qs.order_by("-created_at").values_list("created_at", flat=True).first()
            return (count, str(latest) if latest is not None else "")
        except Exception:  # noqa: BLE001
            return None

    def _load_chunks_from_db(self, user_id: str, course_id: str) -> list[Any]:
        try:
            from apps.documents.models import Chunk

            qs = Chunk.objects.filter(owner_id=user_id, course_id=course_id).select_related("document")
            return list(qs)
        except Exception as exc:  # noqa: BLE001
            logger.debug("BM25 could not load chunks: %s", exc)
            return []

    def build(self, *args, **kwargs) -> "BM25Index":
        # Flexible positional handling:
        #   build() / build(user_id, course_id) / build(chunks) / build(chunks, user_id, course_id)
        if args:
            # If the first positional is a list/tuple of chunks/documents, treat as chunks.
            if isinstance(args[0], (list, tuple)) and not isinstance(args[0], (str, bytes)):
                kwargs.setdefault("chunks", list(args[0]))
                args = args[1:]
            # Remaining positionals are user_id, course_id (in that order).
            if len(args) >= 1 and "user_id" not in kwargs and "course_id" not in kwargs:
                kwargs["user_id"] = args[0]
                args = args[1:]
            if len(args) >= 1 and "course_id" not in kwargs:
                kwargs["course_id"] = args[0]
                args = args[1:]

        if "user_id" in kwargs:
            self.user_id = None if kwargs["user_id"] is None else str(kwargs["user_id"])
        if "course_id" in kwargs:
            self.course_id = None if kwargs["course_id"] is None else str(kwargs["course_id"])
        if "chunks" in kwargs and kwargs["chunks"] is not None:
            self._provided_chunks = list(kwargs["chunks"])
        if "force" in kwargs:
            force = bool(kwargs["force"])
        else:
            force = False

        uid = self.user_id
        cid = self.course_id

        with self._lock:
            if self._provided_chunks is not None and (uid is None or cid is None):
                # Build from provided chunks without DB scope.
                self._chunks = list(self._provided_chunks)
                self._build_bm25()
                self._generation = "provided"
                return self

            if uid is None or cid is None:
                # Nothing to scope; leave empty.
                self._chunks = []
                self._bm25 = None
                self._generation = None
                return self

            generation = self._current_generation(uid, cid)
            if (not force) and self._bm25 is not None and self._generation == generation:
                return self

            if self._provided_chunks is not None:
                chunks_list = list(self._provided_chunks)
            else:
                chunks_list = self._load_chunks_from_db(uid, cid)

            self._chunks = chunks_list
            self._build_bm25()
            self._generation = generation
            return self

    def _build_bm25(self) -> None:
        self._bm25 = None
        if not self._chunks:
            return
        try:
            from rank_bm25 import BM25Okapi
        except Exception as exc:  # noqa: BLE001
            logger.warning("rank_bm25 unavailable: %s", exc)
            self._bm25 = None
            return
        corpus = []
        for chunk in self._chunks:
            text = getattr(chunk, "text", None)
            if text is None and isinstance(chunk, dict):
                text = chunk.get("text", "")
            corpus.append(_tokenize(str(text or "")))
        # rank_bm25 needs at least one non-empty document.
        if not any(corpus):
            self._bm25 = None
            return
        try:
            self._bm25 = BM25Okapi(corpus)
        except Exception as exc:  # noqa: BLE001
            logger.warning("BM25 build failed: %s", exc)
            self._bm25 = None

    def refresh(self, *args, **kwargs) -> "BM25Index":
        return self.build(*args, force=True, **kwargs)

    # -- search ---------------------------------------------------------
    def search(
        self,
        query: str,
        *,
        user_id: Any = None,
        course_id: Any = None,
        top_k: int | None = None,
        limit: int | None = None,
        k: int | None = None,
        **kwargs,
    ) -> list[Any]:
        if top_k is None:
            top_k = limit if limit is not None else k
        if top_k is None:
            top_k = getattr(settings, "RAG_TOP_K", 6)
        top_k = max(1, int(top_k or 1))

        uid = self.user_id if user_id is None else str(user_id)
        cid = self.course_id if course_id is None else str(course_id)

        # Rebuild if scope changed or index stale.
        try:
            self.build(user_id=uid, course_id=cid)
        except Exception as exc:  # noqa: BLE001
            logger.debug("BM25 build failed: %s", exc)
            return []

        if self._bm25 is None or not self._chunks:
            return []

        # Filter chunks by scope for security.
        scoped_indices: list[int] = []
        for index, chunk in enumerate(self._chunks):
            chunk_uid = None
            chunk_cid = None
            if hasattr(chunk, "owner_id"):
                chunk_uid = str(getattr(chunk, "owner_id", "") or "")
            elif isinstance(chunk, dict):
                chunk_uid = str(chunk.get("user_id") or chunk.get("owner_id") or "")
            if hasattr(chunk, "course_id"):
                chunk_cid = str(getattr(chunk, "course_id", "") or "")
            elif isinstance(chunk, dict):
                chunk_cid = str(chunk.get("course_id") or "")
            if uid is not None and chunk_uid is not None and chunk_uid and chunk_uid != str(uid):
                continue
            if cid is not None and chunk_cid is not None and chunk_cid and chunk_cid != str(cid):
                continue
            scoped_indices.append(index)

        if not scoped_indices:
            return []

        try:
            query_tokens = _tokenize(str(query or ""))
            scores = self._bm25.get_scores(query_tokens)
        except Exception as exc:  # noqa: BLE001
            logger.warning("BM25 scoring failed: %s", exc)
            return []

        query_token_set = set(query_tokens)

        # Build (score, original_index) for scoped chunks only.
        scored: list[tuple[float, int]] = []
        for original_index in scoped_indices:
            try:
                score = float(scores[original_index])
            except (IndexError, TypeError, ValueError):
                score = 0.0
            chunk = self._chunks[original_index]
            chunk_tokens = set(_tokenize(str(getattr(chunk, "text", "") or "")))
            # Only consider chunks that actually share a term with the query;
            # otherwise a chunk with an all-zero score would be returned as a
            # spurious hit.
            if query_token_set and not (query_token_set & chunk_tokens):
                continue
            scored.append((score, original_index))

        if not scored:
            return []

        scored.sort(key=lambda item: item[0], reverse=True)
        selected = scored[:top_k]

        if not selected:
            return []

        selected_scores = [score for score, _ in selected]
        min_score = min(selected_scores)
        max_score = max(selected_scores)
        results: list[Any] = []
        for score, original_index in selected:
            chunk = self._chunks[original_index]
            if max_score > min_score:
                similarity = (score - min_score) / (max_score - min_score)
            else:
                similarity = 1.0
            results.append(_chunk_to_retrieved(chunk, similarity, max_score=1.0))
        return results

    # -- invalidation ---------------------------------------------------
    def invalidate(self, *args, **kwargs) -> None:
        with self._lock:
            self._bm25 = None
            self._chunks = []
            self._generation = None
            self._provided_chunks = None
        if args or kwargs:
            try:
                invalidate(*args, **kwargs)
            except Exception:  # noqa: BLE001
                pass

    # Convenience aliases
    def build_index(self, *args, **kwargs):
        return self.build(*args, **kwargs)

    def fit(self, *args, **kwargs):
        return self.build(*args, **kwargs)

    def query(self, *args, **kwargs):
        # Support calling as index.query(query=..., top_k=...)
        query = kwargs.pop("query", None)
        if query is None and args:
            query = args[0]
            args = args[1:]
        return self.search(query, *args, **kwargs)


# ---------------------------------------------------------------------
# Module-level helpers / registry
# ---------------------------------------------------------------------


def get_bm25_index(user_id: Any = None, course_id: Any = None, **kwargs) -> BM25Index:
    """Return a cached index for the given scope, building lazily."""
    uid = None if user_id is None else str(user_id)
    cid = None if course_id is None else str(course_id)

    if uid is None or cid is None:
        return BM25Index(user_id=uid, course_id=cid, **kwargs)

    key = (uid, cid)
    with _CACHE_LOCK:
        cached = _INDEX_CACHE.get(key)
        if cached is None:
            cached = BM25Index(user_id=uid, course_id=cid, **kwargs)
            _INDEX_CACHE[key] = cached
        return cached


def invalidate(user_id: Any = None, course_id: Any = None, *args, **kwargs) -> None:
    """Invalidate cached indexes.

    Accepts ``invalidate(course_id)``, ``invalidate(user_id, course_id)``,
    or keyword forms.
    """
    # Positional ambiguity: a single positional arg is treated as course_id
    # when it looks like one, but we also support (user_id, course_id).
    if course_id is None and user_id is not None and len(args) == 0 and "course_id" not in kwargs and "user_id" not in kwargs:
        # Could be course_id passed as first positional.
        pass

    # Determine scope from positional args.
    # Single positional -> course_id (per GAP hook: bm25.invalidate(course_id)).
    # Two positionals -> (user_id, course_id).
    if len(args) == 1:
        if cid is None:
            cid = args[0]
    elif len(args) >= 2:
        if uid is None:
            uid = args[0]
        if cid is None:
            cid = args[1]

    cid = kwargs.get("course_id", cid)
    uid = kwargs.get("user_id", uid)

    with _CACHE_LOCK:
        if uid is None and cid is None:
            _INDEX_CACHE.clear()
            return
        keys_to_remove = []
        for key in list(_INDEX_CACHE.keys()):
            k_uid, k_cid = key
            if uid is not None and str(k_uid) != str(uid):
                continue
            if cid is not None and str(k_cid) != str(cid):
                continue
            keys_to_remove.append(key)
        for key in keys_to_remove:
            _INDEX_CACHE.pop(key, None)

    # Also reset any cached instance objects.
    for key in list(_INDEX_CACHE.keys()):
        pass


def invalidate_bm25(*args, **kwargs) -> None:
    return invalidate(*args, **kwargs)


# Backwards/alias names
BM25Retriever = BM25Index
BM25Search = BM25Index
BM25 = BM25Index
build_bm25_index = get_bm25_index
build_index = get_bm25_index
create_bm25_index = get_bm25_index
get_index = get_bm25_index
refresh_bm25_index = get_bm25_index
IndexChunks = None
