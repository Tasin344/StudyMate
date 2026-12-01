# StudyMate SQA report - 2026-12-01

Scope: the whole application as a **student**, an **admin** and a **signed-out visitor**, on the
running development server (`http://127.0.0.1:8000`, MariaDB, Redis, the real Gemini model), plus
the automated suites. Throwaway accounts (`sqa_a`, `sqa_b`, `sqa_c`) were created through the real
sign-up API and deleted afterwards through the app's own deletion paths; the admin account was used
only on those accounts. Commit under test: `d542c8b` plus the fixes listed in section 4.

## 1. Summary

| Layer | What was checked | Result |
|---|---|---|
| Server tests | Django suite (MySQL/MariaDB, 4 workers) | **2006 / 2006 pass** |
| Browser tests | Playwright + axe, desktop + phone (421 tests) | **368 pass, 0 fail** (53 skipped by design: desktop-only or phone-only) |
| Configuration | `manage.py check`, `makemigrations --check`, `check --deploy` with HTTPS settings | clean |
| Security scanners | bandit, pip-audit, npm audit (the CI gates) | 3 high findings **fixed**; see 2.1 |
| Permissions | 113 API routes x anonymous / student / admin | no leaks, no server errors |
| Isolation | another student and a class member against one student's data | no leaks |
| Student journeys | 50 live steps with the real AI | all pass |
| Isolation + admin journeys | 57 live steps (another student, class mode, every admin action, tickets, documents, audit) | all pass |
| Security edge cases | 27 checks + reset follow-up + script injection in the browser | all pass |
| Pages in a browser | 85 page loads (student, admin, signed out; 1440 px and 390 px) | 0 JS errors, 0 failed requests, 0 CSP violations, 0 sideways scroll |
| Django admin | 69 models: list, add and one real record each (190 pages) | 0 errors |
| Older server pages | 37 pages x 3 roles | 0 server errors |
| Speed | 15 main API calls on the showcase account | all under 100 ms (median) |

Defects found: **5** (1 high, 1 medium, 3 low) - all fixed. D5 was found after the pass, while capturing
the user manual's screenshots. Observations (no change needed or
outside the code): 4, in section 5.

## 2. Findings

### 2.1 Fixed

| # | Severity | Area | Finding | Fix |
|---|---|---|---|---|
| D1 | High (CI) | Security gate | bandit's blocking high-severity rule failed on 3 uses of SHA-1 (cache keys and an avatar URL version, `verification_eval.py`, `serializers.py`, `leaderboard.py`): the CI security job would be red. | `hashlib.sha1(..., usedforsecurity=False)`; the gate passes. |
| D2 | Low | API | `GET /api/learner/forecast/`, `/learner/answers/`, `/learner/answers/questions/` without `?course=` answered 404 "That course does not exist." - their siblings answer 400 "Choose a course.". | Same 400 `course_required`; `apps/api/tests_course_param.py`. |
| D3 | Low | Accessibility | The "Page not found" page had no top-level heading (its title was an `h3`). | `EmptyState` takes a heading level; not-found uses `h1`; e2e `nav.spec.js` "unknown addresses". |
| D5 | Medium | Navigation | Every page mounted twice per navigation: App and the Shell each kept their own copy of the address, updated by separate `hashchange` listeners that React rendered one after the other, and the Shell's container key changed one render late. Every page fetched its data twice, and the 5-minute repair page (which creates its quiz when it opens) made two identical quizzes. | App passes `route` to the Shell (one route state). The repair endpoint also reuses an untaken repair quiz from the last 30 minutes, with a row lock so two requests at once make one quiz (checked live: two simultaneous requests, one quiz). Tests: e2e `navigation-once.spec.js`, `RepairApiTests.test_opening_the_repair_again_reuses_its_quiz_until_it_is_taken`. |
| D4 | Low | Test reliability | The leaderboard light-theme contrast check failed once under full-suite load (axe measured during the 0.25 s theme fade) and passed 12/12 alone. | e2e `settled()` waits for finite CSS transitions before every axe scan in the design specs. |

### 2.2 Checked and accepted

- **pip-audit**: 5 advisories in `chromadb 1.5.9` (no fixed release). All are in Chroma's HTTP server,
  which StudyMate never runs (it embeds Chroma in-process); already documented and ignored by ID in
  `.github/workflows/ci.yml`. Re-check on every Chroma upgrade.
- **bandit medium** (informational in CI): B608 (SQL built from `quote_name` in the backup tool),
  B314 (XML parsed after a DOCTYPE/ENTITY guard), B113 (a timeout passed as a computed value). No change.
- **`check --deploy`**: HSTS and HTTPS redirect are off in the local `.env` and the compose defaults
  because those serve plain HTTP; with `DJANGO_SECURE_SSL_REDIRECT=1` and `DJANGO_SECURE_HSTS_SECONDS`
  set the check reports **0 security warnings**. Deployment checklist item.
- **Public API schema** (`/api/schema/`, `/api/docs/`): open to anyone on purpose (`SERVE_PERMISSIONS`
  AllowAny) - it documents the API; no data.

## 3. Automated suites

- Django: `manage.py test --parallel 4` -> **2006 tests, OK** (110 s). New: `tests_course_param` (3).
- Playwright (`npx playwright test --workers=2`, e2e server on :8020, local AI): before the fixes
  365 passed / 1 flaky (D4); **after the fixes 368 passed, 0 failed, 0 flaky** (11.1 min; 53 skipped
  by design - tests written for desktop only or phone only). New: the not-found heading test (D3).
  After D5: Django **2007 OK**, Playwright **372 passed, 0 failed** (53 skipped by design).

## 4. Live checks (real server, real AI)

### 4.1 Accounts (all pass)
Sign-up refuses a weak password, a mismatched confirmation, unaccepted terms and a duplicate;
sign-up works; a wrong password is refused; sign-in works; the profile says student / staff correctly;
anonymous profile is 401.

### 4.2 Permission matrix (113 routes x 3 roles)
- Anonymous: 100 routes refuse (401), 7 are POST-only (405), 2 are HTML docs (406 for JSON), **4 are
  public by design** (`account/policy`, `config`, `public/landing-example`, `schema`).
- Student: **all 8 admin routes refuse (403)**; no 5xx anywhere.
- Admin: every admin route answers.

### 4.3 Student journeys (all pass; 3 steps first failed because the test script sent the wrong field names - feedback rating, teach-back `text`, viva `length` - and passed when re-sent correctly)
Course create / duplicate code refused / edit; PDF upload processed in 15 s; text notes; an `.exe`
refused; pages; original download; material search. Tutor: grounded answer with a citation (2 s),
a follow-up ("explain it more simply") understood, a Bangla question answered in Bangla, small talk as
a template, the reader's "Explain this page" citing page 3, thumbs-up feedback, history kept.
Generation: quiz (5 questions, 12 s), quiz submitted, a second quiz with **0 repeated questions**,
flashcards + a review, summary, glossary, written-answer marking. Learner model: concept map
(15 concepts), diagnosis, focus, teach-back (needs 2 sentences; marked 38/100 for a thin
explanation), viva (start, a question on Round Robin, answer marked, scorecard), leaderboard.
Notes (create, edit, save an answer as a note), deadline (create, complete), assignment, task,
today's plan, calendar feed, notifications (list, mark all read), profile edit, notification
preferences, data export (35 KB), support ticket, AI quota.

### 4.4 Isolation and class mode (all pass)
Another student gets 404 on the course, document, download, pages, chat, concept map, quiz and quiz
submission, cannot edit or delete, cannot ask in the chat or open a chat in the course, does not see
the documents in lists. Class mode: share -> join with the code -> the member reads the document but
cannot delete it or edit the course -> the owner sees the member -> a wrong code is refused -> leave
-> access ends -> sharing stops.

### 4.5 Admin (all pass; reprocessing a healthy document is refused by design - only failed or stuck ones; documents are removed with `remove/`, so a bare `DELETE` is 405 for everyone)
Overview, usage, documents, tickets, audit, announcements history; user search and detail (quota as an
object); set limits (the student sees 75/day), an absurd limit refused, limits back to default, reset
today's quota; deactivate (sign-in refused, the open session stops), reactivate; make staff / remove
staff; reply to and resolve a ticket (the student sees the reply); delete an account only with the
typed username; an admin cannot deactivate themselves; the audit log records it all; Django admin opens
for the admin and sends a student to its login.
Not run live: **announcements** - they go to every real account on the dev database; covered by
`account.spec.js` on the e2e database.

### 4.6 Security and edge cases (all pass)
A write without the CSRF token or from another origin: 403. App page CSP: `script-src 'self' 'nonce-…'`
(no `unsafe-inline`/`unsafe-eval`), `X-Frame-Options: DENY`, `nosniff`, `Referrer-Policy: same-origin`,
HttpOnly session cookie, API responses not cacheable by shared caches. Script injection
(`<img onerror>`, `<script>`, `javascript:` links) in a note, its Markdown preview and a course title
is shown as text on 6 pages - nothing runs. Uploads: empty file, over 25 MB (with a message), a fake
PDF and another student's course refused. Over-long and empty questions and invalid deadlines refused.
Password change needs the current password; the new one works. Password reset: same answer for an
unknown email (no account probing), the link validates, sets a new password, ends old sessions, works
once, and lifts a lockout (the reset link was wrapped by the mail encoding, so the first script missed it). Five wrong passwords lock the account (the sixth try answers 423 Locked) and the right one is refused
while locked (423); the test script first expected 401/403/429, so it logged these as failures. Self-deletion needs the password and the word DELETE; afterwards the account cannot
sign in and **no course, document, chat or search-index entry is left** (`vector_status`: healthy).

### 4.7 Browser
- Page sweep (console errors, failed requests, CSP violations, crash screens, headings, sideways
  scroll): student 32 pages at 1440 px and 27 at 390 px; admin 13 + 13; signed out 9 + 9 -> **all
  clean**. A student opening `#/admin` gets "not found"; staff land on the admin Overview.
- Interactions through the UI: the course tutor (answer in 4 s with citations and "Videos on this"),
  taking a quiz (warning for an unanswered question, results with topics to revisit and the concept map
  update), the reader's "Videos for this page" with topic chips, the Bangla interface (all interface
  text in Bangla; English only in the user's own content).

### 4.8 Speed (showcase account, median of 3)
Concept map 72 ms, forecast 67 ms, diagnosis 64 ms, material search 64 ms, every other main call
56-60 ms; the app shell 44 ms.

## 5. Not covered / for the team

1. **Real people**: nobody but the developer and this run has used the new screens; a 15-minute
   session with 3-4 classmates is the remaining usability check.
2. **Voice viva with a real microphone** - automated tests use fake speech.
3. **The projector** in the defence room (modelled, not seen).
4. **GitHub Actions** status could not be checked from this machine (`gh` is not installed); D1 would
   have made the security job fail.
5. Email is printed to the console on this machine (no mail server), so verification and reset mails
   were read from the server log; a real mailbox was not tested.
