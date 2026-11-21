# Related work: what other study apps do, and where StudyMate differs

Checked on 21 November 2026 against each product's own public pages (links below). Products change
quickly; re-check before the defence. "Yes" means the product's own pages describe the feature; it
does not mean we tested it.

## The closest products

| | Gemini Notebook (Google, formerly NotebookLM) | Sapling | Flourishly | Draimo (ExamPredictor, Ink) | **StudyMate** |
|---|---|---|---|---|---|
| Answers grounded in the student's own files, with citations | Yes | Yes | Yes | Yes | Yes |
| Quizzes and flashcards from the material | Yes (MCQ, short answer, fill-in) | Yes, adaptive | Yes, spaced | Yes | Yes, spaced review, offline |
| Concept map with mastery per concept | No | Yes ("knowledge graph") | Yes (BKT) | No | Yes (BKT + prerequisite propagation) |
| Names the **root cause** (a weak prerequisite) of missed questions | No | No | Not described | No | Yes, with a 5-minute repair session |
| Teach-back (the student explains, the app finds gaps) | No | Yes (TeachBack) | No | No | Yes, English and Bangla |
| Every sentence of a tutor answer checked against the material | No (citations only) | No (citations only) | No | No | Yes: supported / contradicted / not in the material, strict mode |
| Exam topics predicted from past papers | No ("where to focus" after a quiz) | No | No | Yes: frequency, recency, marks, quotes | Yes: concepts ranked by marks share x recency |
| Prediction **personal** (x the student's own mastery: "marks at risk") | No | No | No | No (same ranking for every student) | Yes |
| Written answer marked out of a past question's marks | No | No | No | Ink checks handwritten working | Yes: scheme sums to the marks, quotes the student, cites pages, updates mastery |
| Oral-exam (viva) simulator with a rubric | Voice chat with the notebook (not an examiner) | No | No | No | Yes: follow-up questions, rubric |
| Videos chosen by the student's weak topics, with the minute that explains it | Makes its own short videos | No | Imports YouTube as a source | No | Yes (watch plan) |
| Ask in Bangla or Banglish over English slides | ~100 languages (voice) | Not described | Not described | Many languages | Yes, measured (MRR 0.51 -> 0.86) |
| Works without the AI model (offline fallback) | No | No | No | No | Yes: local retrieval, extractive answers, offline review |
| Published evaluation of its own accuracy | No | No | Pilot survey (n = 50, needs) | "Tell us what came up" after exams | Yes: docs/evaluation (below) |
| Price for a student | Free (some features paid) | Not stated | Not stated | Paid (credits) | Free to run; AI cost capped per student |

Sources: [Gemini Notebook study tools](https://blog.google/innovation-and-ai/products/gemini-notebook/new-study-tools-september-2026/),
[Gemini Notebook quizzes and flashcards](https://support.google.com/gemininotebook/answer/16958963?hl=en),
[Sapling](https://saplinglearn.com/), [Sapling: why we built it](https://saplinglearn.com/news/why-we-built-sapling),
[Flourishly](https://fluorishly.com/), [Draimo ExamPredictor](https://www.draimo.com/exam-predictor),
[Draimo: predicting from past papers](https://www.draimo.com/blog/predict-exam-questions-from-past-papers).

## What is not new (say so before an examiner does)

- Grounded tutoring with citations, generated quizzes and flashcards: every product above has them.
- A concept map with knowledge tracing: Sapling and Flourishly both build one from uploaded material;
  Flourishly also uses Bayesian Knowledge Tracing.
- Teach-back: Sapling has a TeachBack mode.
- Sharing material with others: Gemini Notebook notebooks can be shared. StudyMate's class mode adds
  that every member's quizzes, chats and mastery stay private (the owner sees names, never progress).
- Predicting exam topics from past papers: Draimo ranks topics by frequency, recency and marks, with
  quotes as evidence, and checks handwritten working (Ink).

## What StudyMate adds (and the evidence for it)

1. **The prediction is personal.** Others rank topics the same way for every student. StudyMate
   multiplies each concept's share of past marks by what the student does not yet know, so two
   students in one class get different "marks at risk" lists. Ranking quality: NDCG@5 0.733 vs 0.658
   for frequency only and 0.387 random on the newest paper (docs/evaluation/exam-forecast.md; four
   papers, a small sample).
2. **Root cause, not just weak topics.** When questions are missed, the learner model points to the
   weakest *prerequisite* and offers a repair session. True weak prerequisite ranked first for 48% of
   simulated students and in the top 3 for 87% after 6 quizzes (docs/evaluation/learner-model.md,
   simulated students).
3. **The tutor's answer is checked sentence by sentence.** Claims the material does not back are
   found with F1 0.964 (precision 0.943, recall 0.985) on 182 labelled sentences; strict mode raises
   faithfulness from 57.2% to 95.0% (docs/evaluation/tutor-verification.md).
4. **One loop from forecast to marks.** Forecast -> "Answer it and get marked" on the real past
   question -> a scheme that adds up to its marks, the student's own words that earned each mark,
   the page that supports it -> mastery updated -> watch plan and repair pick up the gaps. Each piece
   exists somewhere; the loop on the student's own course and past papers does not.
5. **Viva practice with a measured rubric.** Weighted kappa against a human rubric: accuracy 0.933,
   completeness 0.913 (docs/evaluation/viva.md).
6. **Built for Bangladeshi students.** Bangla and Banglish questions over English slides (MRR 0.513
   -> 0.861 with translation, docs/evaluation/crosslingual.md), a Bangla interface, handwritten long
   answers as in local exams, and it keeps working when the AI service or the connection is down.

## Honest limits

- No evidence yet that students learn more with StudyMate: the user study so far is simulated
  (docs/evaluation/user-study.md). The classmate pilot (docs/pilot/README.md) is the next step.
- Small evaluation sets (four past papers, 48 tutor answers, 20 viva answers).
- Some parts are rules, not AI (the forecast's weighting, the marking scheme's arithmetic): that is
  deliberate - they are predictable and checkable - and should be described as rules.
- One developer and a free-tier model: a public launch would need a paid key and a server.
