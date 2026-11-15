# Evaluation: what StudyMate's three contributions achieve, measured

StudyMate's novelty is three components that no comparable study app
(NotebookLM, Quizlet, Anki, ChatGPT study mode) offers together:

1. a **learner model on a concept map built from the student's own material**
   ("why am I getting this wrong?"),
2. a **self-checking tutor** that verifies every sentence of its answer
   against the material, and
3. **Bangla-English study**: questions in Bangla or Banglish over English
   course material.

The design is in
[`docs/superpowers/specs/2026-11-13-novel-contributions-design.md`](../superpowers/specs/2026-11-13-novel-contributions-design.md).
This chapter ties the three evaluations together. Every number below is copied
from a report that a command in this repository generated; the per-question
reports hold the full tables. Nothing here was estimated by hand.

| | Research question | Report | Command |
|---|---|---|---|
| RQ1 | Does a prerequisite-aware learner model predict the next answer better than per-item spaced repetition, and does it find the true weak prerequisite? | [learner-model.md](learner-model.md) | `manage.py evaluate_learner_model` |
| RQ2 | How well does the tutor's sentence check detect claims the material does not back, and how much does strict mode raise faithfulness? | [tutor-verification.md](tutor-verification.md) | `manage.py evaluate_verification` |
| RQ3 | Does query translation let a student ask in Bangla or Banglish and still find the right page of English material? | [crosslingual.md](crosslingual.md) | `manage.py evaluate_crosslingual` |
| RQ4 | Does teach-back find what is wrong or missing in a student's own explanation (English or Bangla), and does its score agree with a human grade? | [teach-back.md](teach-back.md) | `manage.py evaluate_teachback` |
| RQ5 | Does the past-paper forecast rank the concepts the next exam asks about (by marks) above simple baselines? | [exam-forecast.md](exam-forecast.md) | `manage.py evaluate_forecast` |
| Viva | Does the viva examiner's rubric agree with a human examiner's, and does it choose the right next move (next / follow-up / hint)? | [viva.md](viva.md) | `manage.py evaluate_viva` |
| Study | Does the root-cause repair make students learn more than plain review? (two-arm randomised pilot with classmates; pipeline tested on simulated participants) | [user-study.md](user-study.md), protocol [../research/protocol.md](../research/protocol.md) | `manage.py analyse_study` |
| (support) | Is the concept map the learner model runs on built correctly without a language model? | this page, section RQ1 | `manage.py check_concept_extraction` |

> **Models.** Rows marked *offline* or *deterministic* use no language model
> (`AI_PROVIDER=local`). Rows marked *LLM* used Google Gemini Flash-Lite
> (`gemini-flash-lite-latest`, free tier) on 2026-11-14. The model is
> configurable (Gemini, or OpenRouter free models). Every model response is
> cached in `evaluation/` (`llm_judge_verdicts.json`,
> `crosslingual_translations.json`, `crosslingual_answers.json`), so the
> commands below reproduce these numbers without calling a model, and a run
> stopped by a rate limit resumes without repeating calls.

## Summary of results

| RQ | Headline result | Data size |
|---|---|---|
| RQ1 prediction | Next-answer AUC 0.703 for BKT + propagation vs 0.547 for SM-2 recall and 0.503 for the global rate (all answers); on a concept's first answer 0.566 vs 0.500 for BKT without propagation | 200 held-out simulated students, 9,600 answers |
| RQ1 diagnosis | True weak prerequisite ranked first for 48% of students and in the top 3 for 87% after 6 quizzes (best baseline without the map: 28% top-1); 40% / 84% with a noisy map | 159 held-out simulated students |
| RQ1 map | Showcase course: concept precision/recall 1.00/1.00, prerequisite-edge precision/recall 1.00/1.00, 0 junk concepts | 2 labelled courses (tuned on, see threats) |
| RQ2 detection | "Not backed by the material": F1 0.964 with the LLM judge (precision 0.943, recall 0.985); 0.707 with the deterministic offline judge | 48 answers, 182 labelled sentences |
| RQ2 strict mode | Faithfulness 57.2% -> 95.0% with the LLM judge (all supported sentences kept, 98.5% of unbacked removed); -> 81.2% offline | same set |
| RQ3 retrieval | MRR 0.513 without translation -> 0.769 with the offline translation -> 0.861 with the model translation (Bangla script 0.179 -> 0.691 -> 0.872); English upper bound 0.907 | 52 questions (26 Bangla, 26 Banglish) |
| RQ4 teach-back | Planted misconceptions found: F1 1.000 with the LLM judge (32 of 32, no false alarms; Bangla 3 of 3 - a small subset) vs 0.359 offline (precision 1.000, recall 0.219); missed key points recall 0.676 (offline 0.500); score vs human grade Spearman 0.940 (offline 0.514) | 49 explanations (9 Bangla), 136 labelled sentences, written by the project |
| RQ5 forecast | Newest paper predicted from the older ones: BIO 101 NDCG@5 0.733 (frequency-only 0.658, random 0.387), better than every baseline at k=5 and 10, rolling too; synthetic CSE 4207 mixed (better at k=3, worse than frequency-only at k=5). Papers split into questions exactly (9 of 9, heuristic) | 4 + 5 papers (written for the project) |
| Viva rubric | Weighted kappa vs the human rubric with the LLM: accuracy 0.933, completeness 0.913, terminology 0.769, clarity 0.558; score Spearman 0.930; band (decides the examiner's next move) agrees 84% (offline: kappa 0.67 / 0.57 / 0.60 / 0.59, Spearman 0.714, 62%) | 69 answers (49 explanations + 20 viva pairs), one grader |
| Study (SIMULATED) | Pipeline check only: 40 simulated participants with a planted effect; it was recovered (Hedges' g 0.71, 95% CI [0.12, 1.32]). Real classmates' results replace this after the one-week pilot | 40 simulated |

## RQ1: learner model on an auto-built concept map

**Hypothesis.** Tracing knowledge per *concept* and propagating evidence along
prerequisite edges predicts a student's next answer better than per-item
spaced repetition (SM-2, the scheduler of Anki and of StudyMate's own
flashcards), and a prerequisite-aware diagnosis names the real weak
prerequisite more often than "the concept you missed most".

**Method.** The code under test is the code the app runs
(`apps/learner/bkt.py`): Bayesian Knowledge Tracing per (student, concept) with
literature defaults, fractional observations, and propagation to
prerequisites up to two hops (soft observations, capped and discounted by the
evidence a prerequisite already has). Each student's answers are replayed in
order; every answer of a quiz is predicted before the quiz is submitted.
Baselines: BKT without propagation, BKT with parameters fitted on training
students, the SM-2 recall probability from the app's own scheduler
(`apps.quizzes.scheduling.sm2`, recall = 0.9^(days/interval)), a smoothed
per-concept running average and the global running average.

**Data.**

- *Simulated students* (the main result): 20 courses, each a random
  prerequisite DAG over 12 concepts; 400 students (200 train the fitted
  variants, 200 are evaluated). Each student has one true weak prerequisite:
  it and everything built on it are unknown. 6 quizzes x 8 questions per
  student. A *noisy map* variant drops 20% of the true edges and adds 15%
  spurious ones, as an imperfect extractor would. Seeded: a rerun gives the
  same numbers.
- *The development database's answer log*: 169 answers from 2 (student,
  course) logs, replayed from `MasteryEvent`. A smoke test only (see
  limitations).

**Metrics.** AUC, accuracy at 0.5 and log-loss of next-answer prediction (all
answers, and the first answer on each concept, where only the prior,
propagation or the global rate can help); top-1 / top-3 accuracy of the
root-cause ranking against the student's true weak prerequisite.

**Results: next-answer prediction** (held-out simulated students, true map;
full tables incl. log-loss in [learner-model.md](learner-model.md)).

| Predictor | AUC (all answers, N=9600) | Accuracy | AUC (first answer on a concept, N=3165) |
|---|---:|---:|---:|
| BKT + prerequisite propagation (app) | 0.703 | 0.631 | **0.566** |
| BKT without propagation | 0.705 | 0.630 | 0.500 |
| BKT + propagation, fitted parameters | **0.725** | 0.660 | 0.528 |
| BKT, fitted parameters | 0.721 | 0.660 | 0.500 |
| SM-2 recall probability (per item) | 0.547 | 0.544 | 0.488 |
| Per-concept running average | 0.718 | 0.662 | 0.488 |
| Global running average | 0.503 | 0.546 | 0.488 |

With the noisy map the app's model reaches AUC 0.704 (all answers): the
prediction does not depend on a perfect map.

**Results: root-cause diagnosis** (top-1 / top-3).

| Setting | Students | Root-cause ranking (app) | Same ranking without the map | Lowest mastery among missed | Most-missed concept |
|---|---:|---:|---:|---:|---:|
| True map, after 2 quizzes | 181 | 0.27 / 0.64 | 0.21 / 0.45 | 0.24 / 0.47 | 0.18 / 0.46 |
| True map, after 6 quizzes | 159 | **0.48 / 0.87** | 0.24 / 0.56 | 0.28 / 0.55 | 0.21 / 0.55 |
| Noisy map, after 2 quizzes | 181 | 0.24 / 0.60 | 0.20 / 0.45 | 0.24 / 0.47 | 0.18 / 0.46 |
| Noisy map, after 6 quizzes | 159 | 0.40 / 0.84 | 0.24 / 0.56 | 0.28 / 0.55 | 0.21 / 0.55 |

**Reading.** Concept-level tracing is what beats spaced repetition for
*prediction* (AUC 0.70-0.73 vs 0.55): SM-2 knows nothing about an item before
it is answered, and its interval is a schedule, not a knowledge estimate.
Propagation adds little once a concept has direct evidence (0.703 vs 0.705,
by design) but is the only signal on a concept's first answer (0.566 vs
0.500). The map's real value is *diagnosis*: after six quizzes it names the
true weak prerequisite first almost twice as often as the best baseline
(48% vs 28%), and still 40% with a fifth of its edges wrong.

**Supporting check: concept-map quality without a model.** A free-tier model
can be rate-limited or out of quota, and the app must also work offline, so the
deterministic extractor
(`apps/learner/extraction.py`) has to build a usable map alone. A hand-labelled
gold set (`apps/learner/showcase/gold.py`: required, acceptable and junk
concepts, prerequisite pairs the material states) is scored by
`manage.py check_concept_extraction` and held to thresholds by
`apps/learner/tests/test_extraction_quality.py`:

| Course | Concepts | Concept precision | Concept recall | Junk concepts | Edges | Edge precision | Edge recall |
|---|---:|---:|---:|---:|---:|---:|---:|
| BIO 101 showcase (5 documents) | 30 | 1.00 | 1.00 | 0 | 31 | 1.00 | 1.00 |
| CSE 111 style proposal (+2 junk uploads) | 11 | 1.00 | 1.00 | 0 | 1 | - | - |

These two sets were used while the extractor was being improved, so they show
the extractor meets its specification on them, not how it generalises to
unseen material (see threats to validity).

## RQ2: self-checking tutor

**Hypothesis.** Checking each sentence of an answer against the retrieved
material flags most unsupported and contradicted claims, and strict mode
(regenerate or drop flagged sentences) raises the share of an answer that the
material backs.

**Method.** The tutor splits an answer into sentences, finds candidate
evidence sentences in the retrieved chunks (BM25 + embedding similarity), and
judges each claim: an LLM judge in one batched structured call, with a
deterministic fallback (lexical and key-term coverage, number and negation
consistency). For the evaluation each answer is judged against the pages of
its source document, so retrieval errors do not enter the numbers. The
positive class is a sentence the material does not back (unsupported or
contradicted); a partly supported sentence is a negative, because strict mode
keeps it.

**Data.** `evaluation/verification_set.json`: 48 tutor-style answers with 182
labelled sentences (100 supported, 15 partial, 41 unsupported, 26
contradicted) over the 4 documents of `evaluation/corpus`; 4 answers are in
Bangla over English material and 4 answer questions the material does not
cover.

**Metrics.** Precision, recall and F1 of "not backed"; 4-class verdict
accuracy; faithfulness (the supported share of an answer's sentences by
their gold labels, a partly supported sentence counting 0.5, averaged over
answers) of the answers as written and of what strict mode keeps.

**Results** (from [tutor-verification.md](tutor-verification.md)).

| Judge | Precision | Recall | F1 | Verdict accuracy (4 classes) | Unsupported flagged | Contradicted flagged | Supported wrongly flagged |
|---|---:|---:|---:|---:|---:|---:|---:|
| Deterministic (lexical) fallback | 0.712 | 0.701 | 0.707 | 69.2% | 87.8% | 42.3% | 15.0% |
| LLM judge (Gemini Flash-Lite) | **0.943** | **0.985** | **0.964** | **96.7%** | 100.0% | 96.2% | 0.0% |

| Judge used by strict mode | Faithfulness without | Faithfulness with | Supported kept | Unbacked removed | Answers emptied |
|---|---:|---:|---:|---:|---:|
| Deterministic (lexical) fallback | 57.2% | 81.2% | 85.0% | 70.1% | 4 of 48 |
| LLM judge (Gemini Flash-Lite) | 57.2% | **95.0%** | 100.0% | 98.5% | 4 of 48 |

All 182 sentences were judged by the model (Gemini Flash-Lite,
`gemini-flash-lite-latest`, free tier); its verdicts are cached in
`evaluation/llm_judge_verdicts.json`, so rerunning the command reproduces the
table without calling a model. On the 4 Bangla answers over English material
the LLM judge reached F1 1.000 (the deterministic judge 0.000).

Faithfulness of *real* tutor answers (the model answers 6 in-scope questions
of `evaluation/question_set.json`, then the judge scores them): 6 of 6
answered with every sentence judged supported (grounding 100%), so strict mode
changed nothing. The deterministic judge scores the same answers 48.1%: the
model paraphrases the material, and word overlap cannot see that a
paraphrase is backed. Six answers show the behaviour; they are not a rate,
and the same model family wrote and judged them (see threats).

**Reading.** With the model as judge the sentence check finds 98.5% of the
unbacked sentences (every invented claim and 96% of the contradictions) and
never flagged a supported sentence; strict mode then raises faithfulness from
57% to 95% while keeping every supported sentence. Without any model the
sentence check catches 88% of invented
claims and 70% of all unbacked sentences, at the price of flagging 15% of
supported ones; strict mode lifts faithfulness by 24 points. Its blind spot
is the contradiction that reuses the material's own words (a swapped term, a
wrong number written as a word): only 42% are caught, which is what the LLM
judge is for. On Bangla answers over English material the lexical judge finds
nothing (F1 0.000 on the 4 Bangla answers): cross-language checking needs the
model; without it those sentences get no verdict (reason `cross_language`), so
the tutor leaves them out of the sentence check instead of flagging them as
"Not in your material".

## RQ3: Bangla-English study

**Hypothesis.** Translating a Bangla or Banglish question into English before
retrieval (and fusing the original and translated queries) finds the English
page that answers it far more often than searching with the question as typed.

**Method.** The question's language is detected (Bengali script, Banglish =
Latin script with Bangla function words, English). The query is translated by
the LLM (cached) or by the fallback (a Bangla/Banglish academic word list plus
the course glossary and the material's own vocabulary), then the tutor's
hybrid search (dense + BM25, reciprocal-rank fusion, top 10) runs with the
translated query, or with original + translated queries fused.

**Data.** `evaluation/crosslingual_set.json`: 52 questions (26 Bangla script,
26 Banglish) written by the developers, each paired with an English question
of `evaluation/question_set.json` over `evaluation/corpus` (4 documents, 34
chunks). Gold = the chunks of the source document holding at least half of
the reference passage. Every number is the mean over 3 fresh index builds
(the MRR of a strategy varied by at most 0.009 between builds).

**Metrics.** hit@1, hit@5 and MRR; language-detection accuracy; answer
language correctness of live answers.

**Results** (from [crosslingual.md](crosslingual.md); hit@1 / hit@5 / MRR).

| Strategy | All 52 | Bangla script (26) | Banglish (26) |
|---|---:|---:|---:|
| English original (upper bound) | 84.6% / 100.0% / 0.907 | 84.6% / 100.0% / 0.907 | 84.6% / 100.0% / 0.907 |
| No translation | 40.4% / 64.1% / 0.513 | 7.7% / 28.2% / 0.179 | 73.1% / 100.0% / 0.847 |
| Fallback translation (offline) | 63.5% / 94.2% / 0.769 | 53.8% / 88.5% / 0.691 | 73.1% / 100.0% / 0.847 |
| Fallback translation + fusion | 59.6% / 94.2% / 0.744 | 46.2% / 88.5% / 0.641 | 73.1% / 100.0% / 0.847 |
| LLM translation | **75.0% / 98.1% / 0.861** | **76.9% / 96.2% / 0.872** | 73.1% / 100.0% / 0.849 |
| LLM translation + fusion | 75.0% / 100.0% / 0.861 | 76.9% / 100.0% / 0.875 | 73.1% / 100.0% / 0.846 |

Model translations: Gemini Flash-Lite (`gemini-flash-lite-latest`, free tier),
52 of 52 questions, cached in `evaluation/crosslingual_translations.json`.

Language detection was correct for 100% of the 52 questions. Answer language
of live tutor answers: 4 of 4 Bangla/Banglish questions were answered in
Bangla (Bengali-script share 0.99-1.00 outside brackets), all 4 kept their
citation markers and gave the English technical terms in brackets (Gemini
Flash-Lite; answers cached in `evaluation/crosslingual_answers.json`). Four
answers show the behaviour, they do not measure a rate.

**Reading.** A Bangla-script question finds almost nothing in English
material as typed (hit@5 29.5%); the fallback translation alone brings it to
88.5% hit@5 and MRR 0.689, three quarters of the way to the English upper
bound. The model translation closes most of the remaining gap: Bangla-script
MRR 0.872, within 0.035 of asking in English (0.907), and hit@5 96-100%.
Banglish questions already contain the English technical terms
("calvin cycle", "chlorophyll"), so they retrieve well without translation and
the translation neither helps nor hurts them. Fusing original and translated
queries was *worse* than translation alone with the fallback (0.744 vs
0.769), because the untranslated Bangla query only adds noise when the
embedder is lexical; with model translations fusion changes MRR by at most
0.003 but lifts hit@5 to 100% (the original query brings the one question the
translation had left outside the top 5 back into it).

## Threats to validity

**Internal validity.**

- *Simulation encodes the model's assumption.* RQ1's students cannot learn a
  concept before its prerequisites and have exactly one weak prerequisite -
  the very structure the learner model assumes. The simulator shows the
  method recovers that structure when it exists; it does not show real
  students behave that way.
- *Developer-written evaluation sets.* The labelled tutor answers (RQ2), the
  Bangla/Banglish questions (RQ3) and the concept gold sets were written by the
  project team. The planted errors follow our idea of a tutor's mistakes, and
  the questions our idea of student phrasing. All were written before the
  measured runs; the one change made after a first run (RQ3 stop words) is
  reported in crosslingual.md with the numbers before and after.
- *Tuned-on gold sets.* The concept-extraction check was used during
  development to fix junk concepts, so its 1.00 scores are a regression test,
  not a generalisation estimate.
- *Hand-set parameters.* Propagation strengths, the 0.7 mastery threshold, the
  deterministic judge's thresholds and the fallback lexicon were set by hand,
  not fitted on held-out data.

**External validity.**

- *Small, single-subject material.* RQ2 and RQ3 use a 4-document corpus about
  information retrieval, Bayes and assessment (34 chunks); RQ1's database log is
  169 answers from 2 logs. None of this is a classroom sample.
- *Models vary.* The LLM rows were produced with Gemini Flash-Lite (free
  tier) and depend on the configured model (Gemini Flash or Pro, or an
  OpenRouter free model); the
  model that served each response is recorded in the caches, and a different
  model can give different numbers.
- *Local embeddings.* All retrieval ran with the local hashed bag-of-words
  embedder, which makes dense retrieval lexical too; a multilingual embedding
  model would narrow the Bangla gap on its own.

**Construct validity.**

- Next-answer AUC measures prediction, not learning gain; no study measured
  whether students who follow the root-cause card learn more.
- Faithfulness is judged against gold labels in the labelled set, but for
  live answers it is judged by the same model that wrote them (Gemini
  Flash-Lite answered and judged), which can favour its own paraphrases and
  favours strict mode; the deterministic score (48.1% on the 6 live answers,
  100% by the LLM judge) is reported next to it as a second opinion, and the
  labelled-set numbers, where gold labels decide, are the ones to cite.
- *The offline judge on model answers.* The deterministic judge was tuned on
  sentences that reuse the material's words. On paraphrased model answers it
  under-credits support (48.1% vs 100%), so when the LLM judge is unavailable
  for a model-written answer its verdicts are a weak signal; in offline mode
  the answers themselves are extractive and the deterministic judge fits.

## Limitations

- No user study: no measurement with real students of learning outcomes,
  trust in the verdict chips, or usefulness of the Bangla answers.
- The deterministic judge cannot check Bangla answers over English material;
  without a model those sentences are shown as "could not be checked".
- Reverse direction not covered: a Banglish/English question about a term
  written only in Bengali script in the material is not found (e.g.
  "glycolysis" vs "গ্লাইকোলাইসিস").
- Concept extraction without a model is conservative: on the CSE 111-style
  material it finds 11 clean concepts but only 1 prerequisite edge, so the
  map and the diagnosis are thinner there than on the showcase course.

## How to reproduce

All commands run from the project root with the project's virtualenv. The
fallback runs need no API key and no network; set `AI_PROVIDER=local` to be
sure no model quota is spent.

```bash
# RQ1: simulator (seeded, ~4 s) + the database's answer log
AI_PROVIDER=local .venv/bin/python manage.py evaluate_learner_model --report docs/evaluation/learner-model.md
#   simulator only:  ... evaluate_learner_model --no-db
#   (the database part replays MasteryEvent; fill it for old history with: manage.py backfill_mastery)

# RQ1 support: concept-map quality of the deterministic extractor
AI_PROVIDER=local .venv/bin/python manage.py check_concept_extraction

# RQ2: sentence check, deterministic judge only
AI_PROVIDER=local .venv/bin/python manage.py evaluate_verification --llm off --report docs/evaluation/tutor-verification.md
#   with the LLM judge (spends quota; verdicts cached in evaluation/llm_judge_verdicts.json):
.venv/bin/python manage.py evaluate_verification --llm on --report docs/evaluation/tutor-verification.md
#   plus real tutor answers:  --live-answers 10

# RQ3: cross-lingual retrieval, fallback strategies
AI_PROVIDER=local .venv/bin/python manage.py evaluate_crosslingual --llm off --report docs/evaluation/crosslingual.md
#   with model translations (resumable: --max-calls N, --pause S; cached in evaluation/crosslingual_translations.json):
.venv/bin/python manage.py evaluate_crosslingual --report docs/evaluation/crosslingual.md
#   plus answer language of live answers (cached in evaluation/crosslingual_answers.json):  --live-answers 4

# The tests that hold the components to their behaviour (SQLite, no model)
USE_MYSQL=0 .venv/bin/python manage.py test apps.learner apps.ai_engine apps.api --noinput
# The three demo moments end to end (built bundle on the e2e server, see docs/qa/README.md)
cd frontend && npx playwright test e2e/contribution.spec.js
```

The earlier pipeline evaluation (grounded RAG vs a plain model, chunk size,
top-k and refusal-threshold sweeps) is in [`evaluation/README.md`](../../evaluation/README.md)
and [`evaluation/sample-report.md`](../../evaluation/sample-report.md).
