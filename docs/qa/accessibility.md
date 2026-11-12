# Accessibility (WCAG 2.1 AA)

## Automated audit

`frontend/e2e/a11y.spec.js` runs axe-core with the `wcag2a`, `wcag2aa`,
`wcag21a` and `wcag21aa` tags on 24 routes, in dark and light mode, at desktop
and phone size (96 scans per run). Serious or critical violations fail CI.

| Run | Scans | Critical | Serious (rule x page) | Elements |
|---|---|---|---|---|
| Before (first baseline, 23 routes) | 92 | 0 | 41 | 116 |
| After the fixes below (24 routes) | 96 | 0 | 0 | 0 |

The final result was confirmed on two consecutive full runs (99 Playwright
tests passed each time, including sign-in setup).

## Problems found and fixed

- **Light mode drew some text near-white on white (1.03:1).** Text without its
  own colour class inherited `body`'s colour, which was set by JavaScript after
  the first render. The theme class is now applied before React renders
  (`main.jsx`), and page colours come only from the stylesheet
  (`body` / `.light body`). This also removed a dark flash for light-mode users.
- **Orange text on orange-tinted chips and tabs (light mode, 3.9-4.4:1).**
  Light-mode orange text is now `#a8380a` (at least 4.9:1 on every tinted surface).
- **Violet AI text on violet-tinted surfaces (dark mode, 3.1-4.1:1).** Violet
  text is now `#a78bfa` in dark mode (at least 4.9:1).
- **Faint planner empty-column text** (`text-ink-muted/70`, 1.8:1 in light
  mode) now uses the full muted colour.
- **Bottom navigation labels over scrolling content (3.4:1).** The bar is now
  nearly opaque (`.bottom-nav`).
- **Links distinguished by colour only (WCAG 1.4.1)** on the privacy and terms
  pages, settings, planner and sign-up form: links in running text are
  underlined.
- **Policy pages in light mode** used Tailwind arbitrary variants that the
  light theme did not override; they now use `.legal-prose` with colours for both themes.
- **The note editor had no heading.** It now has a screen-reader heading
  ("New note" / "Edit note: ...").

Already in place before the audit: skip-to-content link, labelled icon
buttons, `role="switch"` toggles with `aria-checked`, visible focus rings,
`prefers-reduced-motion` support, live regions for toasts and save status.

## Limits of this audit

- axe-core finds roughly a third to a half of WCAG issues; it cannot judge
  reading order, meaningful alt text or whether a flow makes sense.
- **No real screen reader was run.** Before a release, walk these with NVDA +
  Firefox (Windows) and TalkBack + Chrome (Android):
  1. Sign in, then reach the main content with the skip link.
  2. Dashboard: headings list (H key) reads Today, Progress, Continue learning.
  3. Upload a document; the status change is announced.
  4. Ask the tutor; the answer and its citations are read; citation links say
     which document and page they open.
  5. Take a quiz with the keyboard only; results and feedback are read.
  6. Flashcard review: flip and rate with the keyboard; the rating buttons have names.
  7. Planner: move a task with Alt+arrow keys; the move is announced.
  8. Open and close a dialog; focus returns to the button that opened it.
