# Improvements after the 2026-11-21 review (plan and progress)

Asked: "make those improvement and add those features" (practicality/uniqueness review).
Order: smallest risk first; each item tested (Django + Playwright) and committed before the next.

| # | Item | Status |
|---|---|---|
| 1 | First day: diagnostic check after the first upload (seeds mastery for every learner feature) | done |
| 2 | Menu: ~30 destinations grouped into 5 areas (Learn, Practise, Plan, Exams, Account) | done |
| 3 | Handwritten answer marking: photo (or typed) answer to a past-paper question, marked out of its marks against the material | todo |
| 4 | docs: related work + differentiation table; pilot-study kit (invite, schedule, what to measure) | todo |
| 5 | Class mode: one upload for the whole class (members read the course material; progress stays private) | todo |
| - | Hosting + paid AI key: needs the user (server, payment); docs/deploy checklist only | user |

## Notes per item

(filled in as each item is built: design decisions, live results, test counts, commit)

### 1. Starting check
- `apps/learner/diagnostic.py`: one question per main concept (top `DIAGNOSTIC_QUESTIONS`=8 by importance,
  in material order), one model call (`GenerationService.generate_diagnostic_quiz`), each question linked to
  its concept (topic tag, else the concept its text names, else `link_items`); without the model, one of the
  student's own questions per concept; `Quiz.Source.DIAGNOSTIC`. States: unavailable / ready / started / done /
  practised (already has answers: not offered).
- API `GET/POST /api/learner/diagnostic/`; course-page card (`frontend/src/learner/Diagnostic.jsx`), the
  onboarding's last step "Take the starting check" links to the newest course with topics.
- Live (Gemini, demo CSE 483): 6 questions in 15 s, all linked, "Mastery updated for 6 concepts", root-cause
  card. Prompt tightened after Q6 asked about the order of the lectures.
- Found on the way: deleting a course raced the course tutor's chat creation (MySQL 1451 -> 500); fixed in
  17f3f7d (retry in a transaction).
- Tests: 9 Django (test_diagnostic) + 2 Playwright x2 projects; Django 1688 OK; Playwright 249 passed, the
  1 failure was the delete race (fixed, 25/25 on repeat).

### 2. Grouped menu
- `frontend/src/components/navigation.js` is the one source: DAILY (Dashboard, Courses, Tutor, Planner: header
  + phone bottom bar), GROUPS Learn / Practise / Plan & exams (desktop "Study tools" panel with a one-line hint
  per page; phone More sheet sections without the bottom-bar pages), and the account items (avatar menu,
  last sheet section). Extensions name their `group`, `order`, `hint`; `flag` hides an item until set.
- "Studies" only while a study is open to the student (`/api/research/me/` `open`).
- Menus are opaque now (`.menu-surface`): inside the header's backdrop-filter the page text showed through.
- Tests: e2e/nav.spec.js (panel by group, axe, Escape returns focus, outside click, account menu, phone sheet);
  research API test for `open`. Django 1689 OK; Playwright 252 passed, 1 load flake (planner, 29/29 on rerun).
