# StudyMate AI - architecture

StudyMate is one Django project. It serves a React single-page app and a
REST API. MySQL, Redis, a ChromaDB vector store on disk, Celery workers, and
a configurable language model (Google Gemini or OpenRouter free models, with a
local offline fallback) sit behind it. This document describes how the pieces fit
together. Operational procedures are in [operations/runbook.md](operations/runbook.md).

## Components

| Component | Code | Role |
|---|---|---|
| SPA | `frontend/src/` (React 18, Vite, Tailwind) -> committed build in `static/spa/dist/` | The whole student and staff UI. Uses hash routing (`#/courses`, `#/read/<doc>?page=N`, ...) and is served at `/` by `spa_view` |
| Django apps | `apps/accounts` (custom user, verification, password reset, export/delete), `courses`, `documents` (upload, extraction, processing), `ai_engine` (RAG, providers, vector store), `chat` (tutor sessions, citations), `learner` (concept maps, mastery, root causes, glossary), `quizzes` (quizzes, flashcards, spaced repetition, sharing/groups), `planner` (tasks, deadlines, calendar feed), `notifications` (in-app/email/push, schedules), `dashboard`, `exports`, `support` (tickets, staff audit log), `core` (health, CSP, request context, usage/quotas, backups) | Domain logic and admin |
| REST API | `apps/api/` (DRF, `/api/v1/` + the unversioned `/api/` alias), split into `urls_<area>.py` modules | Everything the SPA does goes through it. OpenAPI at `/api/schema/`, Swagger at `/api/docs/`, ReDoc at `/api/redoc/` |
| Settings | `studymate/settings.py` + `studymate/settings_parts/<area>.py` (`apply(ns)` runs at the end) | 12-factor: everything comes from the environment (`.env.example` lists every variable) |
| Celery worker | `studymate/celery.py`, `apps/documents/tasks.py`, `apps/notifications/tasks.py` | Document processing (extract -> chunk -> embed -> index), orphan-vector cleanup, notification delivery |
| Celery beat | `CELERY_BEAT_SCHEDULE` in `settings_parts/notifications.py` | Deadline reminders, review nudges, weekly digests, deferred delivery, pruning |
| MySQL 8 / MariaDB | `DATABASES` (PyMySQL), utf8mb4 | All relational data, including the chunk texts |
| ChromaDB | `apps/ai_engine/vector_store.py`, persisted in `CHROMA_DIR` | Embeddings with owner/course/document metadata (cosine space) |
| Redis | `REDIS_URL` | Cache, DRF throttle counters (shared across workers), Celery broker |
| AI providers | `apps/ai_engine/gemini_client.py` (provider choice, `configured_provider`), `openrouter.py`, `dev_provider.py` | Text generation from **Google Gemini** (`GEMINI_API_KEY`; Flash models on the free tier, Pro with billing) or **OpenRouter** free models (`OPENROUTER_API_KEY`, sent as a `models` fallback list, with a circuit breaker on rate limits), chosen by `AI_PROVIDER` (`auto`, `gemini`, `openrouter`, `local`). When a call fails it falls back to `dev_provider.py`, the local offline provider (extractive answers, hashing embeddings), if `AI_FALLBACK_ENABLED` (default: on with `DEBUG`); `AI_PROVIDER=local` forces it. Embeddings: Gemini or local, pinned with `AI_EMBEDDINGS` (the index holds one embedder's vectors). `GET /api/ai/provider/` reports what will answer |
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
    SF --> GEN["model answer with [n] citations<br/>(Gemini / OpenRouter / offline)"]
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

## The three contributions

What sets StudyMate apart from other study apps (design:
[superpowers/specs/2026-11-13-novel-contributions-design.md](superpowers/specs/2026-11-13-novel-contributions-design.md);
measured results: [evaluation/README.md](evaluation/README.md); live demo:
[demo-script.md](demo-script.md)). All three work with any provider and keep
their behaviour, at lower quality, on the offline provider.

```mermaid
flowchart LR
    DOC["processed document<br/>(chunks, key terms)"] --> EXT["concept extraction<br/>LLM or heuristic"]
    EXT --> MAP[("Concept + ConceptEdge<br/>per course")]
    MAP --> LINK["link questions and<br/>flashcards to concepts"]
    QZ["quiz answers, flashcard ratings,<br/>hint requests"] --> BKT["BKT per concept +<br/>prerequisite propagation"]
    LINK --> BKT
    BKT --> MAS[("ConceptMastery +<br/>MasteryEvent log")]
    MAS --> DIAG["root cause, Focus next,<br/>repair session, hint depth"]
    Q["question (en / bn / Banglish)"] --> LANG["detect language,<br/>translate query"]
    LANG --> RET["hybrid retrieval of<br/>original + translated query"]
    RET --> ANS["streamed answer"]
    ANS --> VER["sentence check:<br/>evidence + judge"]
    VER --> UI["verdict chips, grounding score,<br/>reader at #/read/doc?page=N&hl=..."]
    MAP --> GLO["course glossary<br/>(Bangla explanations)"]
```

### 1. Learner model on an auto-built concept map (`apps/learner`)

| Part | Code | What it does |
|---|---|---|
| Models | `models.py`: `Concept`, `ConceptEdge` (prerequisite -> dependent, weight, evidence, source `llm`/`heuristic`), `ConceptMastery`, `MasteryEvent` (append-only log), `GlossaryEntry`; M2M links on questions and flashcards | The map and the student's state; every mastery change is replayable |
| Extraction | `extraction.py` (`build_concept_map`), `text.py`, `tasks.py` | After a document is processed (thread/Celery), the course map is rebuilt: one structured LLM call when a model is available, otherwise the deterministic extractor (noun-phrase candidates, definitions and headings, key terms, abbreviation merging, cue-phrase and definition-order edges). Cached per document (`DocumentExtraction`) until it is processed again; `manage.py build_concept_map` rebuilds by hand |
| Linking | `linking.py` | Questions and flashcards get concepts by topic and term match |
| Knowledge tracing | `bkt.py`, `services.py` (`record`, `quiz_feedback`, `flashcard_reviewed`, `record_hint`) | Bayesian Knowledge Tracing per (student, concept) with fractional observations; a failure on a dependent concept lowers the inferred mastery of its prerequisites (up to 2 hops, by edge weight, capped). Parameters are fitted per course once there is enough data |
| Diagnosis | `services.py` (`diagnose`, `focus`, `create_repair_session`), `hinting.py` | Root causes ranked by low mastery x failed dependents x edge weight; "Focus next"; a 5-minute repair session (reader page, flashcards, a short quiz - questions are generated only when fewer than 3 exist); tutor hints get smaller when mastery is low |
| API | `apps/api/views_learner.py`, `views_glossary.py`: `/api/learner/map/`, `diagnosis/`, `focus/`, `concepts/<id>/`, `repair/`, `rebuild/`, `glossary/`; the quiz submit response carries `mastery_updates` and `root_cause` | Own data only; rebuild and repair are throttled |
| UI | `frontend/src/learner/` (`KnowledgeMap.jsx` with an in-house SVG layout `ConceptMap.jsx` + `layout.js` and an accessible list view, `insight.jsx` root-cause card / live quiz map / Focus next, `Repair.jsx`) | `#/knowledge-map?course=...`, `#/repair/<concept>` |

### 2. Self-checking tutor (`apps/ai_engine/verification.py`)

After the answer has streamed (the check never delays the first token), the
answer is split into sentences; candidate evidence sentences come from the
retrieved chunks (BM25 + embedding similarity); each sentence is judged
**supported / partly supported / not in your material / contradicted** by one
batched LLM call or, without a model, by the deterministic judge (key-term
coverage, numbers, negation and opposite terms). The report (verdicts,
evidence document/page/sentence, grounding score) is sent as a follow-up
`{"verification": ...}` SSE event and stored in the message metadata.
**Strict mode** (`ChatSession.strict_mode`, a per-chat switch) regenerates the
answer from the supported content, or drops the flagged sentences when no
model is available. The SPA renders the chips and score
(`frontend/src/tutor/Verification.jsx`); an evidence link opens
`#/read/<doc>?page=N&hl=<sentence>` and the reader highlights that sentence in
the PDF text layer or the page text (`frontend/src/tutor/evidence.js`).

### 3. Bangla-English study (`apps/ai_engine/language.py`, `rag.py`)

`detect_language` tells Bengali script, Banglish (Latin script with Bangla
function words) and English apart. `RAGService.understand` translates the
question into an English search query - with the model (cached by normalised
question) or the fallback translator (a Bangla/Banglish word list plus the
course glossary and the material's own vocabulary) - and `search` runs the
hybrid retrieval for the original and translated queries and fuses them
(`fusion.rrf_fuse_many`). The query is shown to the student as "Searched your
material for: ..." (a `retrieval_query` SSE event). The answer language follows
the question or the student's choice (Auto / English / বাংলা); Bangla answers
keep the English technical terms in brackets (`prompts.py`). Bengali-script
material is Unicode-normalised on extraction, tokenised Bengali-aware for BM25,
and gets Bangla questions from the offline quiz generator. The course glossary
(`apps/learner/glossary.py`, `manage.py build_glossary`) adds a Bangla
explanation per concept, shown when a key term is hovered or focused in the
tutor, the reader and flashcards (`frontend/src/bilingual/`). Voice input uses
the browser's Web Speech API (`bn-BD` / `en-US`) and is hidden where the
browser has none.

### Demo data and evaluation commands

| Command | Purpose |
|---|---|
| `manage.py seed_showcase [--reset]` | The demo student `showcase` and the course "BIO 101 - Photosynthesis" (3 PDF decks, notes, a Bangla handout) processed through the normal pipeline, its map and a ten-day history; DEBUG or `SHOWCASE_ALLOW=1` only; offline provider unless `--use-model`. Re-embeds any document whose vectors are missing |
| `manage.py seed_e2e` | Also seeds `e2e_showcase` / `e2e_showcase_quiz` for `frontend/e2e/contribution.spec.js` |
| `manage.py evaluate_learner_model`, `evaluate_verification`, `evaluate_crosslingual`, `check_concept_extraction` | The evaluations behind [evaluation/README.md](evaluation/README.md); model responses are cached in `evaluation/` so runs resume after a rate limit |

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
