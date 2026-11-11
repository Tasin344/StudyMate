"""Cleanup helpers for removing a course's material.

A course owns its documents, and every document owns an uploaded file and
a set of ChromaDB vectors.  The rows cascade, but neither the file in the
private upload root nor the vectors in ChromaDB do, so both have to be
cleaned up explicitly when the course goes away.
"""

from __future__ import annotations

import logging
from pathlib import Path

logger = logging.getLogger("studymate.documents")


def purge_course_material(course) -> int:
    """Remove the vectors of every document in a course.

    The vectors are removed through the same path a single document
    deletion uses, so a course delete and a document delete leave the
    index in the same state.

    The uploaded files are removed by the ``post_delete`` receiver on
    ``Document``, which the cascade from the course fires for each
    document row.

    Args:
        course: the course whose material is being removed.

    Returns:
        The number of documents whose vectors were removed.
    """
    from apps.documents.services import DocumentIndexer

    indexer = DocumentIndexer()
    documents = list(course.documents.all())

    for document in documents:
        indexer.remove_from_index(document)

    logger.info(
        "Removed the vectors of %d document(s) for course %s",
        len(documents),
        course.pk,
    )
    return len(documents)


def purge_orphan_files(prefix=None) -> int:
    """Remove uploaded files that no document refers to.

    Args:
        prefix: top-level storage prefix to sweep. Defaults to the
            configured upload prefix (``documents``).
    """
    from django.conf import settings

    if prefix is None:
        prefix = "documents"

    from django.core.files.storage import default_storage

    from apps.documents.models import Document

    referenced = {
        str(name).replace("\\", "/")
        for name in Document.objects.values_list("file", flat=True)
        if name
    }

    def _walk(prefix: str) -> list[str]:
        """Iteratively list every file name under ``prefix``."""
        found: list[str] = []
        stack = [prefix] if prefix else [""]
        visited: set[str] = set()
        while stack:
            current = stack.pop()
            if current in visited:
                continue
            visited.add(current)
            try:
                directories, files = default_storage.listdir(current) if current else default_storage.listdir("")
            except (OSError, NotImplementedError):
                continue
            for filename in files or []:
                full = f"{current}/{filename}" if current else filename
                found.append(full)
            for directory in directories or []:
                child = f"{current}/{directory}" if current else directory
                if child not in visited:
                    stack.append(child)
        return found

    removed = 0
    for name in _walk(prefix):
        normalized = name.replace("\\", "/")
        if normalized in referenced:
            continue
        try:
            default_storage.delete(normalized)
            removed += 1
        except OSError as exc:  # noqa: BLE001
            logger.warning("Could not remove %s: %s", normalized, exc)

    logger.info("Removed %d orphaned upload(s)", removed)
    return removed
