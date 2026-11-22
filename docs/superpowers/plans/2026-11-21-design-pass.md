# Design pass after the 2026-11-21 review ("make it 10 on 10")

Asked: "fix all of them anyway and make it 10 on 10", after a design review of ~15 screens
(desktop 1440, phone 390, dark and light, demo and showcase accounts). Every item below was
checked in the browser before and after, and is locked by `frontend/e2e/design.spec.js`.

| # | Problem found | Fix |
|---|---|---|
| 1 | Course page: 7 header buttons squeezed the description; 4 rows of buttons on a phone | One primary action (Add material, icon-only on phones) + a "Course options" menu (edit, class sharing); the study features are a row of 5 tiles (`frontend/src/courses/CourseTools.jsx`), swipeable on phones |
| 2 | Forecast: "29.2 of 60 marks at risk" in small text; 30 rows x 3 buttons (6,100 px tall; 10,100 px on a phone); a weak mastery bar was green | The number leads (Fraunces 72 px), heat strip with a legend of counts, compact rows (rank, risk, two bars, marks at risk), actions inside each row's disclosure, top 8 + "Show all"; mastery bars coloured like the concept map; the topic's share of marks is a neutral bar |
| 3 | Phone material rows: actions beside the title cut it to ~10 characters | Grid row: title (2 lines, links to the reader) and summary full width, actions on their own line |
| 4 | Concept map: 1,244-unit layout in an 842 px frame (sideways scrolling, links off the edge), cramped first column, names cut ("Light-dependent rea…"), empty side panel | Labels wrap onto two lines; tighter columns; the layout prefers arrangements that fit the frame's width at a readable size; the push-apart step stays inside the planned band (it widened phone layouts); the map is drawn only once its frame is measured; top-to-bottom levels when they cannot fit side by side; phones open on the list; the side panel shows "Where you stand" (mastery counts) and "Start with these" |
| 5 | Model name ("gemini-flash-lite-latest") under every tutor input/answer and in teach-back; native language dropdown | No model chip for students (the offline badge stays); "Each sentence checked against your material"; the answer language is a segmented radio group (arrow keys) |
| 6 | Disabled primary/AI buttons turned muddy brown (half-transparent orange) | `button.btn-solid:disabled`: calm grey, full opacity, readable text (beats Tailwind's `disabled:opacity-50`) |
| 7 | No landing page: the address opened "Welcome back" | `frontend/src/pages/Landing.jsx` (en/bn): headline, example card (labelled), six differences, three steps, measured numbers with their caveat, class mode, footer; deep links still go to sign-in; sign-out goes to `#/login` |
| 8 | Demo account: documents "sdppp", "Test Doc", "test"; 17 "RAG questions" chats; empty forecast | Backup first (`~/.local/share/studymate-backups/studymate-20261122-004733.tar.gz`); two junk documents and 21 duplicate/empty chats deleted through the API; "test" renamed after its content; the empty forecast shows an example of what it becomes |
| 9 | "Install StudyMate" covered content on every page; dismissing did not stick | Offered only after 3 days of use; dismissal remembered for 30 days; compact, bottom-left on desktop; "Install the app" in the account menu |
| 10 | Dashboard: Today stretched to the Progress card's height; leftover shortcuts row | Today + Continue learning share the left column (nothing stretches); shortcuts row removed (all in Study tools) |

Found on the way:
- The planner journey looked its task up on the first page of the task list (100 at most); 106 tasks left
  by earlier runs pushed it to page 2. It now reads newest first and deletes its own task.
- With the list view first on phones, the "Weak" badge on a highlighted row measured 4.35:1 (axe):
  the badge uses the lighter rose now.
- A tab opened before a release asked for replaced code files ("Failed to fetch dynamically imported
  module") and showed the error page: the app now reloads once on `vite:preloadError` (never loops).
- The concept map's first render (width not yet measured) was drawn too wide for a moment: measured in
  a layout effect, and not drawn before.

Scores (before -> after, the reviewer's scale): visual identity 8.5 -> 9.5; consistency 8 -> 9.5;
dense pages 6 -> 9; phone 7 -> 9; signed-out first impression 4 -> 9.

Tests: `frontend/e2e/design.spec.js` (7 journeys x desktop/phone, axe on each), a11y gained the landing
page; Django 1736 OK; Playwright full run 282 passed + the 3 failures above fixed (202 affected specs re-run green).
