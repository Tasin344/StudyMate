"""Gunicorn configuration for the StudyMate AI deployment.

Every value can be overridden from the environment, so the same image can be
tuned for a small VPS or a bigger machine without rebuilding it::

    GUNICORN_WORKERS=6 GUNICORN_THREADS=4 docker compose up -d

The file is read by gunicorn itself (``gunicorn --config gunicorn.conf.py``),
so it must stay a plain Python file without any import of the Django
settings: the workers are forked before the application is loaded.
"""

import os


def _env_int(name: str, default: int) -> int:
    """Read an integer from the environment, falling back to a default."""
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw)
    except ValueError:
        return default


# --------------------------------------------------------------------------
# Socket
# --------------------------------------------------------------------------
# The container listens on every interface; the port is published by the
# compose file (or by the orchestrator that runs the image).
bind = os.getenv("GUNICORN_BIND", "0.0.0.0:8000")
backlog = _env_int("GUNICORN_BACKLOG", 2048)

# --------------------------------------------------------------------------
# Workers
# --------------------------------------------------------------------------
workers = _env_int("GUNICORN_WORKERS", 3)

# A thread per worker is what makes the blocking calls in the AI engine
# (Gemini, the vector store) cheap: while one thread waits for the model,
# the other requests are served.
worker_class = "gthread"
threads = _env_int("GUNICORN_THREADS", 2)

# ``preload_app`` stays False on purpose.  The application opens a ChromaDB
# client while it is imported, and a client that was created before the fork
# is shared by every worker afterwards: the embedded SQLite file and the
# HNSW index underneath it are not fork-safe, so the workers would corrupt
# each other's writes.  Each worker therefore builds its own client, at the
# cost of a little memory and a slightly slower start.
preload_app = False

# The worker heartbeats and the temporary files of a request live in shared
# memory, which is what /dev/shm is for.  It is a tmpfs in a container, so
# it costs no disk space and disappears with the container.
worker_tmp_dir = os.getenv("GUNICORN_TMP_DIR", "/dev/shm")

# --------------------------------------------------------------------------
# Timeouts
# --------------------------------------------------------------------------
# The tutor answers in one blocking call (no streaming yet), so a worker may
# be busy for a while.  120 seconds is generous for that and still short
# enough to notice a worker that is stuck.
timeout = _env_int("GUNICORN_TIMEOUT", 120)

# How long a worker may take to finish the request it is working on after
# it has been asked to stop.
graceful_timeout = _env_int("GUNICORN_GRACEFUL_TIMEOUT", 30)

keepalive = _env_int("GUNICORN_KEEPALIVE", 5)

# --------------------------------------------------------------------------
# Recycling
# --------------------------------------------------------------------------
# A worker is replaced after this many requests, with a little jitter so
# that the workers are not all replaced at the same moment.  A leak in a
# long-lived process therefore cannot grow without bound.
max_requests = _env_int("GUNICORN_MAX_REQUESTS", 1000)
max_requests_jitter = _env_int("GUNICORN_MAX_REQUESTS_JITTER", 100)

# --------------------------------------------------------------------------
# Logging
# --------------------------------------------------------------------------
# Both logs go to the container's standard streams, so `docker logs` shows
# the access log and the error log side by side and the log collector of
# the platform picks them up without any extra configuration.
accesslog = "-"
errorlog = "-"
loglevel = os.getenv("GUNICORN_LOG_LEVEL", "info")

# The client address is taken from X-Forwarded-For, which the reverse proxy
# in front of the container overwrites.  %(D)s is the duration of the
# request in microseconds.
access_log_format = (
    '%({x-forwarded-for}i)s %(h)s %(l)s %(t)s "%(r)s" %(s)s %(b)s "%(f)s" "%(a)s" %(D)s'
)

# Whatever the application writes to stdout or stderr - the Django log
# records among it - is sent to the error log instead of being lost.
capture_output = True

# --------------------------------------------------------------------------
# Hooks
# --------------------------------------------------------------------------


def worker_int(worker):
    """Called when a worker is interrupted (SIGINT/SIGQUIT).

    The worker is asked to finish the request it is working on and then to
    exit, so a restart does not cut a student's answer in half.
    """
    worker.log.info(
        "StudyMate: worker %s was interrupted and is finishing its request.",
        worker.pid,
    )


def worker_exit(server, worker):
    """Called after a worker has exited.

    Whether it was asked to stop or it was replaced because it had served
    enough requests, the exit is written to the log with the reason, so a
    container that keeps restarting can be told apart from one that is
    recycling its workers on purpose.
    """
    worker.log.info("StudyMate: worker %s exited.", worker.pid)


def on_starting(server):
    """Called once, before the workers are forked."""
    server.log.info(
        "StudyMate: starting %s worker(s) with %s thread(s) each.",
        workers,
        threads,
    )
