# Watch plan: short videos for the topics that cost the student marks

Date: 2026-11-20. Status: approved approach ("pick the best one and implement it").

## Why

A course-wide "Search YouTube" button would be YouTube search inside the app: 30 topics x 4
videos, no order, no outcome. Students do not lack videos; they lack time, a reason to watch
one video rather than another, and a way to know it helped. StudyMate knows what YouTube does
not: which concepts the student keeps missing (learner model), which concepts carry marks
(exam forecast) and what their own notes say about each concept.

## What the student gets

One button per course, **Watch plan**, next to "Generate quiz":

1. A plan of 3-5 short videos (default 4), ordered by what most needs fixing:
   recent misses first, then marks at risk in past papers, then low mastery; a course without
   any quiz yet gets its foundations ("Start here").
2. Every item says why it is there, in the student's terms: "missed 3 questions",
   "about 8 marks in past papers", "mastery 35%", "start here".
3. One best video per item (ranked against the student's notes, as the tutor's video cards),
   with two alternatives behind "Another video".
4. **Find the part about X** (on demand): the video's captions are matched against the concept
   and the notes, and the student gets "Watch 2:14-6:40" with the caption line, a link that
   starts the video there. Without captions: "watch from the start".
5. **I watched it -> Check myself**: a 3-question quiz on that concept from the student's own
   material (the existing repair-session quiz). The result updates mastery, and the item shows
   mastery before -> now ("35% -> 61%").
6. **Browse all topics**: every concept of the course with "Videos" on demand and a sort
   (best match / most viewed / newest) - the course library idea, without spending quota on
   topics nobody opens.

Future uploads: the concept map is rebuilt on upload, so new concepts enter the next plan and
the browse list by themselves; "Refresh plan" rebuilds it.

## Constraints

- YouTube Data API: 10,000 units a day for the whole app; a search costs 100. A plan searches
  at most `WATCH_PLAN_SIZE + 3` topics (results cached 7 days); building is throttled per user.
  Sorting by views/date is done on the fetched candidates (no extra searches).
- Some concepts are not YouTube topics (project names such as "StudyMate AI"): concepts named
  after the course's own documents are skipped, and a topic whose best video matches the notes
  poorly (`WATCH_PLAN_MIN_MATCH`) is replaced by the next one.
- Captions come through the transcript fetcher (Tor, direct fallback); a failure says so plainly.
- Without a YouTube key or over quota every item carries a "Search on YouTube" link instead.

## Approaches considered

- A. Watch plan from the learner model (chosen): few videos, a reason each, a check after.
  Measurable (mastery before/after per item) and specific to StudyMate.
- B. Jump to the exact minute: the biggest time saver, but captions are not always available;
  built into A as an on-demand step.
- C. Course video library with sorting: useful for browsing, least distinctive, most quota;
  built into A as "Browse all topics", searched only on demand.

## Data

`WatchPlan` (user, course, language, created/updated) - one per user and course, rebuilt on
refresh. `WatchItem` (plan, concept [SET_NULL] + topic name, position, reason JSON, video JSON,
alternatives JSON, moment JSON, status todo/watched/checked, mastery_before, check quiz,
watched_at). Check score and mastery now are read live from the quiz attempt and the learner
model.

## API

- `GET  /api/learner/watch-plan/?course=` - the plan (or `null`) and the browse topics.
- `POST /api/learner/watch-plan/` `{course, language}` - build / rebuild (throttled).
- `POST /api/learner/watch-plan/items/<id>/watched|check|swap|moment/`.

## Left to the builder

Reason weights, the caption window size and the matching score, UI layout within the existing
design system (orange = actions, violet = AI, emerald = success, rose = misses).

## Decisions made while building (from live runs on real courses)

- **Is the video about the topic?** Best match >= 40% to the notes *and* the title names the
  topic, or a match >= 70%. The match alone let "Study materials" (a vague concept of a project
  report) through with an "AP Computer Science study tips" video (45%), while a correct
  "Hash Functions in Blockchain" video scored 49%. Short acronyms ("AI") need 15 points more.
- **Short first.** Videos over 25 minutes lose 15 points, so a 17-minute explainer beats a
  50-minute conference talk; a video already in the plan goes last (it stays when it is the only
  one: another minute of it).
- **Speed.** The searches still needed run in parallel (4 threads, network only): a plan builds in
  about 3-6 s (it was 31-38 s one search after another through Tor); results are cached 7 days.
- **Finding the minute.** A caption line names the concept when it and its neighbours (10 s)
  hold all its words, with suffixes stemmed, numbers unified ("Photosystem II" = "photosystem 2")
  and split words joined ("photo system"); the words the video's own title uses for the concept are
  enough when the captions never say the others. The first passage of >= 3 relevant lines wins
  (where the concept is introduced), not a denser recap later.
- **Honest failures.** A watch page that lists caption tracks it could not fetch is "try again",
  never "no captions"; captions in another script (an English title over Hindi speech) say "This
  video is in Hindi - try another video".
- **Progress survives a refresh** for concepts still in the plan (status, check, first mastery,
  and the minute for the same video).
- The check is the repair session's quiz with 3 questions (`create_repair_session(questions=3)`).
