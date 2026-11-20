"""
Django settings for the StudyMate AI project.

Configuration is environment-driven.  A ``.env`` file at the project root is
loaded automatically (copy ``.env.example`` to get started).  Every setting
that differs between development and production is read from the
environment, with development-friendly defaults.
"""

from pathlib import Path
import os
import socket
import sys
from urllib.parse import urlparse

from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent

# Load environment variables from .env (if present) then from the real OS env.
load_dotenv(BASE_DIR / ".env")


def _running_tests() -> bool:
    """True when this process is the Django test runner.

    The test suite has to be runnable on a fresh checkout, before a ``.env``
    exists.  It is never a deployment, so the development key is safe here.
    """
    return "test" in sys.argv[:3] and "runserver" not in sys.argv


def env_bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def env_float(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _redis_reachable(url: str, timeout: float = 0.35) -> bool:
    """Can this process actually open a connection to Redis?

    The rate limits live in the cache, so the cache has to be shared between
    the web workers.  Redis is the only sensible place for it, but a machine
    without a Redis server must still be able to run the app, so the answer
    is checked once at start-up and the local-memory cache is used when the
    server is not there.
    """
    if not url:
        return False
    parsed = urlparse(url)
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port or 6379
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


# --------------------------------------------------------------------------
# Core
# --------------------------------------------------------------------------
#: A development-only fallback key.  It exists so that ``manage.py`` runs
#: out of the box, but it is public, so it must never be used to sign
#: anything in a deployment.  ``DEBUG`` therefore defaults to False and the
#: key below is only used when ``DJANGO_DEBUG`` is explicitly enabled.
_DEV_SECRET_KEY = "dev-only-insecure-key-change-me-in-production-0123456789abcdef"

DEBUG = env_bool("DJANGO_DEBUG", False)

_secret_key = os.getenv("DJANGO_SECRET_KEY", "").strip()
if not _secret_key:
    if not (DEBUG or _running_tests()):
        # Refusing to boot is the only safe option: a deployment with the
        # default key would let anybody forge session cookies and CSRF
        # tokens.  ``DJANGO_DEBUG=1`` is the documented way to get a
        # zero-configuration development environment.
        raise ImproperlyConfigured(
            "DJANGO_SECRET_KEY is not set. Set it in your .env file, or set "
            "DJANGO_DEBUG=1 to run in development mode with the built-in "
            "development key."
        )
    _secret_key = _DEV_SECRET_KEY
    if not _running_tests():
        import warnings

        warnings.warn(
            "Using the built-in development SECRET_KEY. Do not deploy with this "
            "setting.",
            RuntimeWarning,
            stacklevel=2,
        )

SECRET_KEY = _secret_key

_default_allowed_hosts = "localhost,127.0.0.1" if (DEBUG or _running_tests()) else ""
ALLOWED_HOSTS = [
    h.strip()
    for h in os.getenv("DJANGO_ALLOWED_HOSTS", _default_allowed_hosts).split(",")
    if h.strip()
]

_default_csrf_origins = (
    "http://localhost:8000,http://127.0.0.1:8000" if DEBUG else ""
)
CSRF_TRUSTED_ORIGINS = [
    o.strip()
    for o in os.getenv("DJANGO_CSRF_TRUSTED_ORIGINS", _default_csrf_origins).split(",")
    if o.strip()
]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # Third party
    "rest_framework",
    "corsheaders",
    "django_filters",
    # Local
    "apps.core",
    "apps.accounts",
    "apps.courses",
    "apps.documents",
    "apps.chat",
    "apps.quizzes",
    "apps.ai_engine",
    "apps.dashboard",
    "apps.exports",
    "apps.api",
    "apps.planner",
]

# Whitenoise is optional: it serves and compresses static files in
# production.  When it is not installed (e.g. a minimal dev checkout) the
# app falls back to Django's default static handling.
try:
    import whitenoise  # noqa: F401

    _WHITENOISE_AVAILABLE = True
except ImportError:  # pragma: no cover - environment dependent
    _WHITENOISE_AVAILABLE = False

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "apps.core.middleware.ContentSecurityPolicyMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "apps.core.middleware.RequestContextMiddleware",
]

if _WHITENOISE_AVAILABLE:
    MIDDLEWARE.insert(1, "whitenoise.middleware.WhiteNoiseMiddleware")

ROOT_URLCONF = "studymate.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "apps.core.context_processors.site_context",
            ],
        },
    },
]

WSGI_APPLICATION = "studymate.wsgi.application"
ASGI_APPLICATION = "studymate.asgi.application"

# --------------------------------------------------------------------------
# Database
# --------------------------------------------------------------------------
# MySQL is the production database.  For a zero-setup developer experience the
# project falls back to SQLite when DB_* credentials are absent, so the whole
# test-suite and `manage.py` commands run without a database server.
_USE_MYSQL = bool(os.getenv("DB_NAME")) and env_bool("USE_MYSQL", True)

if _USE_MYSQL:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.mysql",
            "NAME": os.getenv("DB_NAME", "studymate"),
            "USER": os.getenv("DB_USER", "root"),
            "PASSWORD": os.getenv("DB_PASSWORD", ""),
            "HOST": os.getenv("DB_HOST", "127.0.0.1"),
            "PORT": os.getenv("DB_PORT", "3306"),
            "OPTIONS": {
                "charset": "utf8mb4",
                "init_command": "SET sql_mode='STRICT_TRANS_TABLES'",
            },
            "CONN_MAX_AGE": 60,
            # ``DB_TEST_NAME`` lets two test runs share one MySQL server
            # without dropping each other's test database.
            "TEST": {
                "NAME": os.getenv("DB_TEST_NAME") or None,
                "CHARSET": "utf8mb4",
                "COLLATION": "utf8mb4_unicode_ci",
            },
        }
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
        }
    }

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

#: The runner empties the test vector store before and after the run.
TEST_RUNNER = "studymate.test_runner.StudyMateTestRunner"

AUTH_USER_MODEL = "accounts.User"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LOGIN_URL = "accounts:login"
LOGIN_REDIRECT_URL = "dashboard:home"
LOGOUT_REDIRECT_URL = "accounts:login"

# --------------------------------------------------------------------------
# Cache
# --------------------------------------------------------------------------
#: The address of the Redis server.  It is the broker for Celery and the
#: home of the rate-limit counters, so in a deployment it is the same server
#: in both cases.
REDIS_URL = os.getenv("REDIS_URL", "redis://127.0.0.1:6379/1")

#: Whether the cache - and therefore the rate limits - lives in Redis.
#:
#: The rate limits are the reason this matters.  Django's default cache
#: keeps its counters in the memory of the process that created them, so
#: every gunicorn worker would keep its own counters: the deployment guide
#: runs four workers, which would make the advertised "30 questions per
#: hour" a limit of 120, and every restart would clear every bucket.  A
#: shared cache is the only way the limits mean what they say.
#:
#: Redis is used when it is configured *and* reachable.  A development
#: machine without a Redis server falls back to the local-memory cache and
#: says so, because a machine that cannot boot is worse than a machine whose
#: limits are per-process.
CACHE_USE_REDIS = env_bool("CACHE_USE_REDIS", bool(REDIS_URL))
_cache_backend = "django.core.cache.backends.locmem.LocMemCache"
#: The test suite uses a per-process memory cache unless ``TEST_USE_REDIS=1``:
#: ``cache.clear()`` on Redis is a FLUSHDB, which would wipe the development
#: server's cache and any other test run sharing the server.
if _running_tests() and not env_bool("TEST_USE_REDIS", False):
    CACHE_USE_REDIS = False
if CACHE_USE_REDIS:
    if _redis_reachable(REDIS_URL):
        _cache_backend = "django.core.cache.backends.redis.RedisCache"
    else:
        if not _running_tests():
            import warnings

            warnings.warn(
                f"Redis at {REDIS_URL!r} is not reachable, so the rate limits are "
                "kept in the memory of each worker process. Start Redis, or set "
                "CACHE_USE_REDIS=0 to silence this warning.",
                RuntimeWarning,
                stacklevel=2,
            )

CACHES = {
    "default": {
        "BACKEND": _cache_backend,
        **(
            {
                "LOCATION": REDIS_URL,
                "OPTIONS": {
                    # Connection pooling: reuse a shared pool of connections
                    # instead of opening a new one for every cache operation.
                    "pool_class": "redis.ConnectionPool",
                    "max_connections": env_int("REDIS_MAX_CONNECTIONS", 50),
                    "socket_connect_timeout": 2,
                    "socket_timeout": 2,
                },
                "KEY_PREFIX": os.getenv("CACHE_KEY_PREFIX", "studymate"),
            }
            if _cache_backend.endswith("redis.RedisCache")
            else {}
        ),
    }
}

# --------------------------------------------------------------------------
# Internationalisation
# --------------------------------------------------------------------------
LANGUAGE_CODE = "en-us"
TIME_ZONE = os.getenv("TIME_ZONE", "Asia/Dhaka")
USE_I18N = True
USE_TZ = True

# --------------------------------------------------------------------------
# Static & media
# --------------------------------------------------------------------------
STATIC_URL = "/static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"

#: Where uploaded study material is written.
#:
#: This directory is deliberately NOT under ``MEDIA_ROOT``.  The debug static
#: handler publishes everything under ``MEDIA_ROOT`` without authentication,
#: so keeping the uploads in a sibling directory means a student's course
#: material can never be fetched by guessing a URL.  The files are served
#: only through the authenticated download views.
PRIVATE_UPLOAD_ROOT = BASE_DIR / "private_uploads"

#: Top-level storage prefix for uploaded study material.
DOCUMENT_UPLOAD_PREFIX = "documents"

if _running_tests():
    #: The test suite uploads files too, and those files would otherwise be
    #: left behind in the real upload directory after the test database has
    #: been rolled back.  The suite gets a directory of its own.
    PRIVATE_UPLOAD_ROOT = BASE_DIR / os.getenv("UPLOADS_TEST_DIR", ".uploads_test")

MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"

#: The storage backend for uploaded files.  Pointing ``FileField`` at the
#: private directory keeps the uploads out of the static handler's reach.
#:
#: On a single machine the local disk is enough.  A deployment that runs more
#: than one instance cannot use a local disk - each instance would see a
#: different set of files - so the uploads can be put in an S3-compatible
#: bucket instead.  Set ``AWS_STORAGE_BUCKET_NAME`` to switch over; the
#: bucket must be private, because the files are served through an
#: authenticated view and a public bucket would defeat that.
AWS_ACCESS_KEY_ID = os.getenv("AWS_ACCESS_KEY_ID", "")
AWS_SECRET_ACCESS_KEY = os.getenv("AWS_SECRET_ACCESS_KEY", "")
AWS_STORAGE_BUCKET_NAME = os.getenv("AWS_STORAGE_BUCKET_NAME", "")
AWS_S3_REGION_NAME = os.getenv("AWS_S3_REGION_NAME", "")
AWS_S3_ENDPOINT_URL = os.getenv("AWS_S3_ENDPOINT_URL", "")
AWS_S3_ADDRESSING_STYLE = os.getenv("AWS_S3_ADDRESSING_STYLE", "auto")
AWS_QUERYSTRING_EXPIRE = env_int("AWS_QUERYSTRING_EXPIRE", 300)

if AWS_STORAGE_BUCKET_NAME:
    STORAGES = {
        "default": {
            "BACKEND": "storages.backends.s3boto3.S3Boto3Storage",
            "OPTIONS": {
                "bucket_name": AWS_STORAGE_BUCKET_NAME,
                "region_name": AWS_S3_REGION_NAME,
                "endpoint_url": AWS_S3_ENDPOINT_URL,
                "addressing_style": AWS_S3_ADDRESSING_STYLE,
                "default_acl": None,
                "querystring_auth": True,
                "querystring_expire": AWS_QUERYSTRING_EXPIRE,
            },
        },
        "staticfiles": {
            "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
        },
    }
else:
    STORAGES = {
        "default": {
            "BACKEND": "django.core.files.storage.FileSystemStorage",
            "OPTIONS": {"location": PRIVATE_UPLOAD_ROOT, "base_url": "/private-uploads/"},
        },
        "staticfiles": {
            "BACKEND": (
                "whitenoise.storage.CompressedManifestStaticFilesStorage"
                if _WHITENOISE_AVAILABLE
                else "django.contrib.staticfiles.storage.StaticFilesStorage"
            ),
        },
    }

# --------------------------------------------------------------------------
# Email
# --------------------------------------------------------------------------
#: The console backend prints the message to the log, so the password-reset
#: flow can be tried without an SMTP server.  A deployment sets
#: ``EMAIL_BACKEND`` to the SMTP backend and fills in the rest.
EMAIL_BACKEND = os.getenv(
    "EMAIL_BACKEND", "django.core.mail.backends.console.EmailBackend"
)
EMAIL_HOST = os.getenv("EMAIL_HOST", "")
EMAIL_PORT = env_int("EMAIL_PORT", 587)
EMAIL_HOST_USER = os.getenv("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.getenv("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = env_bool("EMAIL_USE_TLS", True)
EMAIL_TIMEOUT = env_int("EMAIL_TIMEOUT", 10)
DEFAULT_FROM_EMAIL = os.getenv("DEFAULT_FROM_EMAIL", "no-reply@studymate.local")
SERVER_EMAIL = DEFAULT_FROM_EMAIL

# --------------------------------------------------------------------------
# API tokens
# --------------------------------------------------------------------------
#: How long an API token stays valid.  A token is a bearer credential, so it
#: is stored hashed and it expires; a leaked token is therefore useful for a
#: bounded time and can be revoked before that.
API_TOKEN_TTL_DAYS = env_int("API_TOKEN_TTL_DAYS", 30)

#: How many sessions a single account may have at the same time.  The oldest
#: is revoked when the limit is reached.
API_MAX_ACTIVE_TOKENS = env_int("API_MAX_ACTIVE_TOKENS", 5)
AI_RATE_LIMIT_PER_MINUTE = env_int("AI_RATE_LIMIT_PER_MINUTE", 10)

# --------------------------------------------------------------------------
# Django REST Framework
# --------------------------------------------------------------------------
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        # Token first so an unauthenticated request gets a 401 with a
        # WWW-Authenticate header; session auth still works for the
        # server-rendered pages and the JS front-end.
        "apps.api.authentication.ExpiringTokenAuthentication",
        "rest_framework.authentication.SessionAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
    ],
    "DEFAULT_FILTER_BACKENDS": [
        "django_filters.rest_framework.DjangoFilterBackend",
        "rest_framework.filters.OrderingFilter",
        "rest_framework.filters.SearchFilter",
    ],
    "DEFAULT_PAGINATION_CLASS": "apps.api.pagination.StandardPagination",
    "PAGE_SIZE": 20,
    "DEFAULT_THROTTLE_CLASSES": [
        "apps.api.throttling.ScopedRateThrottle",
    ],
    "DEFAULT_THROTTLE_RATES": {
        "chat": f"{env_int('RATE_LIMIT_CHAT', 30)}/hour",
        "generate": f"{env_int('RATE_LIMIT_GENERATE', 20)}/hour",
        "upload": f"{env_int('RATE_LIMIT_UPLOAD', 30)}/hour",
        "auth": f"{env_int('RATE_LIMIT_AUTH', 20)}/hour",
        "auth_ip": f"{env_int('RATE_LIMIT_AUTH_IP', 300)}/hour",
        "ai": f"{env_int('AI_RATE_LIMIT_PER_MINUTE', 10)}/minute",
        "default": "300/hour",
    },
    # How many reverse proxies sit in front of the app.  DRF uses this to
    # work out the real client address from ``X-Forwarded-For``: with a
    # value of ``None`` it trusts the whole header, which lets a client
    # mint a fresh rate-limit bucket per request.  ``0`` means the app is
    # reached directly and the header is ignored entirely; behind nginx
    # set this to the number of proxy hops (usually ``1``) and make sure
    # the proxy overwrites the header rather than appending to it.
    "NUM_PROXIES": env_int("NUM_PROXIES", 0),
    "EXCEPTION_HANDLER": "apps.api.exceptions.custom_exception_handler",
    "TEST_REQUEST_DEFAULT_FORMAT": "json",
}

# --------------------------------------------------------------------------
# CORS
# --------------------------------------------------------------------------
_default_cors_origins = (
    "http://localhost:8000,http://127.0.0.1:8000" if DEBUG else ""
)
CORS_ALLOWED_ORIGINS = [
    o.strip()
    for o in os.getenv("CORS_ALLOWED_ORIGINS", _default_cors_origins).split(",")
    if o.strip()
]
CORS_ALLOW_CREDENTIALS = True

# --------------------------------------------------------------------------
# Celery
# --------------------------------------------------------------------------
CELERY_BROKER_URL = REDIS_URL or "redis://127.0.0.1:6379/0"
CELERY_RESULT_BACKEND = CELERY_BROKER_URL
CELERY_TASK_SERIALIZER = "json"
CELERY_RESULT_SERIALIZER = "json"
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_TIMEZONE = TIME_ZONE
CELERY_TASK_TRACK_STARTED = True
CELERY_TASK_TIME_LIMIT = 60 * 30
CELERY_TASK_SOFT_TIME_LIMIT = 60 * 25
CELERY_BROKER_CONNECTION_RETRY_ON_STARTUP = True
CELERY_WORKER_PREFETCH_MULTIPLIER = 1
CELERY_TASK_ACKS_LATE = True
CELERY_RESULT_EXPIRES = 60 * 60 * 24

#: Fail fast when the broker is unreachable instead of retrying for minutes.
#: Without Redis the upload endpoint falls back to processing the document
#: inline, so a short timeout keeps the request responsive.
CELERY_BROKER_CONNECTION_TIMEOUT = env_float("CELERY_BROKER_CONNECTION_TIMEOUT", 2.0)
CELERY_BROKER_TRANSPORT_OPTIONS = {
    "max_retries": 1,
    "interval_start": 0,
    "interval_step": 0.2,
    "interval_max": 0.5,
}
CELERY_BROKER_CONNECTION_MAX_RETRIES = 1

#: When True the document pipeline runs inline instead of via Celery.
#: Useful for tests and for single-user development machines without Redis.
CELERY_TASK_ALWAYS_EAGER = env_bool("CELERY_TASK_ALWAYS_EAGER", False)

#: When True the upload endpoint never tries to reach a broker; documents are
#: processed inline.  Set this when Redis is not available.
CELERY_USE_BROKER = env_bool("CELERY_USE_BROKER", True)

# --------------------------------------------------------------------------
# Gemini / AI engine
# --------------------------------------------------------------------------
# Tests never see the real key from .env (they must not call a live model).
GEMINI_API_KEY = "" if _running_tests() else os.getenv("GEMINI_API_KEY", "")
# Google retires model versions for new keys (gemini-2.x answers 404 "no longer
# available to new users"), so the default is the always-current Flash alias.
GEMINI_TEXT_MODEL = os.getenv("GEMINI_TEXT_MODEL", "gemini-flash-latest")
GEMINI_EMBED_MODEL = os.getenv("GEMINI_EMBED_MODEL", "gemini-embedding-001")

#: When no Gemini API key is configured the AI engine falls back to a fully
#: local, deterministic provider so the application remains runnable and
#: testable without network access.  Set ``AI_FALLBACK_ENABLED=0`` to disable
#: the fallback entirely, or ``=1`` to force it on even with a key present.
#:
#: The fallback is a *development* mode.  It quotes the retrieved passages
#: instead of writing prose, and it builds every quiz option out of the
#: material, so a deployment that fell back to it by accident would look
#: healthy while answering nothing a student could use.  In a deployment it
#: therefore has to be switched on deliberately, and a deployment with
#: neither a key nor the fallback refuses to start.
AI_FALLBACK_ENABLED = env_bool(
    "AI_FALLBACK_ENABLED", DEBUG or _running_tests()
)

if not (DEBUG or _running_tests()) and not GEMINI_API_KEY and not AI_FALLBACK_ENABLED:
    raise ImproperlyConfigured(
        "GEMINI_API_KEY is not set and AI_FALLBACK_ENABLED is off, so the AI "
        "engine has no provider. Set GEMINI_API_KEY, or set AI_FALLBACK_ENABLED=1 "
        "to run the app on the local fallback provider."
    )

#: Optional error tracking.  When a DSN is configured the exceptions are
#: reported to Sentry; without one the app simply logs them.
SENTRY_DSN = os.getenv("SENTRY_DSN", "")
SENTRY_ENVIRONMENT = os.getenv("SENTRY_ENVIRONMENT", "production")
SENTRY_TRACES_SAMPLE_RATE = env_float("SENTRY_TRACES_SAMPLE_RATE", 0.0)
SENTRY_PROFILES_SAMPLE_RATE = env_float("SENTRY_PROFILES_SAMPLE_RATE", 0.0)

#: Number of texts sent per embedding request (Gemini batch limit).
EMBED_BATCH_SIZE = env_int("EMBED_BATCH_SIZE", 100)

# --------------------------------------------------------------------------
# ChromaDB
# --------------------------------------------------------------------------
CHROMA_DIR = BASE_DIR / os.getenv("CHROMA_DIR", "chroma_data")
CHROMA_COLLECTION = os.getenv("CHROMA_COLLECTION", "studymate")

#: How many records ChromaDB may hold before it writes its search index to
#: disk.  The default is 1000, which is far too many for a study app: the
#: map from vector id to index label is only written to disk at that point,
#: so a process that stops before the threshold leaves vectors in the
#: metadata store that the index can no longer find.  The tutor then answers
#: "not found in your material" for material the student really did upload.
#: A small threshold keeps the index and the metadata store in step.
CHROMA_HNSW_SYNC_THRESHOLD = env_int("CHROMA_HNSW_SYNC_THRESHOLD", 25)

#: How many records ChromaDB buffers before it adds them to the search
#: index.  Kept small for the same reason as the sync threshold above.
CHROMA_HNSW_BATCH_SIZE = env_int("CHROMA_HNSW_BATCH_SIZE", 25)
# When the index returns fewer results than asked for, up to this many of the
# student's own vectors are read and scored exactly, so a vector the index has
# not taken in yet (right after an upload) is not missed. 0 switches it off.
CHROMA_EXACT_SCAN_LIMIT = env_int("CHROMA_EXACT_SCAN_LIMIT", 2000)

#: True when this process is the test suite, which then gets a vector store
#: of its own.  The vector store lives on disk, so without this a test run
#: would write its vectors into the real collection, where they would outlive
#: the rolled-back test database and pile up on every run.
CHROMA_IS_TEST_STORE = _running_tests()
if CHROMA_IS_TEST_STORE:
    CHROMA_DIR = BASE_DIR / os.getenv("CHROMA_TEST_DIR", ".chroma_test")

# --------------------------------------------------------------------------
# RAG tuning
# --------------------------------------------------------------------------
RAG_CHUNK_SIZE = env_int("RAG_CHUNK_SIZE", 2000)
RAG_CHUNK_OVERLAP = env_int("RAG_CHUNK_OVERLAP", 200)
RAG_TOP_K = env_int("RAG_TOP_K", 6)
RAG_SIMILARITY_THRESHOLD = env_float("RAG_SIMILARITY_THRESHOLD", 0.55)

#: Refusal threshold used when the local fallback provider is active.
#:
#: The fallback scores a match by the overlap coefficient (the share of the
#: question's terms that appear in the passage) rather than by cosine
#: similarity, because its vectors are lexical rather than semantic.  A
#: calibration run over in-scope and out-of-scope questions put every
#: in-scope question at 0.25 or above and every out-of-scope question at
#: 0.00, so 0.15 sits in the gap with margin on both sides.
RAG_FALLBACK_SIMILARITY_THRESHOLD = env_float("RAG_FALLBACK_SIMILARITY_THRESHOLD", 0.15)

# --------------------------------------------------------------------------
# Uploads
# --------------------------------------------------------------------------
MAX_UPLOAD_MB = env_int("MAX_UPLOAD_MB", 25)
MAX_UPLOAD_BYTES = MAX_UPLOAD_MB * 1024 * 1024
ALLOWED_UPLOAD_EXTENSIONS = {".pdf", ".docx", ".pptx", ".txt"}

# --------------------------------------------------------------------------
# Security
# --------------------------------------------------------------------------
SESSION_COOKIE_HTTPONLY = True
CSRF_COOKIE_HTTPONLY = False  # the JS front-end reads it for fetch headers
# Accepted trade-off: the SPA must read the CSRF token from the cookie, so it
# cannot be HttpOnly.  This is only safe in combination with the strict CSP
# (no unsafe-eval) in apps/core/middleware.py, which keeps injected scripts
# from running and reading the token.  See issue 16 of the iteration-8 audit.
CSP_REPORT_ONLY = env_bool("CSP_REPORT_ONLY", False)
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
X_FRAME_OPTIONS = "DENY"
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"

if not DEBUG and not _running_tests():
    SECURE_SSL_REDIRECT = env_bool("DJANGO_SECURE_SSL_REDIRECT", True)
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = env_int("DJANGO_SECURE_HSTS_SECONDS", 60 * 60 * 24 * 30)
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    # Submitting to the browser preload list is effectively irreversible, so
    # it is opt-in rather than enabled by default.
    SECURE_HSTS_PRELOAD = env_bool("DJANGO_SECURE_HSTS_PRELOAD", False)
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

# --------------------------------------------------------------------------
# Logging
# --------------------------------------------------------------------------
LOG_DIR = BASE_DIR / "logs"
LOG_DIR.mkdir(exist_ok=True)

#: How the log lines are written.  ``verbose`` is for a developer, ``json``
#: is for a log shipper, which cannot read a plain sentence.
LOG_FORMAT = os.getenv("LOG_FORMAT", "verbose").strip().lower()

_log_formatter = "json" if LOG_FORMAT == "json" else "verbose"

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {
        "request_id": {"()": "studymate.logging.RequestIdFilter"},
    },
    "formatters": {
        "verbose": {
            "format": "[{asctime}] {levelname} {name} {request_id}: {message}",
            "style": "{",
        },
        "json": {
            "()": "studymate.logging.JsonFormatter",
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": _log_formatter,
            "filters": ["request_id"],
        },
        "file": {
            "class": "logging.handlers.RotatingFileHandler",
            "filename": str(LOG_DIR / "studymate.log"),
            "maxBytes": 5 * 1024 * 1024,
            "backupCount": 3,
            "formatter": _log_formatter,
            "filters": ["request_id"],
            "encoding": "utf-8",
        },
    },
    "root": {"handlers": ["console", "file"], "level": "INFO"},
    "loggers": {
        "django.db.backends": {"level": "WARNING", "handlers": ["console", "file"], "propagate": False},
        "studymate": {"level": "INFO", "handlers": ["console", "file"], "propagate": False},
    },
}

if _running_tests():
    # Tests log deliberate failures (fake models, invalid ids, rejected
    # requests); they must not end up in the server's log file.
    LOGGING["handlers"]["file"] = {"class": "logging.NullHandler"}


# --------------------------------------------------------------------------
# Feature areas
# --------------------------------------------------------------------------
# Each product area keeps its settings in studymate/settings_parts/<area>.py.
# Its ``apply(ns)`` gets this module's namespace and may add or change
# settings (for example append its app to INSTALLED_APPS).
import importlib as _importlib  # noqa: E402

for _part in ("accounts", "staff", "ai_limits", "planner", "notifications", "learning", "infra", "research",
              "videos", "ocr"):
    _importlib.import_module(f"studymate.settings_parts.{_part}").apply(globals())
