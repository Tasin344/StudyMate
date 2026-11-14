# Cross-lingual retrieval (RQ3)

Does query translation let a student ask in Bangla or Banglish and still find the right page of English course material?

- Run: 2026-11-13 23:48 +06 with `python manage.py evaluate_crosslingual --report docs/evaluation/crosslingual.md`
- Material: `evaluation/corpus` (4 English documents, 34 chunks).
- Questions: `evaluation/crosslingual_set.json` - 52 questions (26 Bangla script, 26 Banglish), each paired with an English question of `evaluation/question_set.json`; the chunks of its source document that hold at least half of the reference passage are the gold chunks.
- Retrieval: the tutor's hybrid search (dense + BM25, reciprocal-rank fusion), top 10; embeddings: local hashed bag of words.
- Model translations: 0 of 52 questions (no model translation available); cached in `evaluation/crosslingual_translations.json`.
- Language detection on the set: 100.0% correct (Bengali script detected as Bangla/mixed, Latin-script Banglish as Banglish).
- Every number is the mean over 3 fresh index builds (the vector index orders tied candidates differently per build); the MRR of a strategy varied by at most 0.009 between builds.

## Results (all questions)

> The LLM rows need model translations, which were not available for this run (the free model's daily quota was used up). They are filled by running the command again with a model configured: every translation is cached in the repository, so a run stopped by the quota (50 free requests a day for 52 questions) resumes the next day.

| Strategy | n | hit@1 | hit@5 | MRR |
|---|---:|---:|---:|---:|
| English original (upper bound) | 52 | 84.6% | 100.0% | 0.907 |
| No translation | 52 | 40.4% | 64.8% | 0.515 |
| Fallback translation | 52 | 63.5% | 94.2% | 0.768 |
| Fallback translation + fusion | 52 | 59.6% | 94.2% | 0.743 |
| LLM translation | 0 | not run | not run | not run |
| LLM translation + fusion | 0 | not run | not run | not run |

## By question language

### Bangla (Bengali script)

| Strategy | n | hit@1 | hit@5 | MRR |
|---|---:|---:|---:|---:|
| English original (upper bound) | 26 | 84.6% | 100.0% | 0.907 |
| No translation | 26 | 7.7% | 29.5% | 0.182 |
| Fallback translation | 26 | 53.8% | 88.5% | 0.689 |
| Fallback translation + fusion | 26 | 46.2% | 88.5% | 0.638 |
| LLM translation | 0 | not run | not run | not run |
| LLM translation + fusion | 0 | not run | not run | not run |

### Banglish (Latin script)

| Strategy | n | hit@1 | hit@5 | MRR |
|---|---:|---:|---:|---:|
| English original (upper bound) | 26 | 84.6% | 100.0% | 0.907 |
| No translation | 26 | 73.1% | 100.0% | 0.847 |
| Fallback translation | 26 | 73.1% | 100.0% | 0.847 |
| Fallback translation + fusion | 26 | 73.1% | 100.0% | 0.847 |
| LLM translation | 0 | not run | not run | not run |
| LLM translation + fusion | 0 | not run | not run | not run |

## Answer language (live tutor answers)

Not measured in this run: no language model was available (the local fallback quotes the English material and cannot write Bangla). Run with `--live-answers 4` when the free model quota allows; answers are cached in `evaluation/crosslingual_answers.json`.

## Method notes and threats to validity

- The questions were written by the developers (natural student phrasing, Bangla script often mixing English terms as students do) before any retrieval run; the fallback lexicon is a general Bangla/Banglish academic word list. One change was made after the first run: common Bangla verbs (লাগে, পায়, থাকলে, ...) and Banglish function words (kokhon, bhalo, ...) were added to the stop lists, because a short verb had been spelling-matched to an English word ('lage' -> 'large'). First run: fallback MRR 0.769, fusion 0.745; this run's numbers are above. A stricter loanword rule (five letters or more) was tried and reverted: it lost short loanwords such as 'naive' and 'search' (MRR 0.736).
- The material is the project's evaluation corpus (RAG, information retrieval, Bayes, assessment), not the showcase biology slides; a different subject needs its own vocabulary, which the fallback takes from the course glossary and the material itself.
- With the local embedder the dense retrieval is lexical too, so 'no translation' can only match English words inside a Bangla question; a multilingual embedding model would narrow the gap.
- Model translations depend on the free model that served them (named in the cache).

Reproduce: `python manage.py evaluate_crosslingual --report docs/evaluation/crosslingual.md`
