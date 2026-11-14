# Classmate study protocol: does the root-cause repair make students learn more?

Version 1.0 (14 November 2026). Implementation: `apps/research` (models, assignment,
tests, analysis), staff console "Study" tab (`#/admin/study`), student pages
`#/study` and `#/study/<id>`. Consent form: [consent.md](consent.md). Report:
[docs/evaluation/user-study.md](../evaluation/user-study.md), written by
`manage.py analyse_study`.

## 1. Research question

StudyMate's learner model traces mastery on the course's concept map and, when a
student misses questions, names the *root cause* (often a weak prerequisite) and offers
a five-minute *repair session* on it. The first evaluation round tested the learner
model on simulated students only. This study asks the question that matters to
students:

> **Research question.** Over one week of normal use, do students who get the root-cause card and
> repair sessions improve more on a test of their course's concepts than students who get
> a plain "review your weakest topic" suggestion?

Hypothesis H1: the repair arm's mean learning gain (post-test minus pre-test, percentage
points) is larger than the control arm's. H0: no difference. The test is two-sided.

## 2. Design

- **Two-arm randomised controlled pilot**, parallel groups, one week (staff can set
  1-90 days per study; 7 is the protocol value).
- **Arms.** *Repair*: the app as built - the root-cause card after quizzes, on the
  knowledge map and as the dashboard's "Focus next" card, with "Start a 5-minute
  repair". *Control*: the same app, but those cards are replaced by a plain suggestion
  ("Review your weakest topic: X", with flashcard review, quiz, teach-back and map links);
  no root-cause explanation and no repair button on those cards. Everything else
  (quizzes, flashcards, tutor, teach-back, the map) is identical. The arm is a per-student
  flag (`GET /api/research/me/`) that the learner UI reads; it applies from randomisation
  until the post-test is submitted, the student withdraws or the study closes.
- **Blinding.** Students are told there are two versions of the study suggestions but not
  which one they have (single-blind); the arm label is never shown to them. The researcher
  is not blind (they run the console), but scoring is automatic.
- **Randomisation.** After the pre-test, students are *stratified* by pre-test score
  (below 1/3, 1/3-2/3, above 2/3 correct) and allocated in *permuted blocks of 4* within each
  stratum (two of each arm per block, in random order). The order of block *b* of stratum
  *s* is a shuffle seeded with `"<study seed>:<s>:<b>"`; the study seed is a random number
  stored with the study and shown in the console, so the allocation sequence is fixed in
  advance, reproducible, and cannot be steered by the researcher. Every allocation is
  recorded (`Enrollment.stratum`, `assignment_index`, `arm`, `assigned_at`). Withdrawn
  students keep their place in the sequence. Code: `apps/research/assignment.py`.
- **Measures.** Two *parallel test forms* built from the student's own course: the
  *k* most important concepts of the concept map that have a definition in the material
  (default *k* = 5, chosen at the pre-test and fixed for the post-test), with the same
  blueprint per concept on both forms:
  - slot 1, meaning (multiple choice, 4 options): form A asks which statement describes the
    concept (options are definitions); form B quotes the definition and asks which concept
    it describes (options are concept names);
  - slot 2, statement (true/false): "this statement describes the concept" - true on one
    form, false (the definition of another, untested concept) on the other.
  Definitions never contain their own concept's name. Which form is the pre-test is
  randomised per student (`form_order` AB or BA), so any difference in form difficulty is
  balanced across arms. Score = percent correct; per-concept correctness is stored.
  Code: `apps/research/assessments.py` (graded with the quiz grader).
- **Exposure.** Logged between randomisation and the post-test, in the study course only:
  repair sessions started, repair quizzes finished, flashcard reviews, other quizzes,
  teach-back explanations (`StudyEvent`, via signals on the existing models; nothing else
  is logged).

## 3. Outcomes and analysis

- Primary outcome: learning gain = post - pre (percentage points).
- Secondary: Hake's normalised gain g = (post - pre)/(100 - pre) per student and for the
  arm means; exposure per arm; attrition per arm.
- Primary analysis: complete cases (both tests). Welch's t-test on the gains
  (unequal variances) and, because the gains of a 10-item test are coarse, the
  Mann-Whitney U test as a check (exact for small groups without ties, else the normal
  approximation with tie correction). Effect size: Cohen's d (pooled SD) and Hedges' g with
  95% percentile bootstrap intervals (2000 resamples, seeded with the study seed).
  alpha = 0.05, two-sided. No interim analysis is used to stop the study; the console's live
  results are descriptive.
- Attrition (withdrawn + no post-test once the study has closed) is reported per arm; a
  large difference between arms is a threat to validity and is reported as such.
- Implementation: Python standard library (`apps/research/analysis.py`), checked against
  textbook values in `apps/research/tests/test_analysis.py`. `manage.py analyse_study --study <id>`
  writes the report; `--simulate N --seed S [--effect E]` runs the whole pipeline on *N*
  simulated students with a known true effect inside a rolled-back transaction, so the
  pipeline is tested before real students join (the report is then labelled SIMULATED).

## 4. Sample size (honest statement: this is a pilot)

A final-year project can realistically recruit 20-40 classmates. With a two-sided Welch
test at alpha = 0.05, the power to detect a *large* effect (d = 0.8) is about:

| Students per arm | 10 | 15 | 20 | 26 |
|---|---:|---:|---:|---:|
| Power for d = 0.8 | 0.38 | 0.56 | 0.69 | 0.81 |
| Power for d = 0.5 | 0.18 | 0.25 | 0.33 | 0.42 |

(Monte-Carlo estimates, 4000 simulated studies each, using the study's own Welch
implementation.) About 26 completers per arm are needed for 80% power at d = 0.8. With
10-20 per arm the study is therefore a **pilot**: it can show whether the pipeline works,
estimate the effect with a (wide) confidence interval and the attrition rate, and inform a
properly powered follow-up. A non-significant result must not be read as "the repair does
not help"; the report states the confidence interval of the effect, not only a p-value.

## 5. Procedure

1. Staff create the study in the console (Study tab): title, course codes (or "any course
   with a concept map"), duration, test size, consent text (prefilled from
   [consent.md](consent.md); any change raises the version). They check the consent preview
   in English and Bangla and open the study for recruiting.
2. Eligible students (a course in scope whose concept map has at least 4 concepts with a
   definition; one live study at a time) see an invitation on the dashboard ("Not now" hides
   it). The consent page (`#/study/<id>`) shows the full consent text; joining needs the
   consent box ticked. Consent time and version are recorded.
3. The student takes the pre-test (about 10 questions, ~10 minutes); on submission they
   are stratified and randomised, and the arm switch starts.
4. They use StudyMate normally for the study duration. The status page shows the days left.
5. When the duration has passed (or staff open the post-test early, e.g. before an exam),
   the dashboard and the status page offer the post-test. Submitting it ends the arm
   switch; the student sees both scores.
6. Staff stop recruiting ("running"), then close the study. The researcher runs
   `manage.py analyse_study --study <id>`, exports the anonymised CSV and writes up the
   result. Students are debriefed (which version they had and why) after the study closes.

## 6. Data handling

- **Collected:** consent time and version, test form order, test items and answers,
  scores, per-concept correctness, the pre-test stratum and arm, exposure counts in the
  study course. Nothing outside the study course; no tutor conversations or documents.
- **Pseudonymisation:** research tables reference the enrolment, not the student's name;
  the console lists participants by a keyed-hash pseudonym (`P-` + 10 hex digits of
  HMAC-SHA256 over the study and enrolment ids with the server's secret key). The staff
  enrolment list shows no answers or scores; live results are aggregates.
- **Anonymised export** (`export.csv`): pseudonym, arm, stratum, form order, consent
  version, status, scores, gains, exposure counts - no names, emails, usernames, course
  names or dates. Every export is written to the staff audit log.
- **Storage and access:** the StudyMate database (MySQL) on the project server; access is
  limited to staff accounts (the researcher and supervisor); every staff change to a study
  is audited. Data are kept until the project is assessed, then the study is deleted
  (deleting a user account also deletes their research data).

## 7. Withdrawal

Students can leave at any time from the study page ("Leave the study"), without a reason.
Their test items, answers, scores, per-concept results and exposure log are deleted at
once. The withdrawal record keeps only the arm and stratum (so the randomisation sequence
and the attrition count stay correct), the consent version and the consent and withdrawal
times. A withdrawn student cannot rejoin the same study. The normal app (no arm switch)
returns immediately.

## 8. Ethics notes (university final-year project)

- Participation is voluntary, unrelated to marks, and declining or withdrawing has no
  consequence; classmates must not be pressured (the researcher does not see who declined).
- Both arms receive a working, useful app; the control suggestion is a reasonable study aid,
  so no student is denied help. Risks are minimal (the time for two short tests).
- Participants must be 18 or older (stated on the consent form).
- The consent text is in plain English and Bangla; the English text is authoritative and the
  Bangla translation must be checked by a native speaker before recruitment.
- Before recruiting, the protocol and consent form are approved by the project supervisor
  and, where the department requires it, its ethics review; the approval reference is
  recorded here.
- Results are reported for groups only; no individual can be identified in the report.
