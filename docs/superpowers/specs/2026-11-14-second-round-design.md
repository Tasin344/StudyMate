# StudyMate: second round of contributions (design)

Date: 2026-11-14. Status: approved by the student ("implement all these"), plus a
bug report: voice-to-text in the tutor does not work.

## Why

The first round (learner model on a concept map, self-checking tutor,
Bangla-English study) gave the live demo three moments no other app has and
measured results for each. The evaluation chapter still admits two gaps: the
learner model was evaluated on *simulated* students, and nothing measures
whether a feature makes students *learn more*. This round adds four features
that each have a demo moment and, together, close those gaps with evidence
from real students.

## 0. Voice input that works in every browser (bug fix, prerequisite)

**Diagnosis.** The microphone button uses only the browser's Web Speech API.
Firefox has none (the button is hidden); Chromium has the API but no Google
speech key, so it fails with a `network` error; Chrome sends the audio to
Google's speech servers, which a restricted network cannot reach.

**Design.** Record in the browser with `getUserMedia` + `MediaRecorder` (every
modern browser), decode with Web Audio and encode 16 kHz mono WAV in the
browser (one format every model accepts), upload to `POST /api/ai/transcribe/`
(authenticated, throttled, size/duration capped, counted as AI usage), which
asks the configured model (Gemini audio understanding) for a verbatim
transcript: Bangla in Bengali script, English terms kept in Latin script.
Web Speech is kept only as a fallback when the server has no model
(offline mode). One reusable component (`VoiceInput`) with states idle /
recording (timer, level meter) / transcribing / error, used by the tutor,
teach-back and the viva. Never auto-sends.

## 1. Teach-back mode (explain it back; the tutor checks *you*)

**Demo moment.** On a concept (from the concept map, the root-cause card or
the dashboard), the student explains it in their own words, typed or spoken,
in Bangla or English. StudyMate marks each sentence of the explanation as
correct / partly / wrong (contradicts the material) / not in the material,
lists the key points of the material the explanation *missed*, links every
mark to the page, gives a short tutor comment and an explanation score, and
updates the concept's mastery. NotebookLM and Quizlet check the AI's answers
or multiple-choice answers; none grades a free explanation against the
student's own material.

**How.** Reuse the verifier in reverse: the student's explanation is split
into claims and judged against the concept's source passages (LLM judge with
the deterministic fallback); "missed points" are the key statements of the
concept's passages (definition, relations to prerequisites/dependents,
numbers) that no claim covers (LLM, fallback: key-term/sentence coverage).
Score = weighted correctness x coverage. Mastery update: a BKT observation
weighted by the score (new observation source `teachback`). Models:
`TeachBackAttempt` (user, concept, text, language, input mode, verdicts,
missed points, score, model, created). Bangla explanations of English
material are judged cross-language (the LLM judge handles it; the fallback
says it cannot judge cross-language rather than guessing).

**Evaluation (RQ4).** A labelled set of 40+ student-style explanations over the
evaluation corpus (correct, partial, with planted misconceptions, missing key
points; some in Bangla): precision/recall of misconception detection,
missed-point recall, and agreement of the explanation score with a human
grade (Spearman). `manage.py evaluate_teachback`.

## 2. Classmate study: does the root-cause repair make students learn more?

**Demo moment.** The staff console has a "Study" tab: create a study (title,
course scope, arms, duration), show its consent text, see enrolment and the
live results; students see a consent card, take a short pre-test, study for a
week with their assigned arm, and take a post-test. The defence slides show
the real result table with effect size and confidence interval.

**How.** `apps/research`: `Study`, `Arm`, `Enrollment` (consent timestamp,
random but balanced assignment stratified by pre-test score, withdrawal),
`Assessment` (pre/post per enrolled student: questions generated from the
study's concepts, the same blueprint for pre and post with different
questions), `StudyEvent` (exposure log: repair sessions started, reviews
done). Arms: *repair* (root-cause card + repair sessions, as built) vs
*control* (the same app with the root-cause card replaced by a plain "review
your weakest topic" suggestion). Feature flag per enrolment so the UI follows
the arm. Analysis command `analyse_study`: learning gain (post - pre,
normalised gain), Welch t-test and Mann-Whitney, Cohen's d / Hedges' g with
95% bootstrap CI, per-arm exposure, attrition; anonymised CSV export (no
names, hashed ids). Docs: `docs/research/protocol.md` (procedure, consent
form text, data handling, withdrawal), and a dry run on simulated
participants so the pipeline is tested before real students join.

## 3. Past-paper exam forecast

**Demo moment.** Upload a few past exam papers of the course. StudyMate splits
them into questions (with marks), maps every question to concepts of the
course's concept map, and shows a forecast: which concepts carry the most
marks across years, the student's mastery of each, and "likely to cost you
marks" = weight x (1 - mastery), with the past questions behind each concept.
One click builds a practice set modelled on those past questions, and the
exam-prep plan weights concepts by it. Bangladeshi students study from past
papers ("suggestions"); no study app connects them to the student's own
material and mastery.

**How.** `PastPaper` (course, year/term, file, status) processed by the existing
pipeline (text extraction) plus question segmentation (numbering patterns
"1.", "Q1", "(a)", "i)", marks "[5]" "(10 marks)"; LLM structured output with
the heuristic as fallback) into `PastQuestion` (paper, number, text, marks,
concepts M2M with confidence). Concept linking reuses `apps/learner/linking`.
Forecast = per concept: marks share across papers with recency weighting,
frequency, last seen year; risk = weight x (1 - mastery). Practice set:
generated questions in the style of the linked past questions (quota-limited),
fallback = the past questions themselves as short-answer practice.

**Evaluation (RQ5).** Leave-latest-out: forecast from older papers, compare with
the concepts (marks) of the newest paper: precision@k / recall@k and NDCG
against frequency-only and uniform baselines; on a seeded course with 4+
synthetic but realistic past papers, plus any real papers the student
uploads. `manage.py evaluate_forecast`.

## 4. Viva simulator (oral exam)

**Demo moment.** "Start viva" on a course: the examiner asks a question aloud
(browser speech synthesis, Bangla or English), the student answers by voice,
and the examiner follows up the way a real examiner does: probes deeper
after a partial answer, gives a hint after a weak one, moves on after a
strong one. At the end: a scorecard per question (accuracy, completeness,
use of terms, clarity) with the material's page for every mistake, and the
concepts to revise. Final-year students in Bangladesh face vivas; no study
app rehearses them against their own material.

**How.** `VivaSession` / `VivaTurn` (question, answer transcript, follow-up
type, rubric scores, verdict claims, concept). Question plan: concepts by
forecast risk and low mastery, or a chosen topic; 5-8 main questions. Each
answer is judged with the verifier against the concept's passages, then an
examiner policy (LLM, fallback: rules on the verdicts) picks follow-up /
hint / next. Rubric scores by the LLM with the deterministic fallback.
Mastery updates per answer (source `viva`). Voice via `VoiceInput`; typed
answers always possible; text-to-speech via `speechSynthesis` with a mute
toggle.

**Evaluation.** Rubric agreement with human grades on recorded/typed answers
(reuse the teach-back set where possible); examiner-policy behaviour checked
by scripted conversations.

## Cross-cutting

- Every feature: English + Bangla UI (both catalogs), accessible (axe 0 serious,
  keyboard, screen-reader labels), works at 390 px, strict CSP (no CDNs),
  offline fallback (local provider) that still shows the demo moment, tests
  (TDD), e2e journeys, docs/evaluation updated, demo script updated.
- Model calls only through the AI client (Gemini by default; quota and usage
  recorded). Tests never call a live model.

## Order

Wave 1: voice (0) + teach-back (1). Wave 2: study (2) + forecast (3).
Wave 3: viva (4), then integration: showcase seed for the new features, demo
script, evaluation chapter (RQ4, RQ5, study protocol), full e2e.
