# syntax=docker/dockerfile:1
#
# Production image for StudyMate AI.  One image runs every service of
# docker-compose.yml (web, worker, beat, backup, the one-shot migrate).
#
#   frontend  Node 20: npm ci + vite build of frontend/ -> static/spa/dist
#   builder   Python virtual environment, then collectstatic over the source
#             with the freshly built SPA bundle in place
#   runtime   venv + source + collected static files only (no compilers, no
#             node_modules, no pip cache), non-root, with a HEALTHCHECK
#
# Build:  docker build -t studymate-web:latest .
# Run:    docker compose up -d --build      (see docs/operations/runbook.md)
#
# The image never contains a secret: everything is read from the
# environment at run time, so one image is promoted between environments.

ARG PYTHON_VERSION=3.14
ARG NODE_VERSION=20

# ==========================================================================
# Stage 1 - the React SPA bundle
# ==========================================================================
FROM node:${NODE_VERSION}-slim AS frontend

WORKDIR /src/frontend
# Dependencies first, so the layer is cached until the lockfile changes.
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
# vite.config.js writes to ../static/spa/dist, i.e. /src/static/spa/dist.
RUN npm run build

# ==========================================================================
# Stage 2 - Python dependencies and collected static files
# ==========================================================================
FROM python:${PYTHON_VERSION}-slim AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Build tools are only needed while wheels without a binary build are
# compiled; they never reach the runtime image.
RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential pkg-config \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./
# The virtual environment lives outside /app so the runtime stage can copy
# it without the source.
RUN python -m venv /opt/venv \
    && /opt/venv/bin/pip install --upgrade pip wheel \
    && /opt/venv/bin/pip install -r requirements.txt

COPY . .
# The bundle built in stage 1 replaces whatever static/spa/dist the build
# context had (.dockerignore leaves it out), so the image always serves
# exactly what frontend/src builds to.
COPY --from=frontend /src/static/spa/dist ./static/spa/dist

# DJANGO_DEBUG=1 for this one command only: it lets the settings load
# without a secret key.  No key is baked into the image.
ENV DJANGO_SETTINGS_MODULE=studymate.settings
RUN DJANGO_DEBUG=1 AI_FALLBACK_ENABLED=1 /opt/venv/bin/python manage.py collectstatic --noinput \
    && rm -rf logs

# ==========================================================================
# Stage 3 - runtime
# ==========================================================================
FROM python:${PYTHON_VERSION}-slim AS runtime

# The release tag of Sentry events, /api/config/ and backup manifests
# (studymate/release.py); the image has no .git to read it from.
#   docker build --build-arg GIT_SHA=$(git rev-parse --short=12 HEAD) .
ARG GIT_SHA=unknown
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DJANGO_SETTINGS_MODULE=studymate.settings \
    PATH="/opt/venv/bin:$PATH" \
    SENTRY_RELEASE=studymate@${GIT_SHA}

WORKDIR /app

# curl: the HEALTHCHECK.  mariadb-client: mariadb-dump/mariadb for
# `manage.py backup_all` / `restore_all` (talks to MySQL 8 as well).
# libgomp1: OpenMP runtime that onnxruntime (a chromadb dependency) links
# against; without it `import chromadb` fails in a slim image.
RUN apt-get update \
    && apt-get install -y --no-install-recommends curl mariadb-client libgomp1 \
    && rm -rf /var/lib/apt/lists/*

# The application never runs as root.
RUN groupadd --system --gid 10001 app \
    && useradd --system --uid 10001 --gid app --home-dir /app --shell /usr/sbin/nologin app

COPY --from=builder /opt/venv /opt/venv
COPY --from=builder --chown=app:app /app /app
COPY --chmod=0755 deploy/docker/entrypoint.sh /usr/local/bin/entrypoint.sh

# Writable paths.  Named volumes mounted over them inherit this ownership
# when Docker first populates them.
RUN mkdir -p /app/logs /app/chroma_data /app/private_uploads /app/media /app/backups \
    && chown -R app:app /app/logs /app/chroma_data /app/private_uploads /app/media /app/backups

USER app

EXPOSE 8000

# /health/ answers 503 when the database, cache or vector store is broken,
# so a broken deployment is reported unhealthy.  Services of this image that
# serve no HTTP (worker, beat, backup, migrate) override or disable it in
# docker-compose.yml.
HEALTHCHECK --interval=30s --timeout=10s --start-period=60s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8000/health/ || exit 1

ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
CMD ["gunicorn", "--config", "gunicorn.conf.py", "studymate.wsgi:application"]
