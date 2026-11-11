"""Text chunking for the RAG pipeline.

Re-exported from :mod:`apps.documents.services`, which holds the canonical
sentence-aware, semantic chunking implementation.
"""

from __future__ import annotations

from apps.documents.services import (
    TextChunk,
    _sentence_units,
    _paragraph_spans,
    chunk_document,
    chunk_page,
    chunk_text,
    semantic_chunk,
    split_sentences,
)

__all__ = [
    "TextChunk",
    "_sentence_units",
    "_paragraph_spans",
    "chunk_document",
    "chunk_page",
    "chunk_text",
    "semantic_chunk",
    "split_sentences",
]