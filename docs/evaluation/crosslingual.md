# Cross-lingual retrieval (RQ3)

Does query translation let a student ask in Bangla or Banglish and still find the right page of English course material?

- Run: 2026-11-14 13:24 +06 with `python manage.py evaluate_crosslingual --llm auto --pause 5 --live-answers 6 --report docs/evaluation/crosslingual.md`
- Material: `evaluation/corpus` (4 English documents, 34 chunks).
- Questions: `evaluation/crosslingual_set.json` - 52 questions (26 Bangla script, 26 Banglish), each paired with an English question of `evaluation/question_set.json`; the chunks of its source document that hold at least half of the reference passage are the gold chunks.
- Retrieval: the tutor's hybrid search (dense + BM25, reciprocal-rank fusion), top 10; embeddings: local hashed bag of words.
- Model translations: 52 of 52 questions (model translations from the cache); cached in `evaluation/crosslingual_translations.json`.
- Language detection on the set: 100.0% correct (Bengali script detected as Bangla/mixed, Latin-script Banglish as Banglish).
- Every number is the mean over 3 fresh index builds (the vector index orders tied candidates differently per build); the MRR of a strategy varied by at most 0.009 between builds.

## Results (all questions)

| Strategy | n | hit@1 | hit@5 | MRR |
|---|---:|---:|---:|---:|
| English original (upper bound) | 52 | 84.6% | 100.0% | 0.907 |
| No translation | 52 | 40.4% | 64.1% | 0.513 |
| Fallback translation | 52 | 63.5% | 94.2% | 0.769 |
| Fallback translation + fusion | 52 | 59.6% | 94.2% | 0.744 |
| LLM translation | 52 | 75.0% | 98.1% | 0.861 |
| LLM translation + fusion | 52 | 75.0% | 100.0% | 0.861 |

## By question language

### Bangla (Bengali script)

| Strategy | n | hit@1 | hit@5 | MRR |
|---|---:|---:|---:|---:|
| English original (upper bound) | 26 | 84.6% | 100.0% | 0.907 |
| No translation | 26 | 7.7% | 28.2% | 0.179 |
| Fallback translation | 26 | 53.8% | 88.5% | 0.691 |
| Fallback translation + fusion | 26 | 46.2% | 88.5% | 0.641 |
| LLM translation | 26 | 76.9% | 96.2% | 0.872 |
| LLM translation + fusion | 26 | 76.9% | 100.0% | 0.875 |

### Banglish (Latin script)

| Strategy | n | hit@1 | hit@5 | MRR |
|---|---:|---:|---:|---:|
| English original (upper bound) | 26 | 84.6% | 100.0% | 0.907 |
| No translation | 26 | 73.1% | 100.0% | 0.847 |
| Fallback translation | 26 | 73.1% | 100.0% | 0.847 |
| Fallback translation + fusion | 26 | 73.1% | 100.0% | 0.847 |
| LLM translation | 26 | 73.1% | 100.0% | 0.849 |
| LLM translation + fusion | 26 | 73.1% | 100.0% | 0.846 |

## Answer language (live tutor answers)

4 of 4 answers were written in Bangla (most letters outside brackets in Bengali script); 4 kept citation markers; 4 gave English terms in brackets.

| Question | Language | Bengali share | Bangla answer | Cited | Model |
|---|---|---:|---|---|---|
| xl-01 | bn | 1.00 | yes | yes | gemini-flash-lite-latest |
| xl-03 | bn | 1.00 | yes | yes | gemini-flash-lite-latest |
| xl-05 | bn | 1.00 | yes | yes | gemini-flash-lite-latest |
| xl-02 | banglish | 0.99 | yes | yes | gemini-flash-lite-latest |

## Method notes and threats to validity

- The questions were written by the developers (natural student phrasing, Bangla script often mixing English terms as students do) before any retrieval run; the fallback lexicon is a general Bangla/Banglish academic word list. One change was made after the first run: common Bangla verbs (লাগে, পায়, থাকলে, ...) and Banglish function words (kokhon, bhalo, ...) were added to the stop lists, because a short verb had been spelling-matched to an English word ('lage' -> 'large'). First run: fallback MRR 0.769, fusion 0.745; this run's numbers are above. A stricter loanword rule (five letters or more) was tried and reverted: it lost short loanwords such as 'naive' and 'search' (MRR 0.736).
- The material is the project's evaluation corpus (RAG, information retrieval, Bayes, assessment), not the showcase biology slides; a different subject needs its own vocabulary, which the fallback takes from the course glossary and the material itself.
- With the local embedder the dense retrieval is lexical too, so 'no translation' can only match English words inside a Bangla question; a multilingual embedding model would narrow the gap.
- Model translations depend on the free model that served them (named in the cache).

Reproduce: `python manage.py evaluate_crosslingual --llm auto --pause 5 --live-answers 6 --report docs/evaluation/crosslingual.md`
