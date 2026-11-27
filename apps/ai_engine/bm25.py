"""BM25 lexical index over the ``Chunk`` table, shared between worker processes.

The relational ``Chunk`` rows are the source of truth.  For every
(user, course) scope:

* a **version counter** lives in the Django cache (Redis in production) and is
  bumped whenever a document in the scope changes (see ``signals.py`` and
  :func:`invalidate`), after the change commits;
* the **tokenized corpus** is stored in the shared cache under the scope and
  its version, so a worker that has not seen the scope builds its index
  without querying the database or re-tokenizing;
* every process keeps a small **LRU** of built indexes
  (:class:`LocalIndexCache`), and an entry is used only while its version
  matches the shared one.

Gunicorn workers therefore never serve a stale index after another worker
processed an upload, and they do not each rebuild it from the database.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from collections import OrderedDict
from typing import Any, Iterable

from django.conf import settings
from django.core.cache import cache
from django.db import transaction

logger = logging.getLogger("studymate.ai")

_VERSION_KEY = "bm25:version:{user}:{course}"
#: ``v2``: Bengali-aware tokens (NFC, Bengali stop words and endings).
_CORPUS_KEY = "bm25:corpus:v3:{user}:{course}:{version}"  # v3: titles are searched too


def _tokenize(text: str) -> list[str]:
    """Tokenise text for BM25: stemmed English words and normalised Bengali words."""
    from .language import search_tokens

    return search_tokens(text or "")


_EXTENSION_RE = re.compile(r"\.(?:pdf|docx?|pptx?|txt|md|png|jpe?g)$", re.I)


def titled_overlap(query: str, title: str, text: str) -> float:
    """The passage's share of the question's words, its document title counting half.

    Title words lift a passage the text alone misses ("BFS" only in a transcript's title), and
    the passages that also say it themselves still rank first (live QA run: with the title at
    full weight every passage of "Revision notes - Limiting factors" tied, and the one about a
    cold sunny day fell out of the top six).
    """
    from .dev_provider import overlap_similarity

    own = overlap_similarity(query, text)
    with_title = overlap_similarity(query, f"{searchable_title(title)}\n{text}")
    return own + 0.5 * (with_title - own)


def searchable_title(title: str) -> str:
    """A document title as words to search ("6. LDA.pdf" -> "6. LDA").

    Every passage is searched together with its document's title: lecture slides and video
    transcripts often name their topic only there (live QA run: "How does BFS work?" found
    "Proof of Work" in a blockchain lecture, because the BFS transcript says "breath for search"
    and only its title says "BFS").
    """
    return _EXTENSION_RE.sub("", (title or "").strip())


def _page_label(file_type: str | None) -> str:
    file_type = (file_type or "").lower()
    if file_type == "pptx":
        return "Slide"
    if file_type == "txt":
        return "Section"
    return "Page"


# ---------------------------------------------------------------------------
# Shared version counter
# ---------------------------------------------------------------------------
def _new_version() -> int:
    # Unpredictable start: an index built before a cache flush can never
    # match the version handed out after it.
    return time.time_ns()


def index_version(user_id: Any, course_id: Any) -> int:
    """The current shared version of a scope's index."""
    key = _VERSION_KEY.format(user=user_id, course=course_id)
    version = cache.get(key)
    if version is None:
        cache.add(key, _new_version(), timeout=None)
        version = cache.get(key)
    return int(version)


def bump_version(user_id: Any, course_id: Any) -> None:
    """Mark the scope's index stale in every worker."""
    key = _VERSION_KEY.format(user=user_id, course=course_id)
    try:
        cache.incr(key)
    except ValueError:  # the key is missing (never built, or flushed)
        cache.add(key, _new_version(), timeout=None)


def invalidate(user_id: Any = None, course_id: Any = None) -> None:
    """Invalidate a scope's index once the current transaction commits.

    Bumping before the commit would let another worker rebuild from the
    old rows and cache them under the new version.  Without a scope only
    this process's indexes are dropped.
    """
    if user_id is None or course_id is None:
        _LOCAL.clear()
        return
    uid, cid = str(user_id), str(course_id)

    def _bump() -> None:
        bump_version(uid, cid)
        _LOCAL.discard((uid, cid))

    transaction.on_commit(_bump)


invalidate_bm25 = invalidate


# ---------------------------------------------------------------------------
# Corpus
# ---------------------------------------------------------------------------
def _field(chunk: Any, name: str, default: Any = None) -> Any:
    if isinstance(chunk, dict):
        return chunk.get(name, default)
    return getattr(chunk, name, default)


def _entry(
    *,
    document_id: Any,
    document_title: str,
    file_type: str | None,
    index: Any,
    page_number: Any,
    char_start: Any,
    owner_id: Any,
    course_id: Any,
    text: str,
) -> dict:
    from apps.core.utils import stable_id

    page = int(page_number or 1)
    document_id = str(document_id or "")
    return {
        # Matches the ChromaDB ids so RRF fusion deduplicates the two lists.
        "id": stable_id(document_id, int(index or 0), page, int(char_start or 0)),
        "document_id": document_id,
        "document_title": document_title or "Unknown document",
        "page_number": page,
        "page_label": _page_label(file_type),
        "chunk_index": int(index or 0),
        "owner_id": str(owner_id or ""),
        "course_id": str(course_id or ""),
        "text": str(text or ""),
        "tokens": _tokenize(str(text or "")) + _tokenize(searchable_title(document_title or "")),
    }


def _entry_from_chunk(chunk: Any) -> dict:
    """Corpus entry for a ``Chunk`` instance, a duck-typed object or a dict."""
    document = _field(chunk, "document")
    return _entry(
        document_id=_field(chunk, "document_id") or _field(document, "id"),
        document_title=_field(document, "title") or _field(chunk, "document_title", ""),
        file_type=_field(document, "file_type"),
        index=_field(chunk, "index", 0),
        page_number=_field(chunk, "page_number", 1),
        char_start=_field(chunk, "char_start", 0),
        owner_id=_field(chunk, "owner_id") or _field(chunk, "user_id"),
        course_id=_field(chunk, "course_id"),
        text=_field(chunk, "text", ""),
    )


def _corpus_from_db(user_id: str, course_id: str) -> list[dict]:
    from apps.documents.models import Chunk

    rows = (
        Chunk.objects.filter(owner_id=user_id, course_id=course_id)
        .order_by("document_id", "index")
        .values_list(
            "document_id", "document__title", "document__file_type", "index",
            "page_number", "char_start", "owner_id", "course_id", "text",
        )
    )
    return [
        _entry(
            document_id=document_id, document_title=title, file_type=file_type, index=index,
            page_number=page, char_start=char_start, owner_id=owner, course_id=course, text=text,
        )
        for document_id, title, file_type, index, page, char_start, owner, course, text in rows
    ]


def _shared_corpus(user_id: str, course_id: str, version: int) -> list[dict]:
    """The scope's corpus, from the shared cache or (then cached) the database."""
    key = _CORPUS_KEY.format(user=user_id, course=course_id, version=version)
    entries = cache.get(key)
    if entries is not None:
        return entries
    entries = _corpus_from_db(user_id, course_id)
    if len(entries) <= settings.BM25_SHARED_CACHE_MAX_CHUNKS:
        try:
            cache.set(key, entries, timeout=settings.BM25_SHARED_CACHE_TIMEOUT)
        except Exception as exc:  # noqa: BLE001 - a full cache must not break search
            logger.warning("Could not share the BM25 corpus for %s/%s: %s", user_id, course_id, exc)
    return entries


# ---------------------------------------------------------------------------
# Index
# ---------------------------------------------------------------------------
class BM25Index:
    """A BM25 index over one corpus.

    Build one for a (user, course) scope with :func:`get_bm25_index`, or
    pass ``chunks`` directly (used by tests and the evaluation harness).
    """

    def __init__(
        self,
        user_id: Any = None,
        course_id: Any = None,
        *,
        chunks: Iterable[Any] | None = None,
        version: int | None = None,
    ):
        self.user_id = None if user_id is None else str(user_id)
        self.course_id = None if course_id is None else str(course_id)
        self.version = version
        self._entries: list[dict] = []
        self._token_sets: list[set[str]] = []
        self._bm25: Any = None
        self._vocabulary: Any = None
        if chunks is not None:
            self.load([_entry_from_chunk(chunk) for chunk in chunks])

    def load(self, entries: list[dict]) -> "BM25Index":
        """Build the index from corpus entries (each with ``tokens``)."""
        self._entries = list(entries)
        self._token_sets = [set(entry["tokens"]) for entry in self._entries]
        self._bm25 = None
        self._vocabulary = None
        corpus = [entry["tokens"] for entry in self._entries]
        if any(corpus):
            from rank_bm25 import BM25Okapi

            self._bm25 = BM25Okapi(corpus)
        return self

    def __len__(self) -> int:
        return len(self._entries)

    @property
    def vocabulary(self):
        """The English words of the corpus (a :class:`~.language.Vocabulary`).

        The query translator matches Bengali loanwords and Banglish endings
        against it.  Built on first use and kept with the index.
        """
        if self._vocabulary is None:
            from .language import Vocabulary, words

            self._vocabulary = Vocabulary(
                {word for entry in self._entries for word in words(entry["text"]) if word.isascii() and word.isalpha()}
            )
        return self._vocabulary

    def search(
        self,
        query: str,
        *,
        user_id: Any = None,
        course_id: Any = None,
        top_k: int | None = None,
    ) -> list:
        """Return the best-matching chunks as ``RetrievedChunk`` objects.

        Results are always filtered to the index's own scope (and the
        ``user_id`` / ``course_id`` given), so an index can never return
        another student's material.
        """
        if self._bm25 is None:
            return []
        top_k = max(1, int(top_k or getattr(settings, "RAG_TOP_K", 6)))
        want_user = str(user_id) if user_id is not None else self.user_id
        want_course = str(course_id) if course_id is not None else self.course_id

        query_tokens = _tokenize(str(query or ""))
        query_set = set(query_tokens)
        if not query_set:
            return []
        scores = self._bm25.get_scores(query_tokens)

        scored: list[tuple[float, int]] = []
        for position, entry in enumerate(self._entries):
            if want_user is not None and entry["owner_id"] and entry["owner_id"] != want_user:
                continue
            if want_course is not None and entry["course_id"] and entry["course_id"] != want_course:
                continue
            # A chunk sharing no term with the query has a zero score and
            # would otherwise be returned as a spurious hit.
            if not (query_set & self._token_sets[position]):
                continue
            scored.append((float(scores[position]), position))
        if not scored:
            return []

        scored.sort(key=lambda item: item[0], reverse=True)
        selected = scored[:top_k]
        low = min(score for score, _ in selected)
        high = max(score for score, _ in selected)
        return [
            _to_retrieved(self._entries[position], (score - low) / (high - low) if high > low else 1.0)
            for score, position in selected
        ]


def _to_retrieved(entry: dict, similarity: float):
    from .vector_store import RetrievedChunk

    return RetrievedChunk(
        chunk_id=entry["id"],
        text=entry["text"],
        document_id=entry["document_id"],
        document_title=entry["document_title"],
        page_number=entry["page_number"],
        page_label=entry["page_label"],
        similarity=max(0.0, min(1.0, similarity)),
        metadata={
            "user_id": entry["owner_id"],
            "course_id": entry["course_id"],
            "document_id": entry["document_id"],
            "document_title": entry["document_title"],
            "page_number": entry["page_number"],
            "page_label": entry["page_label"],
            "chunk_index": entry["chunk_index"],
        },
    )


# ---------------------------------------------------------------------------
# Per-process LRU
# ---------------------------------------------------------------------------
class LocalIndexCache:
    """A bounded LRU of built indexes, validated against the shared version."""

    def __init__(self, max_size: int | None = None):
        self._max_size = max_size
        self._entries: OrderedDict[tuple[str, str], BM25Index] = OrderedDict()
        self._lock = threading.Lock()

    @property
    def max_size(self) -> int:
        return max(1, self._max_size or settings.BM25_LOCAL_CACHE_SIZE)

    def get(self, key: tuple[str, str], version: int) -> BM25Index | None:
        with self._lock:
            index = self._entries.get(key)
            if index is None or index.version != version:
                return None
            self._entries.move_to_end(key)
            return index

    def put(self, key: tuple[str, str], index: BM25Index) -> None:
        with self._lock:
            self._entries[key] = index
            self._entries.move_to_end(key)
            while len(self._entries) > self.max_size:
                self._entries.popitem(last=False)

    def discard(self, key: tuple[str, str]) -> None:
        with self._lock:
            self._entries.pop(key, None)

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()

    def __len__(self) -> int:
        return len(self._entries)

    def __contains__(self, key) -> bool:
        return key in self._entries


#: This process's indexes.
_LOCAL = LocalIndexCache()


def get_bm25_index(
    user_id: Any = None,
    course_id: Any = None,
    *,
    local_cache: LocalIndexCache | None = None,
) -> BM25Index:
    """Return the current index for a (user, course) scope.

    The process-local copy is reused while its version matches the shared
    version; otherwise it is rebuilt from the shared corpus (or, when no
    worker has cached that version yet, from the database).
    """
    if user_id is None or course_id is None:
        return BM25Index(user_id, course_id)
    uid, cid = str(user_id), str(course_id)
    local = local_cache if local_cache is not None else _LOCAL
    version = index_version(uid, cid)
    index = local.get((uid, cid), version)
    if index is None:
        index = BM25Index(uid, cid, version=version).load(_shared_corpus(uid, cid, version))
        local.put((uid, cid), index)
    return index
