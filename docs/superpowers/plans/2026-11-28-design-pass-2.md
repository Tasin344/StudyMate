# Design pass 2 (2026-11-28): "make every area 10 on 10"

Source: the design review of 2026-11-28 (captures in ~/.hermes/cache/scratch/design_review/).
Scores before: identity 8.5, forecast 9, accessibility 9, landing 8, light theme 8, dashboard 7.5,
concept map 7.5, phones 7.5, course page 7, tutor 7, leaderboard 7, planner 6.5 (overall ~7.8).
Rule: every fix is checked by measurement on desktop 1440 and phone 390 (dark + light) and the
measurable ones are locked in an e2e design spec. Scores afterwards are honest, never a claimed 10.

## Workstream A - study surfaces (agent "study")
- [x] A1 Course page tutor: empty state with a welcome line + 3-4 suggested questions from the
      course's topics, the panel sized to its content (no half-screen empty box).
      Done: CourseTutor (pages/Tutor.jsx) - "Ask your <code> tutor" + 4 questions from the concept map
      (weakest concept first; generic ones without a map); height only once the chat has messages
      (`fillClassName`). 1440: empty panel 607px (was the fixed 772px box), question box follows the welcome.
- [x] A2 Tutor page: compact header so the conversation gets the height; chat-list delete
      moved off the always-visible row (hover/focus or an options menu).
      Done: one-line header; the conversation box fits the screen above the phone's bottom bar
      (`useFitToViewport`). 1440x900: thread 437 -> 496px, box bottom 877 -> 815; 390x844: thread
      285 -> 413px, box bottom 885 (behind the bar at 783) -> 714. Delete: `.row-action` (opacity 0 until
      row hover / focus-within; touch screens always show it).
- [x] A3 Composer (course + tutor + reader): mic/send aligned with the box and the same height;
      the two rows of toggles (mode, strict, language, quota) folded into one compact
      "Answer settings" control showing the current choice.
      Done: mic 26px / send 40px -> both 50px = the box, same bottom (rem, scales in projector mode);
      tutor/AnswerSettings.jsx: chip "Explain · Auto · Strict" opening upward (radiogroup Answer mode,
      radiogroup Answer language, switch Strict mode keep their names); quota a quiet hint on the same
      row. Course tutor thread 512 -> 580px.
- [x] A4 Course materials list: snippet never repeats the title; delete moved into a row menu.
      Done: courses/snippet.js `cleanSnippet` (drops a leading code/title/repeated heading only when the
      summary starts with them); DocumentRow: Read + options menu (Download link, Remove).
- [x] A5 Dashboard: balanced columns (no empty lower-left), streak shown kindly when 0, course
      badge initials from words ("BIO 101" -> "BIO"), greeting by time without "Good night".
      Done: column bottoms 804/933 -> 933/933 (Today grows + footer "Nothing else is due this week"
      with Add a deadline / Take a quiz; "Add a course" tile fills the row; rank card at the aside's
      foot); "Start a streak today" tile; header = Ask the tutor + "More actions" menu (Practise a viva,
      New course -> `#/courses?new=1` opens the dialog).
      Locked in e2e/design-study.spec.js (17 tests, desktop + mobile).

## Workstream B - insight surfaces (agent "insight")
- [x] B1 Concept map: untested concepts shown as "not tested yet" (no 20%), in the graph and
      the "Start with these" list; graph layout spread (no central bunching, unlinked
      concepts placed with the rest).
- [x] B2 Leaderboard: the pinned "You" row never overlaps the podium; sparse boards (1-2
      people) look intentional; no lone dash for "Your rank".
- [x] B3 Planner: calendar sync folded into a compact card/disclosure (no raw URL on the
      page); focus timer compact; one friendly empty state instead of three empty columns.
- [x] B4 Landing: "Measured, not promised" in student words (technical numbers behind a
      details link to the reports); real product previews (concept map, tutor sentence check)
      instead of the generic six-card grid.
- [x] B5 Menu: fewer destinations (course-scoped tools reachable from the course page, the
      Study tools panel shorter), nav.spec updated.

## Workstream C - coordinator
- [x] C1 Demo data: back up, remove machine-made test accounts (smoke*, t, t1-t5, u2, u<hex>,
      newuser_*, sqatest1), admin email, showcase refresh (live tutor chats, planner items,
      demo classmates for the leaderboard in seed_showcase).
- [x] C2 Build, full Django suite, full Playwright suite, captures of every area, honest scores.
- [x] C3 Commit + push.

## Notes
- C1 (coordinator, 2026-11-28 03:40): backup ~/.local/share/studymate-backups/studymate-20261128-083359.tar.gz;
  deleted 26 machine-made test accounts (no documents/attempts). New apps/learner/showcase/extras.py
  (planner week + 5 demo classmates with their OWN "BIO 101" courses - as class-mode members their
  answers refit the showcase course's learner model and broke the demo story; tests in
  test_showcase_seed). seed_showcase runs it unless --no-extras. STILL TO DO after the agents finish:
  run seed_showcase on the dev DB, replace the offline-made showcase tutor chats with 2-3 live ones.
- Workstream B (insight agent, 2026-11-28): all five done, locked in frontend/e2e/design-insight.spec.js
  (dark + light, desktop + phone).
  B1 the map/detail/focus APIs now say `evidence` + `band` for every concept reference (services._concept_ref
  with `known`, test_api test_concept_references_say_whether_there_is_any_evidence); untested = dashed "?"
  node + "Not tested yet" (learner.band.unknown renamed from "Not yet seen"; contribution.spec updated);
  layout spreads to the frame (fitHeight), unlinked concepts in a captioned row, arrows bend around
  concepts, a gutter keeps the zoom buttons off the map, names get a halo. 1440: label overlaps 0,
  sideways 0. B2 podium from 3 people; viewer row in flow, floating only on long lists; "Not ranked yet".
  B3 header = Assignment + options menu; one empty state; compact timer; calendar card -> dialog (portal),
  link never printed. B4 previews (map, sentence check, viva) + student-word proof with caveats + new public
  #/how-we-measured page with the technical numbers (README summary, threats, limitations). B5 `within`
  nav entries: Watch plan + Answer marking (course tiles) and Exam prep (planner card) left the panel,
  their parent link lights up; Study tools 15 -> 12 links.
  Follow-up: the shared Modal renders inside <main>; in light mode its glass over the dark backdrop is grey
  (#d1d1d1), so accent text inside any modal falls near 4.25:1 - render Modal through a portal and give it an
  opaque light surface (the calendar dialog does the portal + a darker accent already).
- C1 done on the dev DB (studymate): planner week (2 deadlines, 4 assignments), 5 classmates with their
  own BIO 101 + a weekly check for the showcase student (rank 3 of 6 this week), the 4 history chats
  re-asked on the live model (one in Bangla). A first seed run went to test_e2e through leaked e2e env
  variables; undone there, skill note added.
- Coordinator fixes after the agents: solid light-mode dialogs (.modal-panel), quiz results say
  "Untested -> 63%" for a first answer (untested_before), course tutor loading skeleton, dashboard
  forecast block (marks at risk + top topics), Today titles wrap on phones, per-project demo-quiz
  account for contribution.spec (failed in every full run on phone).
- C2: Django 1970 OK; Playwright full run 363 passed / 1 failed (that contribution spec; fixed, its
  files + teachback + forecast 29 passed). Scores after (honest, from captures): identity 9, forecast 9,
  accessibility 9.5, landing 8.5-9, light theme 9, dashboard 9, concept map 8.5, phones 8.5-9,
  course page 8.5, tutor 8.5-9, leaderboard 9, planner 8.5 (overall ~8.8-9).
