# StudyMate AI - architecture

StudyMate is one Django project. It serves a React single-page app and a
REST API. MySQL, Redis, a ChromaDB vector store on disk, Celery workers, and
the Gemini API sit behind it. This document describes how the pieces fit
together. Operational procedures are in [operations/runbook.md](operations/runbook.md).

## Components

| Component | Code | Role |
|---|---|---|
| SPA | `frontend/src/` (React 18, Vite, Tailwind) -> committed build in `static/spa/dist/` | The whole student and staff UI. Uses hash routing (`#/courses`, `#/read/<doc>?page=N`, ...) and is served at `/` by `spa_view` |
| Django apps | `apps/accounts` (custom user, verification, password reset, export/delete), `courses`, `documents` (upload, extraction, processing), `ai_engine` (RAG, providers, vector store), `chat` (tutor sessions, citations), `quizzes` (quizzes, flashcards, spaced repetition, sharing/groups), `planner` (tasks, deadlines, calendar feed), `notifications` (in-app/email/push, schedules), `dashboard`, `exports`, `support` (tickets, staff audit log), `core` (health, CSP, request context, usage/quotas, backups) | Domain logic and admin |
| REST API | `apps/api/` (DRF, `/api/v1/` + the unversioned `/api/` alias), split into `urls_<area>.py` modules | Everything the SPA does goes through it. OpenAPI at `/api/schema/`, Swagger at `/api/docs/`, ReDoc at `/api/redoc/` |
| Settings | `studymate/settings.py` + `studymate/settings_parts/<area>.py` (`apply(ns)` runs at the end) | 12-factor: everything comes from the environment (`.env.example` lists every variable) |
| Celery worker | `studymate/celery.py`, `apps/documents/tasks.py`, `apps/notifications/tasks.py` | Document processing (extract -> chunk -> embed -> index), orphan-vector cleanup, notification delivery |
| Celery beat | `CELERY_BEAT_SCHEDULE` in `settings_parts/notifications.py` | Deadline reminders, review nudges, weekly digests, deferred delivery, pruning |
| MySQL 8 / MariaDB | `DATABASES` (PyMySQL), utf8mb4 | All relational data, including the chunk texts |
| ChromaDB | `apps/ai_engine/vector_store.py`, persisted in `CHROMA_DIR` | Embeddings with owner/course/document metadata (cosine space) |
| Redis | `REDIS_URL` | Cache, DRF throttle counters (shared across workers), Celery broker |
| Gemini API | `apps/ai_engine/gemini_client.py` | Generation and embeddings. `dev_provider.py` is a local fallback (hashing embeddings, extractive answers) used when there is no key or `AI_FALLBACK_ENABLED=1` |
| Observability | `studymate/sentry.py`, `studymate/logging.py`, `studymate/log_context.py`, `/health/` | Sentry (server + lazily loaded browser SDK), JSON logs with request/user/path, health checks |

## Request flow

```mermaid
sequenceDiagram
    participant B as Browser (SPA)
    participant P as nginx / LB (TLS)
    participant G as gunicorn (gthread)
    participant M as Django middleware
    participant V as DRF view
    participant D as MySQL
    participant R as Redis
    participant C as ChromaDB
    participant AI as Gemini
    B->>P: GET / (first load)
    P->>G: proxy
    G->>M: Security, CSP (nonce), CORS, Session, CSRF, Auth, LogContext, RequestContext
    M-->>B: index.html (strict CSP + csrftoken cookie); hashed assets via WhiteNoise
    B->>P: POST /api/v1/chats/{id}/ask/ (session cookie + X-CSRFToken, or Token)
    P->>G: proxy
    G->>V: authentication, IsAuthenticated, throttles
    V->>R: throttle counters, quota/cache lookups
    V->>D: session, course, ownership checks
    V->>C: hybrid retrieval (user + course filter)
    V->>AI: grounded prompt (if the context passes the threshold)
    V->>D: message + citations + usage event
    V-->>B: JSON answer with citations (ask_stream: text/event-stream)
```

Every request gets an id (`X-Request-ID`, generated if absent). The id is on
every log line, in the response headers, and on Sentry events, so one request
can be traced end to end.

## RAG pipeline

```mermaid
flowchart LR
    U["Upload PDF/DOCX/PPTX/TXT"] --> V1["validate extension + magic bytes + size"]
    V1 --> Q["enqueue_processing: Celery<br/>(inline without a broker)"]
    Q --> X["extract per page/slide<br/>extractors.py"]
    X --> K["chunk: sentence/paragraph aware,<br/>RAG_CHUNK_SIZE / OVERLAP"]
    K --> E["embed: Gemini text-embedding<br/>or hashing fallback"]
    E --> S[("ChromaDB<br/>owner/course/doc metadata")]
    K --> DB[("MySQL chunks<br/>for BM25 + citations")]
    Ask[Question] --> H["hybrid retrieval: dense + BM25<br/>fused with RRF, user + course filter"]
    S --> H
    DB --> H
    H --> T{"similarity ≥ threshold?"}
    T -- no --> NF["refuse: not found in your material<br/>(optional, labelled web search)"]
    T -- yes --> SF["safety: injection scan,<br/>quoted passages, neutralised roles"]
    SF --> GEN["Gemini answer with [n] citations"]
    GEN --> CIT["citations stored; links to #/read/doc?page=N"]
```

- **Isolation:** every vector query carries a `where` filter built from
  the authenticated user and the selected course, so a guessed id cannot
  retrieve someone else's material.
- **Concurrency:** web and worker processes share `CHROMA_DIR`. Writes and
  index reloads are serialised by `apps/ai_engine/chroma_lock.py`, a
  cross-process file lock. Backups hold the same lock while they copy the store.
- **Cost control:** each AI call goes through `apps/core/usage.py`.
  `enforce_quota` runs before the call and `record_ai_usage` records tokens
  and cost afterwards. Per-minute (`AI_RATE_LIMIT_PER_MINUTE`) and per-hour
  DRF throttles are kept in Redis.

## Asynchronous work

| Task | Trigger | Notes |
|---|---|---|
| `documents.process_document` | upload, staff re-process | Retries transient provider errors with backoff; permanent failures are written to the document's status |
| `documents.cleanup_orphan_vectors` | beat / manual | Re-checks that the document still exists before deleting its vectors |
| `notifications.*` | beat | Reminders, nudges, digests, deferred delivery, pruning. Delivered in-app, by email and by web push (VAPID) |
| `backup_all` | compose `backup` service / cron | Not Celery: a management command, so it also works without a broker |

Without a broker (`CELERY_USE_BROKER=0`) or with `CELERY_TASK_ALWAYS_EAGER=1`,
tasks run inline. The test suite and a quick local look use this mode.

## Storage

| Data | Where | Backed up by `backup_all` |
|---|---|---|
| Relational data, chunk texts, audit logs | MySQL | `mariadb-dump --single-transaction` |
| Uploaded study material | `PRIVATE_UPLOAD_ROOT` (`private_uploads/`), **outside** `MEDIA_ROOT` and served only by authenticated download views | yes |
| Avatars and other public media | `MEDIA_ROOT` (`media/`) | yes |
| Vectors | `CHROMA_DIR` (`chroma_data/`) | yes (under the Chroma lock) |
| Cache, throttle counters, broker queue | Redis (append-only file in Docker) | no (rebuildable) |
| Static files | `STATIC_ROOT`, collected at image build time, served by WhiteNoise with hashed names | no (built from git) |

Optional S3 storage for uploads: `django-storages` with the `AWS_*` settings.

## Security model

- **Authentication:** session cookies for the SPA (`SameSite=Lax`,
  `Secure` + HSTS in production), or expiring, hashed, revocable API tokens
  (`Authorization: Token ...`, `apps/api/authentication.py`). The login is
  throttled per user and per IP, and the account is locked for 15 minutes
  after 5 failures. Passwords use PBKDF2 (1.5M iterations).
- **CSRF:** `spa_view` is `@ensure_csrf_cookie`. The SPA echoes the
  `csrftoken` cookie in `X-CSRFToken` on every write, and Django's
  `CsrfViewMiddleware` enforces it for session-authenticated requests.
  Token-authenticated clients are not cookie based, so CSRF does not apply to them.
- **Content Security Policy** (`apps/core/middleware.py`): SPA responses get
  a strict policy: `script-src 'self' 'nonce-...'`, `style-src 'self'`, no
  `unsafe-eval` or `unsafe-inline`, no third-party origins (fonts, pdf.js
  and the Swagger assets are all bundled). `connect-src` gets exactly one
  extra origin, the Sentry ingest host derived from `SENTRY_FRONTEND_DSN`.
  Django-template pages (admin, docs, emails) get the regular policy. Both
  send `frame-ancestors 'none'`, `base-uri 'self'` and `form-action 'self'`.
  Set `CSP_REPORT_ONLY=1` to trial a change.
- **Authorization:** every API object is scoped to its owner. Querysets
  filter on `request.user`, and a cross-user id returns 404, not 403. Staff
  endpoints use `IsAdminUser` and write a `StaffAuditLog` entry. The API docs
  are staff-only when DEBUG is off.
- **Untrusted content:** uploads are checked by extension, magic bytes and
  size. Retrieved passages are treated as data: they are quoted, scanned for
  prompt injection, and role markers are neutralised.
- **Secrets:** they come only from the environment, never from the image
  or the repo (CI's `check --deploy` gate). Backups are 0600 and contain
  password hashes, so they are handled like secrets.
- **Abuse limits:** DRF throttles (Redis-backed, exact across workers), AI
  quotas, and upload caps (`MAX_UPLOAD_MB`).

## Deployment topology

```mermaid
flowchart TB
    user((Students / staff)) -->|HTTPS| lb[nginx / load balancer<br/>TLS, X-Forwarded-For, body size]
    lb --> web
    subgraph compose[docker compose: one image, studymate-web]
        migrate[migrate<br/>one-shot] -.completes before.-> web
        migrate -.-> worker
        migrate -.-> beat
        web[web<br/>gunicorn gthread + WhiteNoise]
        worker[worker<br/>Celery]
        beat[beat<br/>Celery beat x1]
        backup[backup<br/>backup_all every 24h]
    end
    web --> db[(MySQL 8.0<br/>db_data)]
    worker --> db
    beat --> redis[(Redis 7<br/>redis_data)]
    web --> redis
    worker --> redis
    web --- vol1[[chroma_data · uploads_data · media_data]]
    worker --- vol1
    backup --- vol1
    backup --> db
    backup --> vol2[[backups volume -> copy off-host]]
    web -->|HTTPS| gemini[Gemini API]
    worker -->|HTTPS| gemini
    web -.errors.-> sentry[Sentry]
    monitor[Uptime monitor] -->|/health/| lb
```

- Scale reads by adding gunicorn workers or threads on one host. Tutor
  traffic is bound by threads waiting on Gemini; see
  [performance/load-test.md](performance/load-test.md).
- ChromaDB is file-based, so web and worker containers must share one
  host's volume. Going multi-host means a ChromaDB server (switch `vector_store.py`
  to a ChromaDB server client) and shared object storage for uploads (S3 settings).
- Exactly one `beat`. Any number of `worker`s.
