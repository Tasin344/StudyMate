# syntax=docker/dockerfile:1
#
# Production image for StudyMate AI.
#
# The image is built in two stages:
#
#   builder   installs the build dependencies, builds the virtual
#             environment and collects the static files.
#   runtime   carries the virtual environment, the source and the collected
#             static files only - no compilers, no build headers, no pip
#             cache - and runs as an unprivileged user.
#
# Build:  docker build -t studymate-web:latest .
# Run:    docker compose up -d --build
#
# The image never contains a secret.  The key is read from the environment
# at run time, so the same image can be promoted between environments.

# ==========================================================================
# Stage 1 - builder
# ==========================================================================
FROM python:3.12-slim AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# The build dependencies are only needed while the wheels are built; they
# never reach the runtime image.  The MySQL client headers are harmless even
# though the project talks to MySQL through the pure Python PyMySQL driver,
# and they keep the build working if a native client is added later.
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        build-essential \
        default-libmysqlclient-dev \
        pkg-config \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./

# The virtual environment lives outside /app so that it can be copied into
# the runtime stage without dragging the source along with it.
RUN python -m venv /opt/venv \
    && /opt/venv/bin/pip install --no-cache-dir --upgrade pip wheel \
    && /opt/venv/bin/pip install --no-cache-dir -r requirements.txt

COPY . .

# The static files are collected while the image is built, so the runtime
# container never has to write into the static directory.  DJANGO_DEBUG=1 is
# used for this one command only: it tells the settings module that a
# secret key is not required yet.  No real key is baked into the image.
ENV DJANGO_SETTINGS_MODULE=studymate.settings
RUN DJANGO_DEBUG=1 /opt/venv/bin/python manage.py collectstatic --noinput

# ==========================================================================
# Stage 2 - runtime
# ==========================================================================
FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DJANGO_SETTINGS_MODULE=studymate.settings \
    PATH="/opt/venv/bin:$PATH"

WORKDIR /app

# libmariadb3 is the client library the MySQL driver talks to; curl is used
# by the container health check below.  libgomp1 is the OpenMP runtime that
# onnxruntime - which chromadb depends on - links against: without it
# "import chromadb" fails in a slim image with a missing libgomp.so.1.
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        libmariadb3 \
        libgomp1 \
        curl \
    && rm -rf /var/lib/apt/lists/*

# The application never runs as root.
RUN groupadd --system app \
    && useradd --system --gid app --home-dir /app --shell /bin/bash app

COPY --from=builder /opt/venv /opt/venv
COPY --from=builder /app /app

# The application writes to the log directory, to the vector store and to
# the private upload directory.  The directories are created here and owned
# by the application user, so that the named volumes which are mounted over
# them inherit that ownership when Docker copies them into place.
RUN mkdir -p /app/logs /app/chroma_data /app/private_uploads /app/media /app/staticfiles \
    && chown -R app:app /app

# The entry point.  The database schema is migrated by the web container
# before it starts serving; the Celery worker deliberately does not migrate,
# because two containers migrating at the same time would fight over the
# same migration lock.  The migration is retried for a while, so a database
# that is still starting up does not take the container down with it.
#
# The script is written with printf rather than a heredoc on purpose: the
# Docker parser removes every line that starts with a "#" from a multi-line
# instruction, and that would take the shebang with it.
RUN printf '%s\n' \
    '#!/bin/sh' \
    'set -e' \
    '' \
    'case "$1" in' \
    '    gunicorn)' \
    '        tries=0' \
    '        until python manage.py migrate --noinput; do' \
    '            tries=$((tries + 1))' \
    '            if [ "$tries" -ge 12 ]; then' \
    '                echo "The database never became available; giving up." >&2' \
    '                exit 1' \
    '            fi' \
    '            echo "Waiting for the database (attempt $tries)." >&2' \
    '            sleep 5' \
    '        done' \
    '        ;;' \
    'esac' \
    '' \
    'exec "$@"' \
    > /usr/local/bin/entrypoint.sh \
    && chmod 0755 /usr/local/bin/entrypoint.sh

EXPOSE 8000

# The probe hits the application's own health view, which answers 503 when
# the database cannot be reached, so a broken deployment is reported as
# unhealthy instead of as healthy.
HEALTHCHECK --interval=30s --timeout=10s --start-period=60s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8000/health/ || exit 1

USER app

ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
CMD ["gunicorn", "--config", "gunicorn.conf.py", "studymate.wsgi:application"]
