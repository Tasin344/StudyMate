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
          RATE_LIMIT_UPLOAD=1000 AI_DAILY_QUESTION_LIMIT=1000 AI_DAILY_GENERATION_LIMIT=1000 \
          RATE_LIMIT_ACCOUNT_EXPORT=1000 RATE_LIMIT_SUPPORT=1000 RATE_LIMIT_NOTIFICATIONS_TEST=1000
   # Offline AI, as in CI (no key there). A local .env with a Gemini or OpenRouter
   # key would otherwise reach the real model, and slow or 503 replies fail the
   # timed journeys (viva, teach-back). Exported values win over .env. No web
   # search either: e2e/web.spec.js checks web answers with a stream fixture.
   export AI_PROVIDER=local GEMINI_API_KEY= OPENROUTER_API_KEY= WEB_SEARCH_ENABLED=0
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

- `global.setup.js` signs the three seeded accounts in once and stores their sessions
  (`e2e_student` "Stella", `e2e_friend` "Frida", `e2e_staff` "Stan" - distinct first
  names, because groups and share links show first names only).
- `a11y.spec.js`: axe-core (WCAG 2.0/2.1 A + AA) on 24 routes in dark and light
  mode, on desktop (1366x900) and phone (390x844). Serious or critical
  violations fail the test. See `accessibility.md`.
- Journeys (desktop; the ones marked *phone* also run on the mobile project):

| Spec | Journey |
|---|---|
| `auth.spec.js` | register (terms required, weak password rejected), sign out and back in (*phone*), neutral "forgot password" answer, public privacy/terms, switch to বাংলা and back |
| `study.spec.js` | create a course and upload a TXT until ready; reader on the seeded PDF at `?page=2`; tutor answer with a citation link, Hint mode; quiz with MCQ, true/false and short answer and per-question feedback (*phone*); "Practice my mistakes" |
| `review.spec.js` | flip and rate a whole fresh deck (mouse and keys 1-4); rate offline -> "Offline · 1 to sync" chip -> back online -> synced toast, and the server has the review |
| `planner.spec.js` | personal task with a due date moved to Done with Alt+ArrowRight (focus follows the card) and still there after reload (*phone*); exam-prep plan from an exam deadline, tick a session, persists; calendar sync URL returns `text/calendar` |
| `social.spec.js` | share a deck -> the friend opens `#/shared/<token>` and imports it into their course; create a group -> the friend joins by invite code -> both see members and the weekly leaderboard -> the owner deletes it |
| `account.spec.js` | bell: new notification, "Mark all read" clears the badge; Help & feedback message -> staff replies in `#/admin/support` -> the student sees the reply; data export downloads a ZIP; `#/admin` is "Page not found" for students and `/api/staff/` is 403 |
| `mobile.spec.js` (*phone only*) | bottom nav reaches Home/Courses/Tutor/Planner; the More sheet lists and opens Settings and Notifications; 15 main routes have no horizontal overflow at 390 px; the email-verification prompt and the install banner stack clear of each other and of the bottom nav in English and Bangla |

Every test creates its own data with unique names (the database is kept
between runs). The `page` fixture fails a test on an uncaught exception, a CSP
violation or a render crash caught by the error boundary ("This page hit a
problem"). Other accounts in the same test use `pageAs(browser, 'friend' |
'staff', testInfo)`.

Bugs these journeys found and that are fixed (each with a regression test):
concurrent sign-ins deadlocking on MySQL (500 on `/api/auth/login/`;
`apps/api/tests_token_concurrency.py`, MySQL only); `#/support` crashing for
anyone who had sent a message; group members and share links showing usernames
/ "A classmate" instead of first names (`apps/quizzes/tests_display_names.py`);
keyboard focus lost after Alt+arrow moves on the planner board; the mobile
verification prompt and install banner covering each other; `#/register` deep
links and signed-in `#/login` (auth journey).

Not automated: real push delivery, emails (checked in Django tests), Google
sign-in, PDF/DOCX/PPTX parsing beyond the seeded files, and screen-reader output.
