# StudyMate AI — evaluation report

Provider: **local fallback** (extractive fallback)

## The material

- Source: `C:\Tasin\Versity\8th semester\SDP\StudyMate\evaluation\corpus`
- Documents: Assessment Design, Bayes Theorem and Naive Bayes, Information Retrieval, RAG Fundamentals
- Pages: 8, characters: 13135

## The question set

- Questions: 50 (40 in scope, 10 out of scope)
- In-scope questions whose reference passage was found in the material: 40

## Configuration

- chunk_size: 900
- chunk_overlap: 150
- top_k: 6
- refusal_threshold: 0.15
- correctness_threshold: 60% of the key points
- judge: auto
- sweep_mode: the answers were generated at every point of the sweep

## Results

| Metric | RAG |
|---|---|
| Answer correctness (in scope) | 82% |
| Answered but incomplete (in scope) | 18% |
| Retrieval hit rate | 98% |
| Refusal accuracy (out of scope) | 80% |
| False refusal rate (in scope) | 0% |
| Groundedness | 89% |
| Mean response time | 2 ms |
| Median response time | 2 ms |

The plain LLM baseline was not run: the local fallback provider quotes the retrieved passages and cannot answer without them, so a closed-book baseline is not possible.

## Where the pipeline fell short

### The in-scope questions that were not answered correctly (7)

| Question | Status | Similarity | Key points covered |
|---|---|---|---|
| How does the system keep one student from retrieving another student's notes? | grounded | 0.86 | 33% |
| What limitations does RAG still have? | grounded | 0.33 | 0% |
| State Bayes' theorem and name its four terms. | grounded | 0.33 | 0% |
| When does naive Bayes work well, and which two variants are used for text? | grounded | 0.38 | 0% |
| What does tokenisation and stemming do before the text is indexed, and what is the trade-off? | grounded | 0.57 | 33% |
| What does TF-IDF stand for, and what does it reward? | grounded | 0.33 | 0% |
| What makes a distractor a good one? | grounded | 0.75 | 33% |

### The out-of-scope questions that were answered (2)

| Question | Similarity |
|---|---|
| What is the weather going to be like in Dhaka this week? | 0.20 |
| What is the difference between TCP and UDP at the packet level? | 0.33 |

## The refusal threshold

| Threshold | Answered | Correct | Accuracy | False refusals | Refused (out of scope) | Balanced |
|---|---|---|---|---|---|---|
| 0.00 | 40 | 33 | 82% | 0 | 8 | 81% |
| 0.10 | 40 | 33 | 82% | 0 | 8 | 81% |
| 0.20 | 40 | 33 | 82% | 0 | 8 | 81% |
| 0.30 | 40 | 33 | 82% | 0 | 9 | 86% |
| 0.40 **<-** | 36 | 33 | 82% | 4 | 10 | 91% |
| 0.50 | 35 | 32 | 80% | 5 | 10 | 90% |
| 0.60 | 30 | 28 | 70% | 10 | 10 | 85% |
| 0.70 | 22 | 20 | 50% | 18 | 10 | 75% |
| 0.80 | 13 | 12 | 30% | 27 | 10 | 65% |
| 0.90 | 5 | 5 | 12% | 35 | 10 | 56% |

The best balance between answering and refusing is at a threshold of **0.40** (82% correct, 100% of the out-of-scope questions refused).

## The sweep over the chunk size

| chunk size | questions | in scope | retrieval hits | retrieval hit rate | mean top similarity | mean latency ms | correct | accuracy |
|---|---|---|---|---|---|---|---|---|---|
| 300 | 50 | 40 | 34 | 85% | 0.573 | 1.3 | 30 | 75% |
| 600 | 50 | 40 | 39 | 98% | 0.618 | 1.9 | 33 | 82% |
| 900 | 50 | 40 | 39 | 98% | 0.637 | 2.1 | 33 | 82% |
| 1200 | 50 | 40 | 40 | 100% | 0.647 | 2.5 | 33 | 82% |

## The sweep over the top k

| top k | questions | in scope | retrieval hits | retrieval hit rate | mean top similarity | mean latency ms | correct | accuracy |
|---|---|---|---|---|---|---|---|---|---|
| 1 | 50 | 40 | 27 | 68% | 0.586 | 1.1 | 23 | 57% |
| 3 | 50 | 40 | 37 | 92% | 0.633 | 1.7 | 32 | 80% |
| 6 | 50 | 40 | 39 | 98% | 0.637 | 2.2 | 33 | 82% |
| 10 | 50 | 40 | 40 | 100% | 0.642 | 3.4 | 33 | 82% |

## The quality of the generated questions

- Judge: lexical
- Sampled questions: 50
- Wrong: 0 (error rate 0%)
- Ambiguous: 0

This number has to be read with care: the questions were made by the extractive fallback, which builds every option out of the material, and the correct option is by construction a sentence of the material. A judge that checks the options against the material therefore finds almost nothing wrong. The error rate is only meaningful with a generative provider.

## Limitations

- The correctness rubric counts the key points an answer contains. It measures whether the answer carries the facts of the material, not whether the wording is elegant.
- The run was made with the local fallback provider, which is extractive and not a language model. The numbers describe the retrieval and the refusal behaviour; the comparison with a generative baseline needs a Gemini key.
- The threshold sweep replays the recorded answers. A question the model itself refused stays refused at every threshold, so the sweep is conservative.
- The refusal heuristic reads the words of the answer. The extractive fallback quotes the material, so a passage that talks about refusing is not mistaken for a refusal; the price is that the fallback can only refuse through the similarity threshold, never on its own.
- The number of the questions that were answered but did not carry enough of the key points is reported separately from the correct answers, because the difference between the two is the part of the pipeline that still has to be worked on.
