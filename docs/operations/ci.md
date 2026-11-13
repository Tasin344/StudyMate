# Continuous integration

Workflow: `.github/workflows/ci.yml`. It runs on every push, pull request and
tag (`v*`), and a newer push to the same branch cancels the older run.

| Job | What it proves | Blocking |
|---|---|---|
| **test** | Django suite on **MySQL 8.0** (service container, tz tables checked) + **Redis 7**, `manage.py test --parallel 4` under coverage; `makemigrations --check`; `spectacular --validate --fail-on-warn`; `check --deploy --fail-level WARNING` with production settings; diagnostics/admin/evaluation scripts | yes |
| **frontend** | `npm ci`, `npm run check` (unresolved identifiers), `npm run build`, then `git diff --exit-code -- static/spa/dist` (new or removed chunks count too) | yes |
| **e2e** | Playwright (chromium) against `runserver` on MySQL after `migrate` + `ensure_demo_user`. Skipped with a notice while `frontend/e2e/` does not exist | yes, once present |
| **security** | pip-audit, bandit, npm audit (policy below) | partly |
| **lint** | `compileall` (blocking) + ruff (report only) | compile only |
| **docker** | `docker compose config` with `.env.production.example`, `docker build`, and a check that the image runs as non-root and imports the app | yes |

Python 3.14 (same as the development venv) and Node 20.

## Security policy (what fails the build)

- **pip-audit -r requirements.txt: blocking.** A published vulnerability in a
  runtime dependency fails CI even without a code change. That is intended:
  upgrade the package, or accept the advisory explicitly with
  `--ignore-vuln <ID>` plus a comment explaining why it does not apply.
- **bandit: blocking on HIGH severity only** (`-lll`). Medium and low
  findings are printed by a separate non-blocking step (`-ll --exit-zero`).
  Tests and migrations are excluded. Bandit's medium findings in this code
  base are mostly reviewed false positives (e.g. `subprocess` calls with
  fixed argv in `apps/core/backup.py`), so gating on them would create noise.
- **npm audit --omit=dev --audit-level=high: blocking.** These are the
  packages that ship in the browser bundle (react, pdfjs-dist, @sentry/browser, ...).
  The full audit, including build tooling (vite, tailwind, playwright),
  runs non-blocking: none of that code runs in production.

## Coverage

`.coveragerc` measures `apps/` and `studymate/` and omits migrations, tests
and management commands. Data comes from Django's parallel workers
(`parallel = true`, `concurrency = multiprocessing`); CI runs
`coverage combine` before `coverage report`. `coverage.xml` is uploaded as
an artifact.

Floor: `fail_under = 75`. Measured on 2026-11-12: **80.7%** of executable
lines (15,413 / 19,097 in 198 files, 815 tests). coverage.py could not be
installed on the offline development machine, so this number comes from an
equivalent line tracer built on `sys.monitoring` (same omit rules; the
denominator includes files that are never imported). coverage.py counts
statements rather than lines, so its figure can differ by a point or two.
After the first CI run, set the floor to (the reported total - 1).

Lowest-covered modules (candidates for tests): `studymate/celery.py`,
`apps/documents/youtube.py`, `apps/planner/views.py` (legacy template
views), `apps/ai_engine/web_search.py`, `apps/documents/cleanup.py`.

## The committed bundle check

Django serves `static/spa/dist/` straight from git; nothing builds at deploy
time outside Docker. The frontend job rebuilds the bundle and fails if the
result differs from the commit, so `frontend/src` and the shipped bundle
cannot drift apart. Fix: `cd frontend && npm run build`, then commit `static/spa/dist`.

The check found real drift on the first run: on commit `bfc27ac`, a fresh build differs from the
committed bundle (different `index`/`AdminConsole` chunk hashes, and the
lazily loaded Sentry chunk `esm-*.js` is missing from the commit). Commit a
fresh `npm run build` before pushing, or this job fails.

## Running the same checks locally

```sh
.venv/bin/python manage.py test --parallel 4 --noinput          # MySQL from .env
.venv/bin/python manage.py makemigrations --check --dry-run
.venv/bin/python manage.py spectacular --validate --fail-on-warn --file /tmp/openapi.yml
DJANGO_DEBUG=0 DJANGO_SECRET_KEY=... DJANGO_ALLOWED_HOSTS=example.com SITE_URL=https://example.com \
  AI_FALLBACK_ENABLED=1 .venv/bin/python manage.py check --deploy --fail-level WARNING
cd frontend && npm run check && npx vite build --outDir /tmp/spa-check --emptyOutDir   # never overwrite the committed bundle by accident
```

Results of local runs on 2026-11-12 (offline machine):

- YAML parsed with PyYAML: 6 jobs (test 12 steps, frontend 7, e2e 8, security 9, lint 4, docker 4).
- `spectacular --validate`: 0 errors, 0 warnings.
- `check --deploy --fail-level WARNING`: "no issues (1 silenced)" (W021, HSTS
  preload, which is a deliberate opt-in). This ran with **no `.env`** in a
  clean copy of the tree, so it matches a CI checkout.
- Security scans, run locally through Tor on 2026-11-13:
  - **pip-audit** (168 installed packages): 5 advisories, all in `chromadb`
    1.5.9 with no fixed release: PYSEC-2026-311 (CVE-2026-45829),
    PYSEC-2026-3813 (CVE-2026-45830), PYSEC-2026-3814 (CVE-2026-45833),
    PYSEC-2026-3815 (CVE-2026-45831). They are code injection and
    cross-tenant access flaws in Chroma's **HTTP server** (`/api/v2`
    endpoints, `SimpleRBACAuthorizationProvider`). StudyMate only uses the
    embedded `chromadb.PersistentClient` inside the Django/Celery processes;
    no Chroma server runs or listens anywhere (see docker-compose.yml), so
    they are not reachable. CI ignores exactly these IDs with that comment;
    re-check on every Chroma upgrade.
  - **bandit** (`-ll`): 0 high, 5 medium. Four are SQL strings in
    `apps/core/backup.py` built from introspected or `check_identifier`-
    validated table names (false positives). The fifth, `xml.etree` parsing
    of YouTube caption XML, was hardened: documents with a DTD or entity
    declaration are refused (`YouTubeCaptionXmlTests`).
  - **npm audit**: 0 vulnerabilities, including dev tooling.
- Docker build: not run locally (no running Docker/Podman daemon, and images
  cannot be pulled offline).
