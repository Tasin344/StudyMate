"""Test runner that gives the suite a clean vector store.

The vector store lives on disk while the test database does not: the rows a
test creates are rolled back when the test ends, but the vectors it wrote
would stay behind.  Left alone, every test run would add its vectors to the
real collection, the collection would grow without bound, and the leftovers
would slow every later search down.

The suite therefore runs against a vector store of its own
(``settings.CHROMA_DIR``), and this runner empties that directory before and
after the run.  The production collection is never touched.
"""

from __future__ import annotations

import gc
import shutil
import time
from pathlib import Path

from django.conf import settings
from django.test import runner as django_runner
from django.test.runner import DiscoverRunner, ParallelTestSuite


def _init_isolated_worker(counter, *args, **kwargs):
    """Set up a ``--parallel`` worker with a vector store of its own.

    ChromaDB's on-disk store is not safe to share between processes: two
    workers writing one directory corrupt its id index ("Error finding id").
    Each worker therefore gets ``<CHROMA_DIR>_w<n>``.
    """
    django_runner._init_worker(counter, *args, **kwargs)
    worker_id = getattr(django_runner, "_worker_id", 0)
    if getattr(settings, "CHROMA_IS_TEST_STORE", False) and worker_id:
        from apps.ai_engine.vector_store import VectorStore

        settings.CHROMA_DIR = Path(f"{settings.CHROMA_DIR}_w{worker_id}")
        VectorStore.reset()


class IsolatedParallelTestSuite(ParallelTestSuite):
    init_worker = _init_isolated_worker


class StudyMateTestRunner(DiscoverRunner):
    """A ``DiscoverRunner`` that resets the on-disk vector store."""

    parallel_test_suite = IsolatedParallelTestSuite

    def _reset_vector_store(self) -> None:
        """Drop the cached client and empty the test vector store."""
        from apps.ai_engine.vector_store import VectorStore

        VectorStore.reset()

        if not getattr(settings, "CHROMA_IS_TEST_STORE", False):
            # Never delete the real vector store.
            return

        # The ChromaDB client keeps its files open, and Windows refuses to
        # delete a file that is still open, so the directory is removed
        # after the client has been collected - with a few retries, because
        # the collection may not be freed straight away.
        gc.collect()
        base = Path(settings.CHROMA_DIR)
        for directory in [base, *base.parent.glob(f"{base.name}_w*")]:
            for _ in range(10):
                if not directory.exists():
                    break
                shutil.rmtree(directory, ignore_errors=True)
                if not directory.exists():
                    break
                time.sleep(0.2)

        self._reset_uploads()

    def _reset_uploads(self) -> None:
        """Empty the directory the test suite uploads its files to."""
        from django.conf import settings

        candidates = {Path(settings.PRIVATE_UPLOAD_ROOT)}
        try:
            candidates.add(Path(settings.BASE_DIR) / ".uploads_test")
        except Exception:  # noqa: BLE001
            pass
        for directory in candidates:
            if directory.exists():
                shutil.rmtree(directory, ignore_errors=True)

    def run_tests(self, *args, **kwargs):
        # Keep the Redis-backed cache from leaking state between runs.
        try:
            from django.core.cache import cache

            cache.clear()
        except Exception:  # noqa: BLE001 - never block the suite on cache
            pass
        self._reset_uploads()
        self._reset_vector_store()
        try:
            return super().run_tests(*args, **kwargs)
        finally:
            try:
                from django.core.cache import cache

                cache.clear()
            except Exception:  # noqa: BLE001
                pass
            self._reset_vector_store()
            self._reset_uploads()
