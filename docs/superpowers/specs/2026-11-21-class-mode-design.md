# Class mode: one upload for the whole class

Date: 2026-11-21. Item 5 of docs/superpowers/plans/2026-11-21-review-improvements.md. Status: done (notes in the plan).

## Why
Every student uploading the same slides costs each of them an evening, an embedding run and a concept
extraction (AI cost x class size), and a new student meets empty features. A class representative or a
teacher uploads once; classmates join with a code and study the same material.

## Rules (the security contract - every rule has a test)
1. A course has one **owner** (unchanged). The owner may turn on sharing: the course gets a **join code**
   (8 characters, no look-alike letters). Anyone with the code can join as a **member**. Joining is
   rate-limited (code guessing).
2. **Members can read the course's material** - the course, its documents (list, reader, file), its
   concept map (concepts and edges), its past papers and forecast - and **use it**: tutor chats, quizzes
   and flashcards generated from it, starting check, repair, teach-back, watch plan, answer marking, viva.
3. **Everything a member creates is theirs alone**: chats, quizzes, attempts, flashcards, notes, mastery,
   written answers, watch plans, viva sessions. Nobody else sees it - not the owner, not other members.
   Equally, **the owner's own study data stays private** from members: only the material is shared.
4. **Only the owner changes the course**: edit, archive, delete, upload/delete/reprocess documents, upload
   or delete past papers, rebuild the concept map, manage sharing (new code, stop sharing, remove a member).
5. The owner sees the member count and member names (to recognise the class), never their progress.
6. Leaving or being removed ends access at once (every endpoint answers 404, as for a stranger). The
   member's own data on the course is kept (back if they rejoin) and goes with their account.
7. "Stop sharing" removes the code and every member. Deleting the course deletes members' data on it
   too (the course is gone); the delete dialog says so when the course has members.
8. A course id alone gives a stranger nothing: every endpoint answers 404, never 403 (no existence leak).

## Implementation
- Models: `Course.join_code` (unique, nullable), `CourseMembership(course, user, joined_at)` unique per
  pair; admin (read-only list of memberships).
- `apps/courses/access.py` - the only place access is decided:
  `readable(user)` (owned or joined courses), `course_for(user, raw, edit=False)` (uuid parsing + 404
  semantics), `can_edit(user, course)`, `material_owner_id(user_id, course_id)` (the requester for own
  courses; the owner for a verified member; the requester otherwise = no widening).
- Retrieval: `RAGPipeline.search` / `smalltalk_reply` map the requester to `material_owner_id` before any
  filter (vectors, BM25 corpus, document titles); internal readers of chunks / past papers (forecast,
  viva, teach-back) read by the course's owner, after the API checked access.
- Per-user data queries keep filtering by `user=request.user` (unchanged): opening a course to members
  never opens per-user rows.
- API: `POST /api/courses/<id>/sharing/` (owner: turn on / new code), `DELETE` (stop sharing),
  `GET /api/courses/<id>/members/`, `DELETE /api/courses/<id>/members/<user>/` (owner),
  `POST /api/classes/join/ {code}`, `POST /api/courses/<id>/leave/` (member). Course payload gains
  `role` (owner | member), `owner_name`, `member_count`, `join_code` (owner only).
- SPA: course list shows joined classes (badge "Class · <owner>") and a "Join a class" button; course
  page: owner gets a "Share with your class" panel, members get "Shared by <owner>" + Leave and no
  write controls.
- Settings: `CLASS_MAX_MEMBERS` (200), `RATE_LIMIT_CLASS_JOIN` (20/hour).

## Out of scope (v1)
Teacher dashboards with members' progress (rule 5), several owners per course, copying a class into an
own editable course.
