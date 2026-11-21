# Improvements after the 2026-11-21 review (plan and progress)

Asked: "make those improvement and add those features" (practicality/uniqueness review).
Order: smallest risk first; each item tested (Django + Playwright) and committed before the next.

| # | Item | Status |
|---|---|---|
| 1 | First day: diagnostic check after the first upload (seeds mastery for every learner feature) | done |
| 2 | Menu: ~30 destinations grouped into 5 areas (Learn, Practise, Plan, Exams, Account) | done |
| 3 | Handwritten answer marking: photo (or typed) answer to a past-paper question, marked out of its marks against the material | done |
| 4 | docs: related work + differentiation table; pilot-study kit (invite, schedule, what to measure) | done |
| 5 | Class mode: one upload for the whole class (members read the course material; progress stays private) | done |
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

### 3. Answer marking
- Spec: docs/superpowers/specs/2026-11-21-answer-marking-design.md. `apps/learner/marking.py` (read_photos,
  payload trust rules, mark), `WrittenAnswer` (+admin, migration 0007), `MasteryEvent.Source.WRITTEN`,
  `GeminiClient.read_file` (read_pdf wraps it), `MARKING_PROMPT` / `ANSWER_PHOTO_PROMPT`, offline
  `dev_provider.extractive_marking`, API `apps/api/views_marking.py`, page `frontend/src/marking/Marking.jsx`
  (`#/mark/<course>?q=<past question>`), Study tools > Practise, "Answer it and get marked" on forecast questions.
- Live (Gemini): BIO 101 2022 Q1(b) 8 marks, typed answer with "photosystem I": 5.5/8, the error named, quotes
  verbatim, sources = lecture pages; 2021 Q4 12 marks "all G3P makes glucose": 8/12 with the error; generated
  photo read verbatim in 9 s (kept "spliting"), marked 8/8.
- Fixed on the way: RAG contexts now carry `document_id` (source links); photo reading counted in the AI
  quota/usage; tab count contrast on accent tabs (3.49 -> passes); phone grid overflow.
- Tests: 18 Django (test_marking) + e2e/marking.spec.js (2 x 2 projects) + a11y 'marking' (dark/light/bn).
  Django 1707 OK; Playwright 262 passed, 1 expected failure (nav test listed 4 Practise pages; now 5, 8/8).

### 4. Related work and pilot kit
- docs/related-work.md: Gemini Notebook, Sapling, Flourishly, Draimo vs StudyMate (checked 2026-11-21 on their
  own pages, with links), what is not new, what StudyMate adds with its measured numbers, honest limits.
- docs/pilot/README.md: runbook around docs/research/protocol.md - prerequisites (server, paid key, email,
  course, supervisor), invitation in English and Bangla, day-by-day plan, feedback form (SUS + 4 questions),
  what to bring to the defence, fallback to a usability study.

### 5. Class mode (spec docs/superpowers/specs/2026-11-21-class-mode-design.md)
- Access is decided in one place, `apps/courses/access.py`: `readable(user)` (own + joined courses),
  `course_for(user, raw, edit=False)`, `can_read`, `material_owner_id`, share / stop_sharing /
  remove_member / join / leave. `Course.join_code` (8 characters, no look-alikes) and `CourseMembership`
  (+admin, migration courses/0003).
- Course API: members list/retrieve/statistics/leave; everything else owner-only. Payload `role`,
  `owner_name`, `member_count`, `join_code` (owner only). `POST /api/classes/join/` throttled
  (`RATE_LIMIT_CLASS_JOIN` 20/hour), `CLASS_MAX_MEMBERS` 200.
- Retrieval: `RAGPipeline.search` and the small-talk document list map a verified member to the course
  owner's material for that course only; forecast / viva / teach-back read the course's chunks and papers
  (the API checked access first).
- Feature endpoints open to members for reading and their own work: documents (list, reader, pages,
  download; `is_mine` false hides delete), concept map and concept pages, repair, teach-back, viva,
  diagnostic, watch plan, forecast and past papers (read), answer marking, videos, glossary, tutor chats,
  generation (quizzes, flashcards, summaries; picking documents of the shared course works), notes,
  deadlines, weak-topic practice, dashboard analytics filter, upload limits. Owner-only: course edit and
  delete, document upload/delete, paper upload/delete/reprocess, concept-map rebuild, sharing.
- Per-user rows keep `user=request.user`; counts that summed the whole course (course quiz count,
  statistics, course switcher, legacy export) now count the user's own.
- A stranger with the course id gets 404 everywhere; course validators now say "That course does not
  exist." instead of "You do not own this course." (no existence leak, rule 8).
- SPA (`frontend/src/courses/ClassMode.jsx`): "Join a class" on the course list, class badges on cards and
  the course header, the owner's share dialog (code, copy, members with remove, new code, stop sharing),
  the member bar ("Shared by ... Your progress is private." + Leave class), no write controls for members.
  Also new: the course page's "Edit course" dialog (details + delete); deleting a shared course says how many
  classmates lose access (and the old template page's confirm says so too, rule 7).
- Live (dev, Gemini): demo shared CSE 483; a second account joined with the code typed in lower case, saw the
  PDF, the tutor answered from the owner's PDF with page citations (8/8 sentences supported), its own starting
  check was generated (201); the owner saw "Shared · 1 classmate" and the member's name, not the chat; leaving
  gave 404 on the course. Test account deleted and sharing stopped afterwards.
- Tests: apps/courses/tests_access.py (15), apps/api/tests_classes.py (9), apps/api/tests_classes_features.py
  (8), tests_retrieval class-mode cases (2); Playwright e2e/classes.spec.js (2 x desktop/phone, axe on the
  dialogs and the member bar).
