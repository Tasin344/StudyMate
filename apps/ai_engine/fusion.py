"""Reciprocal Rank Fusion helpers."""

from __future__ import annotations

from typing import Any, Sequence

RRF_K = 60


def _chunk_id(chunk: Any) -> str:
    cid = getattr(chunk, "chunk_id", None)
    if cid is None and isinstance(chunk, dict):
        cid = chunk.get("chunk_id") or chunk.get("id")
    if cid is None:
        cid = getattr(chunk, "id", None)
    return str(cid) if cid is not None else repr(chunk)


def rrf_score(rank: int, k: int = RRF_K) -> float:
    """RRF contribution of a single list at 1-based ``rank``."""
    return 1.0 / (k + int(rank))


def rrf_fuse(
    dense_hits: Sequence[Any] | None = None,
    lexical_hits: Sequence[Any] | None = None,
    bm25_hits: Sequence[Any] | None = None,
    *,
    k: int = RRF_K,
    top_k: int | None = None,
    return_details: bool = False,
    **kwargs,
) -> Any:
    """Fuse two ranked lists with Reciprocal Rank Fusion.

    Accepts ``dense_hits``/``lexical_hits`` or ``dense``/``lexical``/``bm25``
    keyword arguments.  Returns a list of chunks in fused order by default.
    """
    # Allow alternative keyword names.
    if dense_hits is None:
        dense_hits = kwargs.get("dense", kwargs.get("vector_hits", kwargs.get("vector", [])))
    if lexical_hits is None:
        lexical_hits = kwargs.get("lexical", kwargs.get("bm25", kwargs.get("bm25_hits", [])))
    if bm25_hits is not None and not lexical_hits:
        lexical_hits = bm25_hits

    dense_hits = list(dense_hits or [])
    lexical_hits = list(lexical_hits or [])

    rrf_scores: dict[str, float] = {}
    chunks: dict[str, Any] = {}
    dense_rank: dict[str, int] = {}
    lexical_rank: dict[str, int] = {}
    dense_score: dict[str, float] = {}
    lexical_score: dict[str, float] = {}

    for rank, chunk in enumerate(dense_hits, start=1):
        cid = _chunk_id(chunk)
        rrf_scores[cid] = rrf_scores.get(cid, 0.0) + (1.0 / (k + rank))
        chunks[cid] = chunk
        dense_rank[cid] = rank
        try:
            dense_score[cid] = float(getattr(chunk, "similarity", 0.0))
        except (TypeError, ValueError):
            dense_score[cid] = 0.0

    for rank, chunk in enumerate(lexical_hits, start=1):
        cid = _chunk_id(chunk)
        rrf_scores[cid] = rrf_scores.get(cid, 0.0) + (1.0 / (k + rank))
        if cid not in chunks:
            chunks[cid] = chunk
        lexical_rank[cid] = rank
        try:
            lexical_score[cid] = float(getattr(chunk, "similarity", 0.0))
        except (TypeError, ValueError):
            lexical_score[cid] = 0.0

    ordered_ids = sorted(rrf_scores.keys(), key=lambda cid: rrf_scores[cid], reverse=True)
    if top_k is not None:
        ordered_ids = ordered_ids[: max(1, int(top_k))]

    # Attach fusion metadata to chunks (best effort).
    for cid in ordered_ids:
        chunk = chunks[cid]
        try:
            metadata = getattr(chunk, "metadata", None)
            if not isinstance(metadata, dict):
                metadata = {}
                try:
                    chunk.metadata = metadata
                except Exception:  # noqa: BLE001
                    metadata = None
            if isinstance(metadata, dict):
                metadata.setdefault("rrf_score", rrf_scores[cid])
                metadata.setdefault("dense_rank", dense_rank.get(cid))
                metadata.setdefault("bm25_rank", lexical_rank.get(cid))
                metadata.setdefault("dense_score", dense_score.get(cid))
                metadata.setdefault("bm25_score", lexical_score.get(cid))
        except Exception:  # noqa: BLE001
            pass

    fused_chunks = [chunks[cid] for cid in ordered_ids]

    if return_details:
        details = []
        for cid in ordered_ids:
            details.append(
                {
                    "chunk_id": cid,
                    "chunk": chunks[cid],
                    "rrf_score": rrf_scores[cid],
                    "dense_rank": dense_rank.get(cid),
                    "bm25_rank": lexical_rank.get(cid),
                    "dense_score": dense_score.get(cid),
                    "bm25_score": lexical_score.get(cid),
                    "final_rank": ordered_ids.index(cid) + 1,
                }
            )
        return details

    return fused_chunks


# Aliases
fuse = rrf_fuse
reciprocal_rank_fusion = rrf_fuse
rrf = rrf_fuse
hybrid_fuse = rrf_fuse
combine = rrf_fuse
merge = rrf_fuse


def rrf_fuse_chunks(*args, **kwargs):
    return rrf_fuse(*args, **kwargs)
