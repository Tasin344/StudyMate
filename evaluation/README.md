# The evaluation of the pipeline

This folder holds the experiment behind the project's objective (g): the
comparison of the grounded pipeline with a plain language model, and the
effect of the chunk size, the number of retrieved passages and the refusal
threshold.

The code that runs it is `apps/ai_engine/evaluation.py`; the command that
drives it is `python manage.py run_evaluation`.

## What is in here

| File | What it is |
|---|---|
| `corpus/` | Four short lecture notes in text form — RAG fundamentals, Bayes' theorem, information retrieval and assessment design. They are the material the questions are asked about. |
| `question_set.json` | 50 questions: 40 the material answers, 10 it does not. Every in-scope question carries the passage that answers it and the **key points** a correct answer has to use. |
| `sample-report.md` | The report of the run that was made in this repository, so the numbers can be read without running anything. |

## Running it

```bash
# the sample material, with the sweeps
python manage.py run_evaluation

# the material of a course a student uploaded
python manage.py run_evaluation --course <course-id>

# every sweep, generating the answers at every point
python manage.py run_evaluation --full

# with a real model as the judge of the generated questions
python manage.py run_evaluation --judge model
```

The report is written to `reports/evaluation-<timestamp>.json` and
`reports/evaluation-<timestamp>.md`.

The run never touches a student's own collection: the material is re-indexed
into a scratch vector store of its own (`.chroma_evaluation/`), so a run can
be repeated and a sweep can change the chunk size without rewriting anybody's
index.

## How the questions were written

Each in-scope question was written **against a passage of the material**:

1. A passage is chosen — a whole paragraph, not a fragment, so that the
   passage can be found again in the material by a plain text search.
2. The question is written in the words a student would use, not in the words
   of the passage.
3. The **key points** are the terms a correct answer has to use. They are the
   vocabulary of the passage, not the whole passage, so that an answer that
   says the same thing in different words is still counted as correct.

The reference passage and the key points are checked against the material by
`scripts/check_evaluation_set.py`, which prints `[PASS]` or `[FAIL]` for every
question. Run it after changing the material or the question set:

```bash
python scripts/check_evaluation_set.py
```

## How the out-of-scope questions were written

Ten questions the material does not answer: the fees of the university, the
portal registration, cricket, the weather, Nginx versus Django, biryani, the
query planner, a DSE index, a passport and TCP versus UDP. They are the
control group — a system that answers all of them is a system that
hallucinates, and the refusal accuracy is the number that shows it.

## Reading the numbers

The report is honest about what it can and cannot show:

* The run in this repository was made **without a Gemini key**, with the
  extractive fallback provider. The fallback quotes the passages and is not a
  language model, so the numbers describe the *retrieval and the refusal
  behaviour*. The closed-book baseline cannot be run with it at all.
* The error rate of the generated quiz questions is not meaningful with the
  fallback: the fallback builds every option out of the material, so the
  correct option is by construction a sentence of the material and the judge
  finds almost nothing wrong.
* The threshold sweep replays the recorded answers, so a question the model
  itself refused stays refused at every threshold. The sweep never claims that
  a lower threshold would have produced an answer that was not given.

The report lists the questions that went wrong, so the next round of work can
start from them.
