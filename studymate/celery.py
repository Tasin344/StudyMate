"""Celery application for StudyMate AI.

The document-processing pipeline (extraction, chunking, embedding) runs here so
that an HTTP upload never blocks on the Gemini API.
"""

import logging
import os
import threading

from celery import Celery
from celery.signals import worker_ready, worker_shutdown

logger = logging.getLogger("studymate.celery")

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "studymate.settings")

app = Celery("studymate")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()

#: Stop event shared between the heartbeat thread and the shutdown signal.
_heartbeat_stop = threading.Event()
_heartbeat_thread: threading.Thread | None = None
_heartbeat_lock = threading.Lock()


@worker_ready.connect
def _start_error_tracking(**_kwargs):
    """Report the worker's errors in the same place as the web process."""
    from studymate.sentry import setup_sentry

    setup_sentry()


@worker_ready.connect
def _start_heartbeat(**_kwargs):
    """Write a heartbeat key to the cache so /health/ can see the worker."""
    global _heartbeat_stop, _heartbeat_thread
    with _heartbeat_lock:
        # Stop any previously started heartbeat thread before replacing it.
        if _heartbeat_thread is not None and _heartbeat_thread.is_alive():
            _heartbeat_stop.set()
            _heartbeat_thread.join(timeout=1.0)
        _heartbeat_stop = threading.Event()
        stop_event = _heartbeat_stop

        def _beat(stop_event: threading.Event) -> None:
            from django.core.cache import cache

            import time

            consecutive_failures = 0
            while not stop_event.is_set():
                try:
                    cache.set("studymate:worker:heartbeat", time.time(), 120)
                except Exception as exc:  # noqa: BLE001
                    consecutive_failures += 1
                    logger.warning(
                        "Worker heartbeat failed (%s); backing off.", exc
                    )
                    delay = min(30 * (2 ** consecutive_failures), 300)
                    if stop_event.wait(delay):
                        break
                    continue
                consecutive_failures = 0
                if stop_event.wait(30):
                    break

        thread = threading.Thread(
            target=_beat, args=(stop_event,), daemon=True, name="worker-heartbeat"
        )
        _heartbeat_thread = thread
        thread.start()


@worker_shutdown.connect
def _stop_heartbeat(**_kwargs):
    """Signal the heartbeat thread to stop when the worker shuts down."""
    _heartbeat_stop.set()
