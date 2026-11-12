# End-to-end and accessibility tests

Playwright tests live in `frontend/e2e/`. They run against a real Django server
(the built SPA in `static/spa/dist/`) with seeded accounts; they never start or
stop a server themselves.

## Run locally

1. Use a separate database (the app's DB user may create `test_*` databases):

   ```bash
   export DB_NAME=test_e2e USE_MYSQL=1 DJANGO_DEBUG=1 AI_FALLBACK_ENABLED=1 \
          CELERY_TASK_ALWAYS_EAGER=1 CELERY_USE_BROKER=0 CACHE_USE_REDIS=0 \
          RATE_LIMIT_DEFAULT=100000 RATE_LIMIT_AUTH=1000 RATE_LIMIT_AUTH_IP=5000 \
          AI_RATE_LIMIT_PER_MINUTE=300 RATE_LIMIT_GENERATE=1000 RATE_LIMIT_CHAT=1000 \
          RATE_LIMIT_UPLOAD=1000 AI_DAILY_QUESTION_LIMIT=1000 AI_DAILY_GENERATION_LIMIT=1000
   export E2E_PASSWORD="$(openssl rand -hex 16)"   # any throwaway value
   python manage.py migrate --noinput
   python manage.py seed_e2e          # e2e_student, e2e_friend, e2e_staff + a course with documents
   python manage.py runserver 127.0.0.1:8020 --noreload
   ```

2. In another shell (same `E2E_PASSWORD`):

   ```bash
   cd frontend
   npm run build                                  # the server serves the built bundle
   PW_CHROMIUM_PATH=/usr/bin/chromium npx playwright test   # or let Playwright use its own browser
   node e2e/axe-summary.js                        # violation table from the last run
   ```

`E2E_BASE_URL` overrides the server address (CI uses `http://127.0.0.1:8000`).
Under `runserver` database connections are not reused (`DB_CONN_MAX_AGE`
defaults to 0 there); otherwise every request thread keeps a MySQL
connection open and a long run ends in "Too many connections".

## What is covered

- `global.setup.js` signs the three seeded accounts in once and stores their sessions.
- `a11y.spec.js`: axe-core (WCAG 2.0/2.1 A + AA) on 24 routes in dark and light
  mode, on desktop (1366x900) and phone (390x844): 96 scans. Serious or critical
  violations fail the test. See `accessibility.md`.

Not yet automated (manual checks were done in the browser during development):
the functional journeys (register, upload, tutor, quiz types, flashcards and
offline review, planner, sharing, groups, staff console) and keyboard-only tests.
