"""Settings for: Infrastructure: API docs, monitoring, backups, logging.

``apply(ns)`` receives the namespace of ``studymate.settings`` and runs at
the end of it, so it may extend or replace anything defined there.
"""

from __future__ import annotations

import os
from urllib.parse import urlsplit


def sentry_ingest_origin(dsn: str) -> str:
    """The origin a browser posts Sentry events to, e.g. ``https://o1.ingest.sentry.io``.

    Returns ``""`` for an empty or malformed DSN, so a typo cannot widen the
    Content-Security-Policy with a bogus origin.
    """
    try:
        parts = urlsplit((dsn or "").strip())
        port = f":{parts.port}" if parts.port else ""
    except ValueError:
        return ""
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        return ""
    return f"{parts.scheme}://{parts.hostname}{port}"


def default_conn_max_age(argv, env_value) -> int:
    """Seconds a database connection is reused (``DB_CONN_MAX_AGE`` wins).

    App servers (gunicorn, Celery) reuse connections for a minute.  The
    development server starts a thread per request and each thread would keep
    its own connection until MySQL's ``wait_timeout``, so it never reuses them.
    """
    if env_value not in (None, ""):
        return max(0, int(env_value))
    return 0 if "runserver" in argv else 60


def apply(ns: dict) -> None:
    env_bool, env_int = ns["env_bool"], ns["env_int"]

    # -- 0. General API rate limit (endpoints without a specific throttle) ------
    # The SPA makes several calls per page, so 1200/hour (20 a minute) leaves
    # room for an active student; end-to-end runs raise it much further.
    ns["REST_FRAMEWORK"]["DEFAULT_THROTTLE_RATES"]["default"] = f"{max(1, env_int('RATE_LIMIT_DEFAULT', 1200))}/hour"

    # Database connection reuse (see default_conn_max_age) + health checks so a
    # connection MySQL dropped is replaced instead of failing the request.
    import sys

    for alias in ns["DATABASES"].values():
        alias["CONN_MAX_AGE"] = default_conn_max_age(sys.argv, os.getenv("DB_CONN_MAX_AGE"))
        alias["CONN_HEALTH_CHECKS"] = True

    # -- 1. OpenAPI schema and docs (drf-spectacular) ---------------------------
    for app in ("drf_spectacular", "drf_spectacular_sidecar"):
        if app not in ns["INSTALLED_APPS"]:
            ns["INSTALLED_APPS"].append(app)
    ns["REST_FRAMEWORK"]["DEFAULT_SCHEMA_CLASS"] = "studymate.api_schema.StudyMateAutoSchema"
    ns["SPECTACULAR_SETTINGS"] = {
        "TITLE": "StudyMate AI API",
        "DESCRIPTION": (
            "REST API of StudyMate AI: courses, documents, the RAG tutor, quizzes, "
            "flashcards, notes, the planner and notifications.\n\n"
            "Authenticate with the session cookie (the web app; send `X-CSRFToken` "
            "on writes) or with `Authorization: Token <key>` from "
            "`POST /api/v1/auth/login/`. Every endpoint is also served under the "
            "unversioned `/api/` alias. Errors use the envelope "
            "`{\"error\": {\"code\", \"message\", \"details\"}}`."
        ),
        "VERSION": "1.0.0",
        "SERVE_INCLUDE_SCHEMA": False,
        # The views in apps/api/urls_infra.py apply their own permission
        # (staff only unless DEBUG), so the default here stays permissive.
        "SERVE_PERMISSIONS": ["rest_framework.permissions.AllowAny"],
        "SWAGGER_UI_DIST": "SIDECAR",
        "SWAGGER_UI_FAVICON_HREF": "SIDECAR",
        "REDOC_DIST": "SIDECAR",
        "COMPONENT_SPLIT_REQUEST": True,
        "SCHEMA_PATH_PREFIX": r"/api/v1",
        "PREPROCESSING_HOOKS": ["studymate.api_schema.only_versioned_api"],
        "GET_MOCK_REQUEST": "studymate.api_schema.mock_request",
        "ENUM_GENERATE_CHOICE_DESCRIPTION": False,
        # Two models have a ``status`` field; name their enums explicitly.
        "ENUM_NAME_OVERRIDES": {
            "DocumentStatusEnum": "apps.documents.models.Document.Status",
            "TicketStatusEnum": "apps.support.models.SupportTicket.Status",
        },
    }

    # -- 2. Monitoring ------------------------------------------------------------
    from studymate.release import release_name

    ns["SENTRY_RELEASE"] = release_name(ns["BASE_DIR"])
    #: The DSN the browser reports to.  Usually a separate Sentry project from
    #: SENTRY_DSN; it is public by design (it ends up in the page anyway).
    ns["SENTRY_FRONTEND_DSN"] = os.getenv("SENTRY_FRONTEND_DSN", "").strip()
    connect = list(ns.get("CSP_EXTRA_CONNECT_SRC") or [])
    connect += [
        o.strip() for o in os.getenv("CSP_EXTRA_CONNECT_SRC", "").split(",") if o.strip()
    ]
    origin = sentry_ingest_origin(ns["SENTRY_FRONTEND_DSN"])
    if origin:
        connect.append(origin)
    ns["CSP_EXTRA_CONNECT_SRC"] = list(dict.fromkeys(connect))

    # One structured line per request (method, path, status, duration, user).
    # On by default with JSON logs, where a log shipper wants exactly that.
    ns["LOG_REQUESTS"] = env_bool("LOG_REQUESTS", ns["LOG_FORMAT"] == "json")
    middleware = ns["MIDDLEWARE"]
    if "studymate.log_context.LogContextMiddleware" not in middleware:
        anchor = "django.contrib.auth.middleware.AuthenticationMiddleware"
        index = middleware.index(anchor) + 1 if anchor in middleware else len(middleware)
        middleware.insert(index, "studymate.log_context.LogContextMiddleware")
    ns["LOGGING"]["loggers"]["studymate.request"] = {
        "level": "INFO",
        "handlers": ["console", "file"],
        "propagate": False,
    }
    # Celery replaces the root logger's handlers unless told not to; with
    # JSON logs the worker and beat must keep the Django handlers.
    if ns["LOG_FORMAT"] == "json":
        ns["CELERY_WORKER_HIJACK_ROOT_LOGGER"] = False

    # -- 3. Backups ---------------------------------------------------------------
    backup_dir = os.getenv("BACKUP_DIR", "").strip()
    ns["BACKUP_DIR"] = ns["BASE_DIR"] / (backup_dir or "backups")
    ns["BACKUP_KEEP_DAILY"] = max(1, env_int("BACKUP_KEEP_DAILY", 7))
    ns["BACKUP_KEEP_WEEKLY"] = max(0, env_int("BACKUP_KEEP_WEEKLY", 4))
    #: Override the dump/client binaries (default: mariadb-dump or mysqldump,
    #: and mariadb or mysql, whichever is on PATH).
    ns["BACKUP_MYSQLDUMP"] = os.getenv("BACKUP_MYSQLDUMP", "").strip()
    ns["BACKUP_MYSQL_CLIENT"] = os.getenv("BACKUP_MYSQL_CLIENT", "").strip()

    # -- 4. Deployment checks -----------------------------------------------------
    # Zero-downtime key rotation: the previous key(s) still validate sessions,
    # password-reset and signed links while new ones are signed with the new
    # key (docs/operations/runbook.md, "Rotate secrets").
    ns["SECRET_KEY_FALLBACKS"] = [
        key.strip() for key in os.getenv("DJANGO_SECRET_KEY_FALLBACKS", "").split(",") if key.strip()
    ]

    # HSTS preload is a deliberate opt-in (DJANGO_SECURE_HSTS_PRELOAD): joining
    # the browser preload list is practically irreversible.  Silence the
    # reminder so `check --deploy --fail-level WARNING` can gate CI.
    if not ns.get("SECURE_HSTS_PRELOAD"):
        silenced = list(ns.get("SILENCED_SYSTEM_CHECKS") or [])
        if "security.W021" not in silenced:
            silenced.append("security.W021")
        ns["SILENCED_SYSTEM_CHECKS"] = silenced
