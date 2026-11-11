"""Core views."""

from __future__ import annotations

import logging
import os
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeoutError
from pathlib import Path

from django.conf import settings
from django.db import connection
from django.http import JsonResponse
from django.views.decorators.http import require_GET

logger = logging.getLogger("studymate.core")

#: How long the deep check may spend on the vector store before the
#: endpoint gives up and reports it as slow.  The check runs in a
#: separate thread, so a busy worker cannot hold the response open.
VECTOR_CHECK_TIMEOUT = 5.0


def _check_database() -> str:
    """Is the database answering?"""
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
    except Exception:  # noqa: BLE001 - the point is to report the failure
        logger.warning("Health check: the database is not answering.", exc_info=True)
        return "error"
    return "ok"


def _check_cache() -> str:
    """Is the cache usable?

    The rate limits live in the cache, so a broken cache means the rate
    limits stop working - which is worth knowing before a flood of
    traffic arrives.
    """
    try:
        from django.core.cache import cache

        cache.set("healthcheck", "1", 5)
        if cache.get("healthcheck") != "1":
            return "error"
    except Exception:  # noqa: BLE001
        logger.warning("Health check: the cache is not answering.", exc_info=True)
        return "error"
    return "ok"


def _cache_backend_name() -> str:
    backend = settings.CACHES.get("default", {}).get("BACKEND", "")
    if "redis" in backend.lower():
        return "redis"
    if "locmem" in backend.lower():
        return "local"
    return backend or "unknown"


def _vector_store_state() -> str:
    """What the vector store's files look like.

    This only looks at the files, so it is cheap and never waits for the
    cross-process lock.
    """
    directory = Path(settings.CHROMA_DIR)
    if not directory.is_dir():
        return "missing"
    if not (directory / "chroma.sqlite3").exists():
        # The directory is there but nothing has been indexed yet.
        return "empty"
    return "ok"


def _count_vectors() -> int:
    from apps.ai_engine.vector_store import VectorStore

    return VectorStore().count()


def _check_vector_store(deep: bool) -> tuple[str, int | None]:
    """Is the vector store reachable?

    Args:
        deep: when true the collection is opened and counted, which is
            the only way to know that the index is readable.  When false
            only the files on disk are looked at, which is fast and
            cannot block behind a worker that is writing.

    Returns:
        The state (``ok``, ``empty``, ``missing``, ``slow`` or ``error``)
        and, when it could be determined, the number of vectors.
    """
    if not deep:
        return _vector_store_state(), None

    # Run the count in a daemon thread so a hang cannot keep the process
    # alive and the thread is not leaked across repeated probes.
    import threading

    result: dict = {"value": None, "error": None}

    def _worker() -> None:
        try:
            result["value"] = _count_vectors()
        except Exception as exc:  # noqa: BLE001
            result["error"] = exc

    thread = threading.Thread(target=_worker, name="health-vector-check", daemon=True)
    thread.start()
    thread.join(timeout=VECTOR_CHECK_TIMEOUT)
    if thread.is_alive():
        logger.warning("Health check: the vector store did not answer in time.")
        return "slow", None
    if result["error"] is not None:
        logger.warning("Health check: the vector store is not answering.", exc_info=True)
        return "error", None
    return "ok", result["value"]


def _ai_provider() -> str:
    """Which provider will answer a question right now?"""
    if not settings.GEMINI_API_KEY:
        return "fallback"
    if not settings.AI_FALLBACK_ENABLED:
        return "gemini"
    forced = os.getenv("AI_FORCE_FALLBACK", "").strip().lower()
    return "fallback" if forced in {"1", "true", "yes"} else "gemini"


def _check_worker() -> str:
    """Is a Celery worker alive?

    Only meaningful when a broker is in use.  In inline mode there is no
    worker to check, so the answer is ``n/a``.
    """
    from django.conf import settings

    if not getattr(settings, "CELERY_USE_BROKER", True):
        return "n/a"
    try:
        from django.core.cache import cache

        stamp = cache.get("studymate:worker:heartbeat")
        if stamp is not None:
            import time

            if time.time() - float(stamp) > 120:
                return "stale"
            return "ok"
    except Exception:  # noqa: BLE001
        pass

    # Fall back to asking the broker directly, so the check works even
    # when the cache is process-local (LocMemCache).
    try:
        from studymate.celery import app

        inspector = app.control.inspect(timeout=1.0)
        response = inspector.ping()
        if response:
            return "ok"
    except Exception:  # noqa: BLE001
        pass

    if _cache_backend_name() == "local":
        return "n/a"
    return "missing"


@require_GET
def health_check(request):
    """Health probe used by deployment tooling.

    The plain request is cheap: it checks the database and the cache and
    looks at the vector store's files.  ``?deep=1`` also opens the vector
    store and counts the vectors, which is the only way to know that the
    search index is really readable.
    """
    deep_requested = request.GET.get("deep") in {"1", "true", "yes"}
    user = getattr(request, "user", None)
    is_admin = bool(
        user is not None
        and getattr(user, "is_authenticated", False)
        and (getattr(user, "is_admin_role", False) or getattr(user, "is_staff", False) or getattr(user, "is_superuser", False))
    )
    secret = getattr(settings, "HEALTH_CHECK_SECRET", None) or os.getenv("HEALTH_CHECK_SECRET")
    provided_secret = (
        request.GET.get("secret")
        or request.GET.get("token")
        or request.META.get("HTTP_X_HEALTH_SECRET")
    )
    secret_ok = bool(secret and provided_secret == secret)
    deep = deep_requested and (is_admin or secret_ok)

    database = _check_database()
    cache = _check_cache()
    vector_store, vectors = _check_vector_store(deep)
    worker = _check_worker()

    checks = {
        "database": database,
        "cache": cache,
        "vector_store": vector_store,
        "worker": worker,
    }
    healthy = all(state in {"ok", "missing", "n/a"} for state in (database, cache))
    if vector_store in {"error", "slow"}:
        healthy = False
    if worker in {"error", "stale"}:
        healthy = False

    payload = {
        "status": "ok" if healthy else "degraded",
        "checks": checks,
        "database": database,
        "cache": cache,
        "cache_backend": _cache_backend_name(),
        "vector_store": vector_store,
        "worker": worker,
        "ai_provider": _ai_provider(),
        "error_tracking": "on" if settings.SENTRY_DSN else "off",
    }
    if vectors is not None:
        payload["vectors"] = vectors
    return JsonResponse(payload, status=200 if healthy else 503)
