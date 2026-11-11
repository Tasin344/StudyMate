# StudyMate AI — competitive gap analysis

**Scope.** StudyMate AI (CSE 400 SDP, BUBT) against Google NotebookLM (rebranded *Gemini Notebook*, 16 July 2026), the 2026 open-source AI-study/RAG-tutoring cohort (OpenTutor, studyield, TutorAI, studylife-ai, ASKMYNOTES), ChatGPT Study Mode, and the production-RAG and retrieval literature.

**What this document is.** An engineering gap analysis, written from the code as it stands on 22 October 2026. Every claim about StudyMate below is traceable to a file in this repository; every claim about a competitor is either a feature of a shipped product or a number from a cited third party, attributed in the sentence. Where a number in this document is a design *target* rather than a measurement, it says so.

**What this document is not.** It is not a marketing comparison and it does not propose replacing the stack. StudyMate's course-scoped, per-student, file-based design is a deliberate choice, and several things competitors have are not gaps for this product (Section 4). The gaps listed here are the ones where a *university student preparing for an exam* would get a materially worse result from StudyMate than from the alternative.

---

## 1. What StudyMate is today

### 1.1 The inventory

Read from the code, not the README alone.

| Area | What exists | Where |
|---|---|---|
| Stack | Django 5/6 + DRF, Bootstrap 5, vanilla JS, Celery + Redis, MySQL (SQLite fallback), ChromaDB (persistent, cosine), Gemini `gemini-2.0-flash` + `text-embedding-004` | `requirements.txt`, `studymate/settings.py` |
| Accounts | Custom user, `student`/`admin` roles, hashed + expiring + per-session revocable API tokens, signed password-reset and e-mail-verification links | `apps/accounts/`, `apps/api/models.py` |
| Courses | Owner-scoped `Course`, `UNIQUE(owner, code)`, session-backed course switcher with `url_has_allowed_host_and_scheme` on the redirect | `apps/courses/`, `apps/core/navigation.py` |
| Ingestion | PDF (page), DOCX (logical page), PPTX (slide + speaker notes), TXT (block); extension + magic-byte + ZIP-part validation; Celery task with retry/backoff | `apps/ai_engine/extractors.py`, `apps/documents/validators.py`, `apps/documents/tasks.py` |
| Chunking | 900-char target, 150-char overlap, **within a page only**; every chunk is an exact slice so `char_start`/`char_end` are real offsets | `apps/ai_engine/chunking.py` |
| Storage | Chunk text + page metadata in MySQL; embeddings in ChromaDB tagged `user_id`, `course_id`, `document_id`, `page_number`, `page_label`, `chunk_index`, `file_type` | `apps/documents/services.py`, `apps/ai_engine/vector_store.py` |
| Vector store safety | Cross-process file lock on every ChromaDB call; a generation marker (`.studymate.chroma.generation`) that drops the cached client when another process wrote; `hnsw:sync_threshold=25` / `hnsw:batch_size=25` at collection creation; `vector_status` and `reindex_vectors --drop` for repair | `apps/ai_engine/chroma_lock.py`, `apps/ai_engine/vector_store.py`, `apps/documents/management/commands/` |
| Retrieval | **One** dense cosine search, always filtered by `user_id`, optionally `course_id` and `document_ids`; `top_k=6`; similarity = `1 - cosine_distance` | `apps/ai_engine/vector_store.py:329` (`VectorStore.query`) |
| Refusal | `RAG_SIMILARITY_THRESHOLD` (0.55 with Gemini, 0.15 with the fallback) on the **top dense cosine similarity**; below it the tutor refuses; the model may also emit `NOT_FOUND_IN_MATERIAL`, and a 13-phrase lexical backstop catches unmarked refusals | `apps/ai_engine/rag.py` (`RAGService.threshold`, `_looks_like_refusal`) |
| Grounding | Nonced material delimiters, delimiter scrubbing of every untrusted string, regex redaction of injection patterns, citations as `[1]`/`[2]` mapped to passages, `Citation` rows with document, page, snippet and similarity | `apps/ai_engine/prompts.py`, `apps/chat/models.py:110` |
| Generation | Summary (section-by-section), MCQ quiz, flashcards, viva (with follow-up probes), glossary, written-answer evaluation, weak-topic practice quiz — all Pydantic-validated JSON with a corrective retry | `apps/ai_engine/generation.py`, `apps/ai_engine/schemas.py` |
| Quizzes | MCQ only: `options` JSON + `correct_index` + `explanation` + `topic`; server-enforced time limit (409 `time_limit_exceeded`), stored attempts, `incorrect_topics` | `apps/quizzes/models/quiz.py` |
| Flashcards | Generated decks only; review graded **binary** (`was_correct`); interval ladder `INTERVALS = (1, 2, 4, 8, 16, 32)`; `ease_factor` written but never read; a miss resets `repetitions` to 0 | `apps/quizzes/models/flashcard.py` |
| Dashboard | Activity series, quiz score series, weak topics, per-topic mastery, headline summary | `apps/dashboard/analytics.py` |
| Search | `/api/search/material/` (semantic, over chunks) and `/api/search/workspace/` (courses, material, notes, chats, quizzes, sources) behind a Ctrl-K palette | `apps/api/views_dashboard.py`, `static/js/shell.js` |
| Notes / exports | Bookmark answers and artefacts; export material, quizzes and notes to PDF (reportlab) and DOCX | `apps/ai_engine/models.py`, `apps/exports/builders.py` |
| Operations | `/health/` (database, cache, vector store, AI provider, optional deep vector count); request id; JSON logs; Sentry; admin console at `/admin-panel/` with headline trends, pipeline state, refusal rate, busiest courses/students | `apps/core/views.py`, `apps/core/middleware.py`, `apps/dashboard/admin_console.py` |
| Evaluation | 50-question set (40 in-scope, 10 out-of-scope), deterministic key-point rubric, closed-book baseline, sweeps over chunk size / top-k / refusal threshold, lexical and model judges for generated quiz questions | `apps/ai_engine/evaluation.py`, `evaluation/question_set.json` |
| CI | Django suite, three JS suites, `verify_diagnostics.py`, `check_admin_console.py`, `check_evaluation_set.py`, ruff (non-blocking), Docker build | `.github/workflows/ci.yml` |
| Offline path | A local extractive provider: hashed bag-of-words embeddings, overlap-coefficient scoring, quoted-back answers. Deterministic, no key needed | `apps/ai_engine/dev_provider.py` |

### 1.2 The measured numbers, as they actually stand

From `evaluation/sample-report.md`, the run committed to the repository:

| Metric | Value | Provider |
|---|---|---|
| Answer correctness (in scope) | 82 % | local fallback (extractive) |
| Answered but incomplete (in scope) | 18 % | local fallback |
| Retrieval hit rate | 98 % | local fallback |
| Refusal accuracy (out of scope) | 80 % | local fallback |
| False refusal rate (in scope) | 0 % | local fallback |
| Groundedness | 89 % | local fallback |
| Mean / median response time | 2 ms / 2 ms | local fallback |

Three caveats the report itself makes and this document repeats: the provider was the local extractive fallback, not Gemini, so the closed-book baseline **could not be run at all** ("the local fallback provider quotes the retrieved passages and cannot answer without them"); the quiz-quality judge is meaningless under the fallback, because the fallback builds every option out of the material and the correct option is by construction a sentence of the material; and the threshold sweep replays recorded answers, so it is conservative by construction.

What this means for the gap analysis: **the project's headline claim — that grounding is worth more than a plain LLM — is currently asserted from a pipeline that cannot produce a plain LLM answer.** The harness is good. The evidence is not there yet. That is the first P0.

### 1.3 The honest weaknesses, in one place

1. **Dense-only retrieval.** One cosine search over one embedding model. No lexical retrieval, no fusion, no reranking. This is the single largest structural difference from every peer listed in Section 2.
2. **Every question is answered in isolation.** `apps/api/views_chat.py:117` calls `service.answer_question(question, ...)` with the current question only. `ChatSession.messages` is written but never read back into a prompt — the AI engine does not reference `messages`, `history` or `session` at all. A follow-up question ("and how is that different from BM25?") retrieves on its own stripped-down text and will usually fall under the threshold and refuse.
3. **The refusal threshold is global and untuned per material.** 0.55 is one number for every course, every document and every student. The sweep says 0.40 balances best on the evaluation corpus, and the shipped default is 0.55 — the two disagree, and the shipped value is the more conservative one.
4. **The evaluation is not enforced.** `run_evaluation` is a management command someone runs by hand. CI runs the *test suite* and a *static check* of the question set (`scripts/check_evaluation_set.py`) but never the evaluation itself, so the 82 % can drift to 60 % without a single build going red.
5. **Token accounting is structurally dead.** `Message.prompt_tokens` and `Message.response_tokens` exist as columns and are exposed in `apps/api/serializers.py:311`, but `GeminiClient.generate()` returns a bare `str` and drops `response.usage_metadata`; `RAGService.answer_question()` never assigns the fields on `TutorAnswer`; `views_chat.ask` never copies them onto the `Message`. Both columns are therefore permanently 0. Cost per query is unmeasurable today.
6. **The spaced-repetition scheduler is a fixed ladder with a decorative ease factor.** `Flashcard.ease_factor` is written on every review and read nowhere; the interval comes only from `INTERVALS[repetitions - 1]`. The grade is binary, so "hard" and "easy" are indistinguishable. A card that is missed resets to repetition 0 and is due again the same day, forever, until it is answered right — there is no half-remembered state.
7. **No streaming.** `gunicorn.conf.py:62` comments that "the tutor answers with a long, streamed response", but there is no `StreamingHttpResponse` anywhere in the repository. The answer is one blocking `generate()` call. The comment is stale and should be corrected, whether or not streaming is built.
8. **Question types are MCQ-only, and questions are not editable.** NotebookLM offers short answer, MCQ, multi-select and fill-in-the-blank, all editable. StudyMate offers MCQ, generated and immutable.
9. **The Gemini path is untested against the real service.** This machine has no key, so the code path that calls Gemini is covered by stubs.
10. **No OCR.** Scanned lecture notes and photographed handouts are silently unsearchable — the extractor reads selectable text only. For a Bangladeshi student whose material is often a scan, this is a hard ceiling on what the tutor can do.

### 1.4 The three things StudyMate already does better than the competitors

These are not gaps and this document does not propose changing them, but a gap analysis that only lists deficits is not useful either.

- **The refusal gate uses a real relevance score.** `top_similarity` is a raw cosine similarity from a real embedding model, so thresholding it is meaningful. Several open-source peers threshold a *fusion* score, which is not a relevance score at all (see the RRF warning in Section 3.1). StudyMate gets this right by accident and must not lose it.
- **Per-user and per-course isolation is enforced at the retrieval layer, not in the application.** The `user_id` filter is mandatory in `VectorStore.query` and is applied *before* any caller-supplied `where` clause, so a guessed id returns nothing. The isolation is tested (`apps/core/tests.py`, `apps/ai_engine/tests_retrieval.py`).
- **The offline path is deterministic.** The extractive fallback makes the entire pipeline — including evaluation — runnable with no key and no network. That is unusual and it is the thing that makes a CI evaluation gate possible at all (Section 3.4).

---

## 2. The comparison table

| Capability | StudyMate | NotebookLM / Gemini Notebook | Open-source peers | Priority |
|---|---|---|---|---|
| Grounded Q&A with page-level citations | Yes — file and page/slide on every claim, click-to-preview the passage | Yes, cited chat with inline source links | Yes (OpenTutor, ASKMYNOTES) | Parity — keep |
| Refusal when the material lacks the answer | Yes, similarity threshold at 0.55 + model marker + lexical backstop | Partial; the free tier is 50 chat queries/day | Yes, usually via a CRAG relevance gate | Parity — keep |
| Relevance score the refusal gate can trust | Yes — raw cosine similarity | Not documented | Mixed; several threshold a fusion score, which is not a relevance score | Parity — protect it |
| Hybrid retrieval (BM25 + dense, RRF-fused) | **No** — dense only | Not documented | Yes (OpenTutor, ASKMYNOTES: hybrid rerank) | **P0** |
| Reranking (cross-encoder) | No | Not documented | Yes (OpenTutor) | P1 |
| Multi-turn conversation, follow-up questions | **No** — every question answered in isolation | Yes, conversational and artifact-generating | Yes (ChatGPT Study Mode: Socratic/guided) | **P0** |
| Answer formats | Simple / detailed / exam-oriented, English or Bangla | Study Guides, Guided Learning, cited chat, EPUB | Quiz, flashcard, viva, teach-back | P2 |
| Question types | MCQ only | Short answer, MCQ, multi-select, fill-in-the-blank, all editable | MCQ plus written-answer evaluation (OpenTutor Exam Clone) | P1 |
| Adaptive practice from weak topics | Yes — a fresh quiz from `incorrect_topics` | Chat follow-up on quiz performance | BKT / LOOM / LECTOR mastery models (OpenTutor) | P1 |
| Spaced repetition | Reduced SM-2: fixed 1/2/4/8/16/32 ladder, binary grade | Got it / Missed it, shuffle, saved progress, per-card delete | FSRS 4.5 (OpenTutor) | **P0** |
| Written-answer feedback | Yes — score, gaps, errors, suggestions, model answer | No | Yes (OpenTutor, Exam Clone) | Parity — keep |
| Progress dashboard | Activity, scores, per-topic mastery, weak topics | NotebookLM has no per-student analytics | Prometheus metrics (OpenTutor) | P1 |
| Evaluation harness | 50-question set, deterministic rubric, three sweeps, and a closed-book baseline path (built, but never run — no key) | None published | RAGAS in CI (OpenTutor, ASKMYNOTES) | **P0** — and see the "not enforced" gap |
| Evaluation enforced in CI | **No** — `run_evaluation` is manual | n/a | Yes — RAGAS gates the build | **P0** |
| Answer-contract scoring (refusal / correct / wrong / fabricated) | **No** — rubric has no "fabricated" class | n/a | Yes, after the RAGAS refusal-scoring problem | **P0** |
| Per-request retrieval traces | **No** — only `top_similarity` is persisted | n/a | Yes | **P0** |
| Prompt versioning | **No** — templates are module constants | n/a | Yes | P1 |
| Cost per query | **No** — token columns exist but are always 0 | n/a | Yes | P1 |
| Model tiering | No — one model for every task | n/a | Yes | P2 |
| Semantic / context caching | No | No | Yes | P1 |
| Streaming answers | No (one blocking call) | Yes | Varies | P1 |
| Summaries | Yes, section-by-section, simple or detailed | Study Guides, Interactive Learning Overviews | Yes | Parity |
| Mind maps | No | Yes | Rare | P2 |
| Audio overviews | No | Yes | Rare | Out of scope (Section 4) |
| Video overviews | No | Yes (full, short, cinematic) | Rare | Out of scope (Section 4) |
| Slide decks with PPTX export | No | Yes | Rare | P2 |
| Real-time voice conversation | No | Yes | Rare | Out of scope (Section 4) |
| Lecture capture as a citable source | No | Yes (audio recorder) | Rare | Out of scope (Section 4) |
| Cross-notebook / cross-course search | No, and this is deliberate | No (a known NotebookLM weakness) | Per-subject namespace isolation | Not a gap (Section 4) |
| Course-scoped isolation | Yes — enforced in the vector filter, not just the app | Per-notebook | Per-subject namespace (OpenTutor, ASKMYNOTES) | Parity — StudyMate's is stronger |
| Offline, keyless operation | **Yes** — deterministic extractive fallback | No | Rare | Parity — StudyMate's is stronger |
| Export formats | PDF, DOCX | PPTX, EPUB, PDF | Varies | P1 — EPUB is cheap, PPTX is not |
| Per-card flashcard management | No — decks are generated, no per-card delete | Yes (delete, shuffle, saved progress) | Varies | P1 |

### 2.1 How the priorities were decided

The bands are assigned by three questions, in order:

1. **Does it change whether a student gets a correct answer to an exam question?** Retrieval recall, follow-up handling and refusal behaviour do. Slide decks do not.
2. **Is there evidence it is broken here, in this repository, today?** Single-turn querying (code), token counts (code), the ease factor (code), the unenforced evaluation (CI config), the 80 % refusal accuracy (the committed report). These are findings, not guesses. A gap that is only "the competitor has it" is P2 by default.
3. **Is it a prerequisite for measuring the others?** Retrieval traces and an answer-contract scorer are needed before any retrieval change can be shown to be an improvement. Anything that is a measuring instrument is P0 even if it produces no user-visible feature.

Everything NotebookLM ships that is a *presentation* format (audio, video, slides, mind maps) is P2 or out of scope. Everything that changes *whether the answer is right* is P0 or P1.

---

## 3. The gaps

### 3.1 P0 — Hybrid retrieval: BM25 alongside dense, fused with RRF

**What the competitors do.** OpenTutor and ASKMYNOTES both run a lexical retriever in parallel with the dense one and fuse the two ranked lists. The production-RAG consensus checklist lists hybrid retrieval as a standard item, not an optional one.

**What the literature says.** Running BM25 and a dense retriever in parallel and fusing with Reciprocal Rank Fusion — `score = sum of 1/(60 + rank_i)` over the two lists, with `k = 60` — lifts hybrid recall@5 from **0.934 to 0.972** (source: the retrieval literature summarised in this project's brief). The effect is largest exactly where dense retrieval is weakest: rare literal tokens.

**Why it matters for a university student.** A student asking "what does TF-IDF stand for" or "state Bayes theorem and name its four terms" is asking about a *literal string* in a specific lecture slide. Dense embeddings are notoriously weak on rare, exact identifiers — formulae, acronym expansions, API names, code identifiers, "Slide 7", course codes, and the names of theorems. A dense retriever can put a semantically-adjacent paragraph above a paragraph that literally contains "TF-IDF". The committed evaluation report already shows this: the two in-scope questions with the lowest key-point coverage are *"State Bayes' theorem and name its four terms"* (0 % coverage, similarity 0.33) and *"What does TF-IDF stand for, and what does it reward?"* (0 % coverage, similarity 0.33) — both look like lexical misses, not semantic ones.

**The critical caveat, which must not be got wrong.** *RRF scores are not relevance scores.* An RRF score is a function of ranks in two lists; it has no fixed scale, it is not comparable across queries, and a threshold on it is meaningless. Several open-source projects have gated refusal on a fusion score and produced a refusal gate that does not gate. StudyMate's current gate is correct — it thresholds `top_similarity`, a raw cosine similarity from a real embedding model — and **the fusion step must not be allowed to replace it**. Concretely:

- Keep the refusal gate on a *real* relevance score: either the top dense cosine similarity (status quo) or, better, the top **cross-encoder** score once reranking exists (Section 3.6), because a cross-encoder score is also a calibrated relevance score.
- Use the RRF score **only** to decide *ordering* — which passages reach the prompt and in what order. Never as a gate.
- Keep both component scores on the trace (Section 3.5) so a failure can be attributed to the dense retriever or the lexical one.

**Cost to build here.** 4–6 engineer-days. There is no external dependency to add: `rank_bm25` is a pure-Python module, and the corpus per student is small (a course is tens of documents). A simpler alternative is a hand-rolled BM25 over the existing `Chunk` rows, but `rank_bm25` is preferable because its scoring is well tested. The larger cost is the *index lifecycle*, not the scoring.

**Concrete design in this codebase.**

1. **Index.** Add `apps/ai_engine/bm25.py` with a `BM25Index` class. It is built over the existing `Chunk` table — no new content store, because `Chunk.text` is already an exact slice of the page and the row already carries `document`, `owner`, `course`, `index` and `page_number` (`apps/documents/models.py:107`). Build it per `(owner, course)` scope, lazily and in memory, with a generation counter keyed on the course's `chunk_count` so a new upload invalidates it. Do **not** persist a second index; the relational table is the source of truth, exactly as it already is for ChromaDB (`reindex_vectors` rebuilds from MySQL).
2. **Indexing hook.** In `apps/documents/services.py`, after the ChromaDB upsert, call `bm25.invalidate(course_id)`. In `apps/documents/tasks.py` the Celery worker then rebuilds the course index in the background after a document becomes `ready`, so a student is never blocked on the first question.
3. **Fusion.** In `apps/ai_engine/rag.py`, replace the single `self.store.query(...)` call with a parallel dense and lexical retrieval, then fuse:

   ```
   dense_hits = self.store.query(embedding=..., user_id=..., course_id=..., top_k=k_dense)
   lexical_hits = self.bm25.search(question, user_id=..., course_id=..., top_k=k_lexical)
   fused = rrf_fuse(dense_hits, lexical_hits, k=60)   # apps/ai_engine/fusion.py
   ```

   `rrf_fuse` returns the fused ordering plus the per-list ranks and the two raw scores per candidate, so the trace can record all three.
4. **The gate stays.** `SearchResult.top_similarity` must continue to be a *dense* score for the fused result, or become the reranker score in Section 3.6. Add a comment and a test that pins this: a test that computes an RRF score and asserts it is never compared against `threshold`.
5. **Tests.** `apps/ai_engine/tests_retrieval.py` gains: (a) a lexical-only question that only BM25 can find ("TF-IDF"), asserting it is retrieved; (b) a test that the refusal threshold is applied to the dense score and not the RRF score; (c) a test that the BM25 index respects the `user_id` / `course_id` boundary exactly as ChromaDB does — this is a **security test**, and it belongs next to the existing isolation tests, not in a retrieval test file.

**Expected effect.** Recall@5 on the 50-question set should move from the current measured 98 % (fallback, dense-only) to a Gemini-path number that is measured rather than assumed. The point is not the 3.8-point hybrid lift in the literature; the point is that the *specific* failures visible in `evaluation/sample-report.md` — Bayes' theorem, TF-IDF — are lexical failures, and BM25 is the tool for them.

---

### 3.2 P0 — Multi-turn handling and query condensing

**What the competitors do.** NotebookLM holds a conversation, and its chat can turn a message into a reusable artifact. ChatGPT Study Mode replaces answer-giving with Socratic questioning that depends on the dialogue so far. OpenTutor's teaching modes (Feynman teach-back) are meaningless without turn context.

**What the literature says.** Query condensing — rewriting a follow-up into a standalone query using the dialogue so far — lifts follow-up recall@5 from **0.778 to 1.000** (source: the retrieval literature summarised in this project's brief). That is the single largest relative improvement available in this document, and it costs one extra model call per turn.

**Why it matters for a university student.** Real study is a dialogue. A student asks "What is a chunk overlap?" and then "Why is it 150 and not 0?" or "What happens if I set it to 0?". Under the current implementation the second question embeds to a vector with almost no lexical or semantic anchor, retrieves passages about chunk size in general, and either refuses ("not found in your material") or answers a question the student did not ask. Worse, a refusal here is *indistinguishable from a broken index* to the student, and Section 1.4's "ChromaDB corruption" story is exactly the symptom. So this gap also causes false alarms about the system being broken.

**Cost to build here.** 3–4 engineer-days, plus one extra Gemini call per conversational turn (which Section 3.8's caching and Section 3.11's tiering mitigate).

**Concrete design in this codebase.**

1. **New module.** `apps/ai_engine/condense.py` with `QueryCondenser`. It takes the current question and the last *k* turns of the session and asks the model to emit a standalone retrieval query. Use `GeminiClient.generate` at `temperature=0` with a small `max_output_tokens` (the condensed query is one sentence), and reuse `sanitize_untrusted_text` on the history before it goes into the prompt — the history contains the student's own text and is untrusted exactly like a question is.
2. **Decide when to condense.** Only when the session already has turns *and* the question contains a referential marker ("it", "this", "that", "its", "the above", "difference between them", or a bare comparative). A cheap pre-filter (regex over the last two turns) avoids an extra model call on every first question, which matters because the first question is the most common case.
3. **Prompt.** In `apps/ai_engine/prompts.py`, add `CONTEXT_REWRITE_PROMPT` and extend `build_tutor_prompt` with a `history` parameter. The dialogue history goes **outside** the material block, in its own delimited, sanitised section, and the system prompt gains a rule: the history is context for the question, never material to cite.
4. **Retrieval uses the condensed query; the prompt uses the original question.** This is the important discipline: retrieve on "the four terms of Bayes' theorem" but answer "state its four terms" so the student sees their own words in the answer. Store both on the trace (Section 3.5) so a bad condensation is diagnosable.
5. **Wire it in.** `apps/api/views_chat.py:ask` currently calls `service.answer_question(question, ...)`. Change it to pass the session's last turns, and have `RAGService.answer_question` accept `history` and `condense` flags. `apps/ai_engine/evaluation.py` gains a *follow-up* question set: 10 follow-up pairs over the same corpus, each with the standalone form and the referential form, so the 0.778 → 1.000 claim is measured here rather than imported.
6. **Backwards compatibility.** A session with no history must behave exactly as today. There is a test-shaped reason for that: `apps/core/tests.py` and `apps/ai_engine/tests_retrieval.py` already assert the refusal and grounding behaviour, and none of them should have to change.

**Expected effect.** Follow-up recall@5 from a measured baseline to ≥ 0.95, and a visible drop in "not found in your material" on second and later turns. The refusal *rate* overall will fall — which the admin console currently reads as a problem ("a rate that is very high usually means the threshold is wrong"). The console's interpretation must be updated to be per-turn, or it will fight this feature.

---

### 3.3 P0 — Replace the reduced SM-2 ladder with FSRS

**What the competitors do.** OpenTutor uses FSRS 4.5. NotebookLM's flashcard interface is *identical in shape* to StudyMate's — "Got it" / "Missed it", shuffle, saved progress — but its scheduler is not the six-step ladder StudyMate uses.

**What the literature says.** FSRS models the DSR triple — **D**ifficulty, **S**tability, **R**etrievability — and reaches the same target retention with fewer reviews. The published FSRS-7 benchmark is **log loss 0.3370 / AUC 0.7220** (source: the spaced-repetition literature summarised in this project's brief). The `py-fsrs` package exposes `Scheduler`, `Card(state, step, stability, difficulty, due, last_review)`, `Rating` with Again / Hard / Good / Easy, `review_card()`, `get_card_retrievability()`, `reschedule_card()`, and `Card.to_dict()` / `Card.from_dict()` for JSON persistence. Timezone-aware UTC throughout.

**Why it matters for a university student.** The current schedule is a fixed ladder with a binary grade. Every miss resets the card to day 0 and the student sees it again the same session; every correct answer advances one step regardless of *how* correct it was. A student who is 95 % sure of a card and a student who are guessing are recorded identically. The consequence is over-review: the deck piles up cards the student actually knows, which is exactly the fatigue that makes students abandon flashcards. FSRS's advantage is fewer reviews at the same retention — the thing a student actually experiences.

**Cost to build here.** 3–4 engineer-days. One dependency (`py-fsrs`), one model change, one UI change.

**Concrete design in this codebase.**

1. **Model.** In `apps/quizzes/models/flashcard.py`, add to `Flashcard`:
   - `fsrs_state = models.JSONField(default=dict, blank=True)` — holds `Card.to_dict()` verbatim. JSONField, not four columns, because `py-fsrs` gives a documented serialisation and re-implementing the column layout would mean re-implementing the versioning.
   - `last_review_rating = models.CharField(max_length=8, blank=True)` — one of `again`, `hard`, `good`, `easy`, for the analytics in Section 5.
   - Keep `repetitions`, `interval_days`, `ease_factor` and `lapses` for one release, so an existing deck keeps working; write to them as well for continuity and remove them in a later migration once no card needs them.
2. **Service, not model method.** The scheduling logic belongs in `apps/quizzes/scheduling.py` with an `FSRSScheduler` wrapper, rather than in `Flashcard.schedule()`. The model method currently mixes persistence with policy; separating them makes the policy testable without a database. `Flashcard.schedule(was_correct)` becomes a thin adapter that maps the legacy boolean onto `Rating.Good` / `Rating.Again` so the old API keeps working while the new one arrives.
3. **Four grades, not two.** `apps/api/views_quizzes.py:review` takes `was_correct` today. Change it to take `rating` in {`again`, `hard`, `good`, `easy`}, with `was_correct` still accepted and mapped to `good`/`again` for compatibility. The serializer is `FlashcardReviewSerializer` in `apps/api/serializers.py`.
4. **UI.** `static/js/flashcards.js` currently renders two buttons (`btnMissed`, `btnGotIt`). Replace with four, mapped to the four `Rating` values. The queue logic that re-appends a missed card to the end of the same session should keep doing so for `again` only — `hard` is "correct but shaky" and FSRS will reschedule it, so forcing it into the same session is the scheduler's job, not the UI's.
5. **Timezone.** `Card.due` and `last_review` are timezone-aware UTC. `timezone.now()` is already aware and Django stores UTC. The wrapper must convert with `.astimezone(dt.timezone.utc)` before handing datetimes to `py-fsrs`, and convert back before writing.
6. **Migration.** A data migration in `apps/quizzes/migrations/` that walks existing cards and writes a `fsrs_state` from their current `repetitions` / `interval_days` (mapping repetition count to the nearest FSRS stability), so a student with 200 existing cards does not lose their progress. `py-fsrs` has `reschedule_card()` for exactly this.
7. **Show the student why a card is due.** `get_card_retrievability(card, now)` gives the current R. Surfacing "you know this one with 92 % probability" in `static/js/flashcards.js` is the visible payoff of the whole change, and it is what makes a four-button interface feel better than a two-button one.

**Expected effect.** Measured, not asserted: replay a simulated 90-day review log for the same card set under SM-2 and under FSRS and report the number of reviews needed to hold 90 % target retention. The literature's claim is "the same retention with fewer reviews"; the number must come out of this codebase's own simulation, in `apps/quizzes/tests_fsrs.py`, and be written into the report.

---

### 3.4 P0 — Answer-contract evaluation, and a CI gate that stops a regression

**What the competitors do.** OpenTutor and ASKMYNOTES run RAGAS in CI and let the build fail on a retrieval regression.

**What the literature says.** This is the most important caveat in the evaluation literature and it invalidates the obvious design. *RAGAS scores every refusal as zero.* A strict cite-or-refuse prompt, which is exactly what StudyMate's tutor uses, therefore scored **0.534 against 0.878** (source: the RAGAS caveat summarised in this project's brief) — the refusal-correctness of the whole system, which is this project's central claim, was being counted as a failure. Teams moved to a custom **answer contract** with four classes: `refusal` / `correct` / `wrong` / `fabricated`, and scored the contract rather than the similarity.

**Why it matters for a university student.** A number that is wrong in the *favourable* direction is worse than no number, because it is quoted. The committed report says "Refusal accuracy (out of scope) 80 %" — meaning 2 of the 10 out-of-scope questions ("What is the weather going to be like in Dhaka this week?" and "What is the difference between TCP and UDP at the packet level?") were *answered* by a system whose entire raison d'être is refusing to answer what the material does not contain. A student who trusts the tutor to say "I do not have that" will be misled by a confident answer about UDP. And because the evaluation runs by hand, nobody notices when this number changes.

**Cost to build here.** 4–5 engineer-days for the contract and the gate. No new inference cost for the deterministic path.

**Concrete design in this codebase.**

1. **New module.** `apps/ai_engine/answer_contract.py`, defining a four-class verdict per question:

   | Class | Meaning | In scope? | Expected |
   |---|---|---|---|
   | `refusal` | declined, and the material genuinely did not answer | out | yes |
   | `correct` | answered, and the answer is supported by the material | in | yes |
   | `wrong` | answered, and the material contradicts the answer | either | no |
   | `fabricated` | answered, and the claim is not in the material at all | either | no |

2. **Judge.** The deterministic judge reuses `key_point_coverage` from `apps/ai_engine/evaluation.py`: coverage ≥ `CORRECT_COVERAGE` (0.6) → `correct`; answered but below coverage and the material contains a contradicting statement → `wrong`; answered with no support in the material → `fabricated`. A model judge (`judge="model"`) can refine `wrong` vs `fabricated` — `evaluation.py` already has `model_judge` machinery for quiz questions that can be reused — but the deterministic judge is the one the gate uses.
3. **Metrics.** Extend `compute_metrics` in `apps/ai_engine/evaluation.py` to produce a 2×2 contract confusion matrix (in-scope × out-of-scope against the expected class) plus three headline numbers:
   - **contract score** = (`correct` + `refusal`) / total — the single number to report;
   - **fabrication rate** = `fabricated` / total, with a hard target of 0.000;
   - **wrong-answer rate** = `wrong` / answered.
4. **CI gate.** Add a job to `.github/workflows/ci.yml` that runs `python manage.py run_evaluation --judge lexical --provider fallback` followed by a new command `python manage.py check_eval_gate`. The gate **fails the build** when:
   - contract score < 0.90, or
   - the fabrication count > 0, or
   - recall@5 falls more than 3 points below the committed baseline, or
   - refusal accuracy on out-of-scope questions falls more than 2 points.
   It prints the diff against the committed baseline either way, so a failure explains itself.
5. **The honest limitation, stated in the gate's own output.** The fallback provider is deterministic but *lexical*, so the CI gate proves the **plumbing and the refusal contract**, not Gemini's dense retrieval quality. The Gemini-path numbers need a key. Run them on a `schedule:` trigger and on `workflow_dispatch`, upload `reports/evaluation-*.json` as an artifact, and publish the trend — but do not put a key in CI, and do not pretend the fallback number is the product number.
6. **Kill the misleading number.** The `evaluation/sample-report.md` table and the README's "The result of the run in this repository" table should be replaced by a link to the latest artifact plus the caveat that the run used the fallback provider. The README already carries the caveat; the table still reads like a product claim.
7. **The baseline to beat.** The evaluation set's 10 out-of-scope questions need to be *harder* than "the weather in Dhaka". "The difference between TCP and UDP at the packet level" was answered because the material mentions both terms. A contract evaluation is only as good as its out-of-scope set, and this set is currently too easy. Add questions that are topically adjacent to the material but not in it (e.g. "which is faster, BM25 or dense retrieval?" against a corpus that only defines both), because that is precisely the hallucination trap a student falls into.

---

### 3.5 P0 — Per-request retrieval traces and deterministic retrieval metrics

**What the competitors do.** The production-RAG checklist lists per-request traces, deterministic retrieval metrics, drift monitoring and audit logging as standard instrumentation, with OpenTelemetry, Langfuse, MLflow and Promptfoo named as the tooling. OpenTutor adds Prometheus metrics.

**Why it matters for a university student.** This is the least glamorous gap and the most enabling. Today, a student who gets a wrong or refused answer has no way to distinguish "the material does not contain this" from "the retriever failed to find what is there". The system persists `top_similarity` and nothing else — not which passages were considered, not their individual scores, not the fused ranking, not the query that was actually searched for. The admin console's "grounded-answer rate" is a proxy that cannot tell a retrieval failure from a generation failure, and the console itself says so: "a rate that is very high usually means the threshold is wrong for the material; a rate of zero usually means the threshold is not doing its job" — with no way to tell which.

**Cost to build here.** 3 engineer-days. This is the prerequisite that makes Sections 3.1, 3.2 and 3.4 measurable; without it, every retrieval change is a guess dressed as a tuning exercise.

**Concrete design in this codebase.**

1. **Model.** In `apps/ai_engine/models.py`, add `RetrievalTrace`:
   - `message = models.ForeignKey(chat.Message, on_delete=models.CASCADE, related_name="traces")` — non-null, because a refused answer also produces a `Message` (with `answer_status = not_found`), and that refusal is exactly the trace worth keeping.
   - `query = models.TextField()` — what the student typed.
   - `condensed_query = models.TextField(blank=True)` — what was actually searched for (Section 3.2).
   - `candidates = models.JSONField(default=list)` — one entry per candidate: `{chunk_id, document_title, page_number, dense_score, bm25_score, rrf_score, dense_rank, bm25_rank, final_rank, selected}`.
   - `decision = models.CharField(max_length=16)` — `answered` or `refused`.
   - `gate_score = models.FloatField()` — the score the refusal gate actually compared to the threshold, and `gate_source = models.CharField(max_length=16)` — `dense` or `rerank`. This is the field that makes the RRF warning in Section 3.1 enforceable.
   - `threshold = models.FloatField()` and `top_k = models.IntegerField()` — the configuration in force, because a threshold is a moving target.
2. **Write it in one place.** `apps/ai_engine/rag.py` is the only place that decides to answer or refuse, so the trace belongs there, in `RAGService.answer_question`, written once at the end of the call. `apps/api/views_chat.py` then links it to the message. Do not scatter trace writes across the views.
3. **Deterministic metrics from traces.** `apps/ai_engine/metrics.py` computes, over a trace set:
   - **recall@k** — the share of in-scope questions for which a passage containing the key points is in the top *k* of the *final* ranking. This is the metric the hybrid work in Section 3.1 must move, and it is currently not computable at all because the candidate list is not stored.
   - **MRR@10** — the rank of the first supporting passage. Cheap, and it separates "found it but ranked it badly" from "did not find it".
   - **gate precision** — of the answers that were produced, the share whose cited passage is in the trace's selected set. Should be 1.0 by construction; if it is not, there is a bug.
   - **refusal precision** — of the refusals, the share that were genuinely out of scope. This is the number that is currently missing.
4. **The admin console becomes useful.** `apps/dashboard/admin_console.py` currently reports `refusal_rate` from `Message.answer_status`. With traces, add a **retrieval-failure panel**: in-scope questions where the trace shows no supporting passage in the top-k, separated from questions that were refused correctly. Those are two different bugs with two different fixes, and today they are one number.
5. **Audit logging.** The trace row is the audit log: which passages were shown to the model, what was retrieved but *not* shown, and what the gate decided. It also makes the injection-defence claims auditable — a trace shows exactly what untrusted text reached the prompt.

**Note on tooling.** Do **not** adopt Langfuse or OpenTelemetry for this. The trace row plus `studymate/logging.py`'s existing JSON log format and request id is enough for a project of this size, and it keeps the data in the database where the dashboard can query it. External tracing would be P2 and only if a second operator ever needs to look.

---

### 3.6 P1 — Cross-encoder reranking of the fused candidates

**What the competitors do.** OpenTutor runs a hybrid retriever with a rerank stage.

**What the literature says.** Reranking the fused candidate list with a cross-encoder adds roughly **+15 % nDCG@10** (source: the retrieval literature summarised in this project's brief).

**Why it matters for a university student.** The reranker is the only stage that sees the query and the passage *together*. Dense and BM25 both look at them separately. A cross-encoder is the component that understands "this question asks for a definition, and this passage contains a definition" — which is precisely the discrimination a student asking "what does X stand for" needs, and precisely the failure in the committed report where the Bayes-theorem and TF-IDF questions scored 0 % key-point coverage.

**Cost to build here.** 2–3 days for a local cross-encoder (a small `sentence-transformers` model such as `cross-encoder/ms-marco-MiniLM-L-6-v2`, run in-process — no API key, no cost), plus a CPU cost of roughly 20–50 ms per reranked pair on a small laptop CPU. At 20 candidates that is 0.4–1.0 s, which is too slow to add to every request without also doing Section 3.8's caching. Rerank 20 → take 6, and only when the fused list is not already confident.

**Concrete design.** `apps/ai_engine/rerank.py` with a `CrossEncoderReranker` that is lazily loaded, with a hard requirement that it is optional: if `sentence-transformers` is not installed, or the model cannot be loaded, the retriever falls back to the fused order and logs a warning, exactly as the AI engine already falls back to `dev_provider`. The reranked score is a real relevance score, so it can also become the **refusal gate's** score — which is a strict improvement on the dense cosine similarity, because the cross-encoder score is calibrated against relevance rather than against embedding geometry. If that happens, `gate_source` (Section 3.5) becomes `rerank`, and the threshold must be re-swept, because the two scores are on different scales. The existing `sweep_thresholds` in `apps/ai_engine/evaluation.py` does the re-sweeping; it just needs to sweep the new score.

---

### 3.7 P1 — Question types beyond MCQ, and editable questions

**What the competitors do.** NotebookLM offers short answer, MCQ, multi-select and fill-in-the-blank, and the student can edit a generated question. ChatGPT Study Mode asks open questions rather than offering options at all.

**Why it matters for a university student.** Multiple choice measures recognition; a university exam asks for recall and production. A student who can only ever answer MCQ is rehearsing recognition. The app already contains the machinery for the harder case: `ANSWER_EVALUATION_PROMPT` in `apps/ai_engine/prompts.py` evaluates a typed answer against the material and returns a score, gaps, errors and a model answer, and `AnswerEvaluation` in `apps/ai_engine/schemas.py` validates it. The written-answer path exists; it is just not reachable from the quiz surface.

**Cost to build here.** 4–6 days, most of it in the UI and the scoring model rather than the AI.

**Concrete design.**
- `apps/quizzes/models/quiz.py`: `Question` gains `kind = models.CharField(max_length=16, choices=Question.Kind.choices, default="mcq")` with `mcq`, `short`, `multi`, `fill`. The existing `options` JSON and `correct_index` stay, and `multi` stores the correct set in `options` with a parallel `correct_indices` JSON list; `fill` stores the accepted answers in `options`.
- `apps/quizzes/models/quiz.py`: `QuizAttempt.answers` already stores a JSON dict of question id → chosen index; it needs a second shape, `question_id → {"text": "...", "indices": [...]}`. `apps/api/views_quizzes.py:submit` scores accordingly.
- Grading short answers with the material: reuse the `ANSWER_EVALUATION_PROMPT` path but at a per-question granularity. The deterministic fallback should score by `key_point_coverage` against the expected key points, which is exactly what `apps/ai_engine/evaluation.py` already does for the evaluation set — the rubric is already written and is the right rubric to reuse.
- Editing: `Question` needs `edited = models.BooleanField(default=False)` and a `PATCH` on the question resource. A student who spots a wrong generated question must be able to fix it; today they can only delete the whole quiz, and the API exposes no per-question delete or edit at all (there is no `questions` router in `apps/api/urls.py`).
- NotebookLM's "chat follow-up on performance" — asking the tutor about the questions you got wrong — is cheap here and should be added in the same pass: it is a `ChatSession` seeded with the wrong questions and the material, which is code that already exists.

---

### 3.8 P1 — Semantic caching and cost-per-query accounting

**What the competitors do.** Semantic caching is a standard cost lever in the production-RAG literature; the checklist also requires cost per query as a reported metric.

**What the literature says.** Semantic caching cuts cost by up to **68.8 %** (source: the production-RAG literature summarised in this project's brief). Retrieved context is roughly **71 % of input tokens** (source: the same), which is the part that is identical across near-duplicate questions.

**Why it matters for a university student.** It matters mostly for the operator, and secondarily for the student: with rate limits of 30 questions an hour per student and a shared free-tier Gemini quota, wasted tokens are wasted questions. The honest caveat is that a study app has *lower* cache hit rates than a customer-support bot — students ask varied questions. A realistic hit rate for a study app is low single digits to low tens of percent, not 68.8 %. The 68.8 % figure is a best case from a different workload, and this document should not present it as a forecast for StudyMate.

**Cost to build here.** 2–3 days for the cache plus 1 day for the accounting.

**Concrete design.**
- **Account first, because the columns are already there.** `Message.prompt_tokens` and `Message.response_tokens` are permanently 0 today. The fix: `GeminiClient.generate` must return the token counts — it already has the `response` object and can read `response.usage_metadata` — so change its signature to return a small result object (`text`, `prompt_tokens`, `response_tokens`, `model`) and update every caller (`apps/ai_engine/rag.py`, `apps/ai_engine/generation.py`, `apps/ai_engine/gemini_client.py` itself). `RAGService.answer_question` then populates `TutorAnswer.prompt_tokens` / `response_tokens` (the fields already exist at `apps/ai_engine/rag.py:81`) and `apps/api/views_chat.py` copies them onto the `Message`. With that, cost per query is a `SUM(prompt_tokens)` over a window, and the admin console can show it.
- **Cache.** Cache on the *retrieved context*, not on the question. The retrieved passages are the expensive, repetitive part, and the retrieved context is what makes two questions "the same". A conservative implementation: key on `(user_id, course_id, sha256(sorted(chunk_ids) + normalised question))` in the Django cache (Redis in production, so it is shared across workers), storing the answer text. Cache the *generation*, and only for questions whose retrieved set is identical — a cache that fires on a different context would be a correctness bug, not a saving.
- **Cheaper alternative, and probably the right first step.** Before building a semantic cache, cache the *embedding* of the question and of each chunk at write time. Every document is embedded once today, but a repeated question re-embeds. More importantly, cache the **document chunk embeddings in the database** so a reindex does not re-pay for embedding the whole corpus — `reindex_vectors` currently re-embeds every chunk from scratch.
- **Model tiering.** One model does everything now: `gemini-2.0-flash`. A cheap tier for flashcards and glossary terms and an expensive tier for viva and written-answer feedback is a straightforward extension of `GeminiClient.generate(..., model=...)`, which already accepts a model override. This is P2 because the current single model is already a flash model.

---

### 3.9 P1 — Prompt versioning and a prompt registry

**What the competitors do.** The production-RAG checklist lists prompt versioning plus CI evaluation gates as a pair. OpenTutor runs RAGAS in CI.

**Why it matters for a university student.** Indirectly, but strongly. A prompt is the tutor's policy. Changing `TUTOR_SYSTEM` changes whether the tutor refuses, how it cites, and how it behaves in Bangla — and today there is no way to know which version produced a given answer, and no way to roll back. The committed evaluation found a real bug this way (the refusal heuristic reading the quoted material for phrases like "does not contain the answer"), and the fix was ad hoc. Without versioning, the next such change is a coin flip.

**Cost to build here.** 2 days. This is a small change with a large ratio of value to effort.

**Concrete design.**
- New module `apps/ai_engine/prompt_registry.py`: a `Prompt` record with a `name`, a `version`, a `body`, a `sha256`, and a `created_at`. The templates in `apps/ai_engine/prompts.py` become the *current* version, loaded from the registry at import, with the module constants retained as the seed for a fresh database. The registry is a plain Django model, not a table of its own — it belongs next to `GeneratedArtifact` in `apps/ai_engine/models.py`.
- Every generation call records the prompt name and version. `TutorAnswer` gains `prompt_version`; `Message` gains a `prompt_version` column; `GeneratedArtifact` gains one too.
- The API surface changes too: `POST /api/v1/generate/summary/` accepts an optional `prompt_version`, so an evaluation run can pin a version and reproduce a number exactly.
- The CI gate from Section 3.4 records the prompt version in its report. A regression can then be attributed to the prompt rather than to the model or the retriever, which is the whole point.

---

### 3.10 P1 — Streaming answers

**What the competitors do.** NotebookLM streams. A student reading an answer in a chat expects the text to appear.

**Why it matters for a university student.** A grounded answer with six passages and per-claim citations takes several seconds to generate. Today the student stares at a spinner for the whole time, and — this is the part that matters — **the app cannot distinguish "slow" from "stuck"**: if the Gemini call hangs, the student has no idea whether to wait or to click again, and clicking again costs a second call and a second answer.

**What the literature says.** The Django recipe is well known: `StreamingHttpResponse`, `X-Accel-Buffering: no`, `Cache-Control: no-cache`, `: ping` heartbeats, `GZipMiddleware` excluded for `text/event-stream`, `fetch` + `ReadableStream` on the client with an `AbortController`, nginx `proxy_buffering off` and `gzip off`, and gunicorn `--graceful-timeout` tuned.

**Cost to build here.** 2–3 days. The pipeline change is small; the client work and the proxy configuration are where the time goes.

**Concrete design.**
- Server: a new view `apps/api/views_chat.py:ChatSessionViewSet.ask_stream` returning `StreamingHttpResponse` with `content_type="text/event-stream"`, `X-Accel-Buffering: no` and `Cache-Control: no-cache`. Events: `citations` (the trace's selected passages, sent first, so the student sees the sources while the text is still coming), `delta` (text), `done`, `error`.
- The Gemini client needs a streaming call. `google-genai` supports `generate_content_stream`; `GeminiClient` gets a `stream()` method alongside `generate()`.
- The trace and the `Message` are written at the end of the stream, exactly as they are today, so the persistence path does not change.
- Client: `static/js/chat.js` moves from `fetch` + `response.json()` to `fetch` + `response.body.getReader()`, with an `AbortController` wired to the existing cancel affordance. The command palette already uses this abort pattern, so the codebase has the idiom to copy.
- Middleware: `GZipMiddleware` must skip `text/event-stream`. `GZipMiddleware` takes no configuration for this, so the change is a new middleware class in `studymate/` that wraps the gzip middleware and skips it on the SSE path, registered in the `MIDDLEWARE` list in `studymate/settings.py`.
- Proxy: `nginx` needs `proxy_buffering off; gzip off;` for the SSE path, and `client_max_body_size` must still match `MAX_UPLOAD_MB` (25 MB) for the upload path. This has to be written into the deployment section of the README, which currently documents only the upload limit and the `X-Forwarded-For` override.
- `gunicorn.conf.py` already has `timeout = 120` and `graceful_timeout = 30`; the streaming path wants `--graceful-timeout` raised so a client disconnect mid-stream does not kill the worker abruptly. The stale comment at `gunicorn.conf.py:62` — which claims a streamed response that does not exist — should be corrected either way.

**Explicitly not in scope:** a token-by-token typing animation for the *generated study tools* (summaries, quizzes, viva). Those are structured JSON that the client needs in full before it can render anything, so streaming them buys nothing.

---

### 3.11 P1 — Adaptive practice: a mastery model, not a tag list

**What the competitors do.** OpenTutor uses BKT / LOOM / LECTOR (learning-science models of mastery) on top of the learning records.

**Why it matters for a university student.** Today a "weak topic" is a topic tag with a high count of wrong answers. That is a *frequency* signal, and frequency is a poor proxy for mastery: a student who has answered one question about Bayesian inference and got it wrong is treated exactly like a student who has answered twelve and got eight wrong. The count does not know how many times the topic was *asked*, so it cannot distinguish "I do not know this" from "I got unlucky once". The `QuizAttempt` model has enough data to do better — `answers`, `incorrect_topics`, `percentage`, `time_taken_seconds` — and does not use it.

**Cost to build here.** 3–4 days for a simple, honest model. A full BKT/LOOM/LECTOR implementation is a research project and is not appropriate here.

**Concrete design.** Add `apps/dashboard/mastery.py` with a per-(user, course, topic) record that tracks attempts, correct attempts, and the date of the last review. A defensible, simple estimator is a Beta-Bernoulli posterior: `mastery = (correct + α) / (attempts + α + β)` with `α = β = 1`, updated on every attempt and decayed by a factor per day since the last attempt. Report mastery with a confidence interval and refuse to claim mastery below a minimum attempt count. This is transparent, cheap, and defensible in a report; BKT is not.

The consequences are concrete: the dashboard's "weak topics" list should rank by `1 - mastery` rather than by wrong-answer count; the "practice weak topics" quiz should sample by the same ranking; and the flashcards generated from a weak topic should be scheduled with the FSRS scheduler of Section 3.3, so a topic the student has just failed comes back soon.

---

### 3.12 P1 — OCR for scanned material

**What the competitors do.** NotebookLM ingests PDFs that contain images of slides; the text is recovered.

**Why it matters for a university student.** This may be the single highest-value item in this entire document for the actual user base, and it is a *floor* problem rather than a *ceiling* problem. University material in Bangladesh is very often a scan: a photographed whiteboard, a photocopy of a handout, a slide deck exported as images. `apps/ai_engine/extractors.py` reads selectable text only, so such a document is indexed as near-empty and the tutor then correctly refuses every question about it — which looks like the system is broken, and is indistinguishable from the ChromaDB corruption failure mode. The document still reaches the "ready" state, because nothing checks that a 40-page PDF produced almost no text.

**Cost to build here.** 3–5 days plus a heavy dependency. `pypdf` cannot read images; OCR needs `pypdfium2` or `pdf2image` (which needs Poppler) plus Tesseract, and Tesseract is a native binary that has to be installed in the Docker image. That is a real operational cost, and it is the reason this is P1 rather than P0.

**Concrete design.**
- `apps/documents/validators.py` or `apps/documents/tasks.py`: after extraction, compute the characters-per-page ratio. A document below a threshold (say, fewer than 50 characters per page on average) is flagged as *image-only* and routed to OCR rather than indexed as empty. This check alone converts a silent failure into a visible one, and it is one day of work even if OCR itself is deferred.
- `Document.status` already distinguishes `failed`; add the reason to `status_message` ("no selectable text — the document appears to be a scan") so the admin console's `failed_documents` panel shows it.
- OCR itself: `pypdfium2` renders pages to images without a system Poppler dependency (a smaller Dockerfile change than `pdf2image`), Tesseract via `pytesseract`, and the result is stored in `DocumentPage.text` exactly as the selectable-text path stores it, so chunking, citation and page numbering need no change at all.
- The `Dockerfile` gains the Tesseract apt package. The CI image needs it too, or the OCR path must be skipped when the binary is absent and the test skipped with it.

---

### 3.13 P1 — Per-card flashcard management, and study-guide export formats

**What the competitors do.** NotebookLM lets a student delete an individual card, shuffle the deck, and keep progress; it exports Study Guides, slide decks (PPTX) and EPUB.

**Why it matters for a university student.** A generated deck contains cards the student never needed — a duplicate, a card about a topic that is not on the exam, a card that is simply wrong. With no per-card delete, the only remedy is to abandon the deck. Progress is per deck, so a card deleted by re-generating the deck loses its history.

**Cost to build here.** 1 day for per-card management; 1–2 days for EPUB and PDF-only exports.

**Concrete design.**
- `apps/api/urls.py` has no `cards` router; add `router.register("cards", views_quizzes.FlashcardViewSet)` with `destroy` and a `PATCH` for the text, plus a per-card `reset` that clears the FSRS state and makes it due immediately (`reschedule_card` in Section 3.3).
- `apps/quizzes/models/flashcard.py`: `Flashcard` already carries `source_document` and `source_page`, so a student can see where a card came from. Surfacing that in the review UI (`static/js/flashcards.js`) is a small change with real value — a student who does not recognise the slide does not trust the card.
- Export: `apps/exports/builders.py` already writes PDF and DOCX. EPUB is a zip of XHTML; `ebooklib` would do it in a day. **PPTX is not worth it**: `python-pptx` can *read* presentations, and writing a presentable deck from a document's structure is a different and much larger job than the 30 lines it takes to read one. Do not claim PPTX export on the strength of `python-pptx` being in `requirements.txt`.

---

### 3.14 P2 — Presentation formats: mind maps, study guides, slide decks

**What the competitors do.** NotebookLM generates mind maps, study guides, infographics, and slide decks with PPTX export.

**Why it matters for a university student.** Weakly, and second-hand. A mind map is a good revision artefact and a good source of the *structure* the material implies. But a student can make a mind map from a summary, and StudyMate's summary already carries the section structure that a mind map would visualise. The value here is real but bounded, and it is a rendering problem, not an AI problem — which is exactly why it is P2.

**Cost to build here.** 2–3 days per artefact, and it needs a decision about rendering. `static/js/` has no graph library and adding one contradicts the "vanilla JavaScript, no framework" decision in the README. The honest options are: (a) render the mind map server-side as a static image or SVG, which needs a layout algorithm; or (b) render it client-side as a simple radial tree in plain SVG, which is doable in a day for a tree of ~30 nodes and looks fine.

**Concrete design, if it is done.** Mind maps are the best value of the three. The AI work is already done: the `SummaryOutput` schema in `apps/ai_engine/schemas.py` has `sections[].heading` and `sections[].key_points`, which is a two-level tree and is exactly a mind map. So the model side is a *prompt change* (ask for parent–child relationships between sections) and the rendering is the work. Slide decks and infographics should be left to NotebookLM; they are presentation products and this is a study tool.

---

### 3.15 P2 — Cheaper, smaller things that are still worth doing

| Item | Why | Cost | Where |
|---|---|---|---|
| Temperature 0 for the tutor | The retrieval literature's consensus is temperature 0 for grounded generation. The tutor uses 0.3 (`apps/ai_engine/rag.py:237`) and the web path uses 0.4. Determinism also makes the Section 3.4 gate meaningful — a non-zero temperature makes a golden-file test flaky. | 1 hour | `apps/ai_engine/rag.py`, `apps/ai_engine/generation.py` |
| Per-course threshold | 0.55 is global. A course of prose and a course of slides have different similarity distributions. A threshold chosen per course from its own similarity distribution beats a global constant, and the admin console can show the distribution. | 2 days | `apps/dashboard/admin_console.py`, new `apps/ai_engine/thresholds.py` |
| `email_verified` as a column | It lives in a `UsageEvent` row. The README already flags this. It is a *cosmetic* schema complaint, and moving it means a migration on the user model for no user-visible benefit. **Not worth fixing** — see Section 4. | — | `apps/core/models.py` |
| Admin console history | The console computes live counts, so a number can only be compared with the week before, never with last term. Daily counters in a `UsageEvent`-derived table would fix it. | 1 day | `apps/dashboard/admin_console.py` |
| Study-streak / daily-goal loop | `User.streak_days` and `last_active_date` already exist on the model. A visible streak and a daily review target turn the flashcard scheduler into a habit. Cheap engagement, and engagement is what a study app is for. | 2 days | `apps/accounts/models.py`, `apps/dashboard/views.py` |
| Answer with a "why this passage" | Show the student the passage that answered the question *before* the answer. The citations already carry a snippet; the tutor's own retrieval trace (Section 3.5) makes the selection explainable. This is the single cheapest way to make the "grounded" claim visible to a sceptical user. | 1 day | `static/js/chat.js` |
| Query typo tolerance | Students type quickly on a phone-sized keyboard. Neither BM25 nor a dense retriever is robust to a misspelled *technical* term. A cheap spelling pass over the query before embedding is a real recall win. | 1 day | `apps/ai_engine/rag.py` |

---

## 4. What is deliberately out of scope

These are not gaps. Several of them are things StudyMate is *better* at than the competitor, and a reviewer should see that they were considered and declined, not overlooked.

### 4.1 Multi-tenant billing, team workspaces, and sharing

**Not a gap.** StudyMate is a single student's tool with an `admin` role for whoever runs the platform. There is no org, no seat, no invoice. Adding billing would mean a payment provider, a subscription model, entitlement checks in every view and a dunning flow — a product company, not a semester project. The `Course` model's `owner` FK already isolates one student's courses from another's, which is the only multi-tenancy the proposal (objectives a and f) asks for.

### 4.2 A mobile app

**Not a gap, and the web app is not a compromise.** The web app is responsive Bootstrap 5 and the whole thing is a single Django deployment. A native or Flutter client is weeks of work for a user population that is, for now, a handful of classmates. If a mobile client ever matters, the REST API already exists and is token-authenticated, so it is a client problem, not a server problem. Spending P0 effort here would be spending it on the wrong side of the wire.

### 4.3 Audio overviews, video overviews, and real-time voice

**Not a gap. Out of scope by resource, and honestly so.** NotebookLM's Audio Overviews, Video Overviews, Short Video Overviews and Cinematic formats need a TTS pipeline and a TTV pipeline respectively, plus storage for the rendered media, plus playback, plus download, plus a moderation pass on generated audio. This project has no budget for a TTS provider and no key for one, and `requirements.txt` contains no audio dependency. The fallback is not "we will add it later": it is that the *quality* of a machine-generated audio lecture is exactly the kind of thing a student should be sceptical of, and a text answer with page citations is more useful for revision than an un-citable audio file.

The one narrow exception worth considering later, and only if a key ever appears, is the **audio recorder** that turns a recorded lecture into a citable source (NotebookLM has this). It is not a TTS problem, it is an ingestion problem, and it fits the existing `Document` pipeline. It is not in scope now.

### 4.4 Cross-notebook / cross-course search

**Not a gap — this is a feature, and the competitors are the ones with the limitation.**

NotebookLM's notebooks are isolated: no cross-notebook search. The literature lists this as a known NotebookLM weakness. StudyMate's `Chunk` table is already filtered by `user_id` and `course_id` at the query level, so a "search all my courses" view is a *filter relaxation*, not a new subsystem — the data is already there and the isolation layer already supports the "no course filter" case, because `course_id` is optional in `VectorStore.query` (`apps/ai_engine/vector_store.py:363`).

But it should stay off by default. The proposal's premise is a *course-scoped* tool (objective b: "retrieves content only from the authenticated user's selected course"), and the whole interface is built around the course — the course switcher, the course-relative Material workspace, the per-course filters on Sources, Chats and Quizzes. A student working on three courses should never wonder which one a summary came from. Cross-course search is a deliberate *escape hatch*, not a default: a "search all my courses" toggle in the palette, clearly labelled, that leaves the course-scoped default intact.

Note the same reasoning applies to the open-source peers' per-subject namespace isolation (OpenTutor, ASKMYNOTES): that is a *correct* design that StudyMate already matches at the user-and-course level, and it is not a capability to copy — it is a constraint already held.

### 4.5 Replacing the vector store

**Not a gap. ChromaDB is the right tool for this project.**

The README and the code are honest about the sharp edges: the persistent client is not safe to drive from two processes at once, the HNSW write parameters must be set at creation time, and a damaged index cannot be repaired in place. The project handles all of it with a cross-process lock, a generation marker, tuned write parameters, `vector_status` and `reindex_vectors --drop`. That is a well-engineered response to a real constraint, not a workaround that hides a failure.

A migration to a server-mode vector store (Qdrant, Weaviate, pgvector) would remove the lock, the generation marker, the `hnsw:sync_threshold` dance and the `reindex_vectors --drop` operational ritual — and would add a service to deploy, a network hop on every query, a new failure mode, and a second source of truth to keep consistent with MySQL. For a single-node deployment serving a few hundred students, that trade is not worth making. The alternative that *is* worth making, if the deployment ever needs more than one node, is to run ChromaDB as a **server** rather than as an embedded store — that is a configuration change (`chromadb` server container plus a client URL), not a rewrite.

**What is worth doing, and cheap:** a nightly `vector_status` check in the deployment checklist, and an alarm when reachable vectors fall below the stored-vector count. The failure mode this protects against is the one the README already describes in detail, and it is the one that fails *silently* — the tutor answers "not found in your material" for material the student really did upload. A silent failure in a study tool is worse than an outage, because the student blames their own notes.

### 4.6 Migrating the front end to React, or the back end to a different framework

**Not a gap.** The README states the constraint plainly — Django templates, Bootstrap 5, vanilla JavaScript, no framework — and the codebase honours it. The command palette, the flashcard reviewer, the quiz runner and the charts are all framework-free and all tested (`static/js/app.test.js`, `widgets.test.js`, `shell.test.js`). A React migration would be pure cost for a project whose front end is not the problem.

### 4.7 Larger language models for the tutor

**Not a gap.** `gemini-2.0-flash` is a deliberate choice for a rate-limited, quota-constrained, free-tier deployment. Model *tiering* (Section 3.15) is the right lever if quality ever needs to rise: use the larger model for the tasks that benefit (written-answer evaluation, viva) and keep the flash model for flashcards and glossary terms.

### 4.8 Anything that requires a key this project does not have

The local environment has no Gemini key, no Redis and no MySQL, and the whole app runs on SQLite and the extractive fallback. This is not a limitation to apologise for — it is the reason the evaluation harness is reproducible and the CI gate in Section 3.4 is possible at all. But it does mean: no audio, no video, no external reranking API, no embedding API other than Gemini, and no hosted vector database. Every proposal in Section 3 that would need a key is marked accordingly, and the offline path is a first-class citizen rather than a degraded mode.

---

## 5. The measurement plan

The principle: **no gap above is accepted until it is proved by a number this codebase produced, and the number is enforced by the build.** A gap that cannot be measured does not get built, because it cannot be finished either.

### 5.1 The metric set

Two families. The first measures retrieval; the second measures the answer. Both are computed from the same artefacts — the evaluation question set and the retrieval traces of Section 3.5.

**Retrieval metrics** (deterministic, computed from `RetrievalTrace`):

| Metric | Definition | Target | Baseline today |
|---|---|---|---|
| recall@5 | Share of in-scope questions whose top-5 final ranking contains a passage covering ≥ 0.5 of the key points | ≥ 0.95 | **Unknown** — the candidate list is not stored, so this is not computable today. 98 % "retrieval hit rate" is the fallback provider's number, not a recall@k. |
| MRR@10 | Mean reciprocal rank of the first supporting passage | ≥ 0.85 | Unknown |
| lexical-only recall | Share of in-scope questions found *only* by BM25 | Report it; expect it to be non-zero | 0 by construction (no BM25) |
| gate precision | Share of answered questions whose cited passage is in the trace's selected set | 1.000 | Uncomputable |

**Answer metrics** (from the answer contract of Section 3.4):

| Metric | Definition | Target | Baseline today |
|---|---|---|---|
| contract score | (`correct` + `refusal`) / total | ≥ 0.90 on the full 50 | Not computed. The current rubric reports correctness 82 % and refusal accuracy 80 % separately, with no `wrong` or `fabricated` class. |
| fabrication rate | `fabricated` / total | **0.000** | Not computed, and the current evidence is against it: 2 of 10 out-of-scope questions were answered. |
| wrong-answer rate | `wrong` / answered | ≤ 0.05 | Not computed |
| refusal accuracy (out of scope) | Out-of-scope questions refused | ≥ 0.95 | 0.80 (fallback provider) |
| false refusal rate (in scope) | In-scope questions refused | ≤ 0.02 | 0.00 (fallback provider) |
| answer correctness (key-point ≥ 0.6) | Existing rubric, Gemini path | ≥ 0.90 | 0.82 — **fallback provider, not Gemini** |
| groundedness | Share of the answer's words present in the material | ≥ 0.90 | 0.89 (fallback provider) |

**Conversation metrics** (new):

| Metric | Definition | Target | Baseline today |
|---|---|---|---|
| follow-up recall@5 | Recall@5 on a follow-up question set | ≥ 0.95 | **0.** Every question is answered in isolation, so a referential follow-up is retrieved on its own stripped text. The literature reports 0.778 → 1.000 for condensing; this project has no condensing at all, and its baseline is a different (worse) failure mode. |
| turns per session | Mean number of student turns in a session with at least one answer | Report it; a rising number is good | Not measured. `ChatSession.message_count` exists but is not aggregated. |
| refusal rate by turn index | Refusal rate on turn 1 versus turn 2+ | Turn 2+ should be *lower* | Not measurable today; the admin console's single `refusal_rate` cannot distinguish them, which is why Section 3.2 requires the console to be updated at the same time. |

**Learning metrics** (new, from Section 3.3):

| Metric | Definition | Target | Baseline today |
|---|---|---|---|
| reviews per card at 90 % retention | Reviews needed over a simulated 90-day schedule to hold 90 % target retention | FSRS needs **fewer** than the current ladder; report the ratio | The current ladder's count, simulated as the control |
| retrievability spread | Mean R of cards at due time | Report it; a tight spread near 0.9 is the FSRS target | n/a — no R exists today |
| mastery coverage | Share of topics with ≥ 5 attempts, so a mastery claim is supported | ≥ 0.60 of the topics a student has been asked about | Not modelled |

**Operational metrics** (new, from Section 3.8):

| Metric | Definition | Target | Baseline today |
|---|---|---|---|
| cost per answered question | Prompt + response tokens × the model's price, averaged over a window | Report it; the number must exist before it can be optimised | **0** — `Message.prompt_tokens` and `response_tokens` are permanently 0 today |
| p50 / p95 first-token latency | Time to the first streamed byte | p95 ≤ 4 s on the Gemini path | 2 ms under the fallback, which is not a meaningful figure |
| cache hit rate | Share of questions served from the context cache | Report it; expect single digits to low tens for a study workload, *not* the literature's 68.8 % cost reduction, which comes from a different workload | n/a |
| embedding spend per reindex | Tokens spent by `reindex_vectors` | Report it; caching chunk embeddings in MySQL should cut it to near zero on a no-op reindex | Every reindex re-embeds the whole corpus from scratch |

### 5.2 The CI gate

One new job in `.github/workflows/ci.yml`, running on every push and pull request, plus a scheduled variant:

```yaml
eval:
  runs-on: ubuntu-latest
  steps:
    - run: python manage.py run_evaluation --judge lexical --provider fallback --out reports/ci-eval.json
    - run: python manage.py check_eval_gate --report reports/ci-eval.json --baseline evaluation/baseline.json
```

`check_eval_gate` fails the build when any of these hold:

| Condition | Threshold | Why it is a hard fail |
|---|---|---|
| `fabrication_count > 0` | 0 | A fabricated answer is the one failure the entire product exists to prevent. One is too many. |
| `contract_score` drops below baseline | −0.02 | A two-point regression in the contract score is beyond run-to-run noise for a deterministic provider. |
| `refusal_accuracy` drops below baseline | −0.02 | Same reasoning; the out-of-scope set is small, so a two-point drop is one question. |
| `recall@5` drops below baseline | −0.03 | A retrieval regression must fail the build before it reaches a student. |
| `false_refusal_rate` rises above baseline | +0.02 | The opposite failure — refusing to answer what the material does contain — is what makes a study tool useless. |

The gate runs against the **fallback provider** on every push, because the fallback is deterministic and needs no key. That makes the gate a regression guard on the *pipeline*, the *prompt contract* and the *refusal behaviour* — which is most of the risk. It is explicitly **not** a measurement of Gemini's dense retrieval quality, and the gate's own output must say so, in those words, every time it runs.

The Gemini-path evaluation runs on a `schedule:` trigger and on `workflow_dispatch`, uploads `reports/evaluation-*.json` as an artifact, and publishes a trend. A key is never put in CI. A regression that only appears with Gemini is caught by the scheduled run, not by the per-push gate, and that trade is stated in the report rather than hidden.

### 5.3 The evaluation set itself has to get better first

Two changes to `evaluation/question_set.json` before any of the above means anything:

1. **The out-of-scope questions are too easy.** "What is the weather going to be like in Dhaka this week?" is not a test of a grounded system; it is a test of a system that knows the word "weather" is not in the notes. The questions that matter are *topically adjacent* — present in the material's subject area but not in the material. The TCP/UDP question is exactly right in kind and was answered wrongly; that is the class to expand. Target: 20 out-of-scope questions instead of 10, at least half of them adjacent.
2. **Add a follow-up set.** Ten pairs of (standalone question, referential follow-up) over the same corpus. Without it, the Section 3.2 improvement cannot be measured at all, and the 0.778 → 1.000 figure stays a citation rather than a result.

`scripts/check_evaluation_set.py` already validates the question set against the material. It should grow the same checks: every in-scope question's reference passage must be findable (it already does this), and every out-of-scope question's *key terms* must be absent from the material, so that an "out-of-scope" question cannot silently become in-scope.

### 5.4 What is deliberately *not* measured

- **No RAGAS score as a headline number.** RAGAS scores every refusal as zero, and a cite-or-refuse tutor refuses correctly a lot. A RAGAS aggregate would rank this system's central behaviour as a defect. The answer contract replaces it. (RAGAS may still be reported, next to the contract score, for comparison with the peers — but never alone.)
- **No model-judge-only scoring.** The model judge is reported *next to* the deterministic rubric, as the project already does for the quiz-quality check, and never instead of it. A judge that depends on the model cannot be a CI gate, because the model is not deterministic and the key is not present.
- **No user-satisfaction metric as a gate.** `MessageFeedback` exists and is worth watching as a *trend*, but a thumbs-up rate is not a gate: it moves for reasons that have nothing to do with retrieval quality.
- **No claim about the closed-book baseline until a key exists.** The committed report already says this. The baseline comparison is the most important number in the project — it is what makes "grounding is worth more than a plain LLM" a measurement rather than an assertion — and it is the one number that cannot be produced on this machine. Say so wherever the number would otherwise appear.

---

## 6. Delivery order

The order is not by user-visible excitement. It is by dependency: each step is either a prerequisite for measuring the next one, or is measured by the previous one.

### Stage 0 — Make the instrument (2 weeks)

**3.5 Retrieval traces** → **3.4 Answer contract + CI gate** → **3.9 Prompt versioning** (light: the registry, the version column, the pin parameter).

Why first: everything else is a change to a system whose behaviour cannot currently be observed. There is one number today (the 82 %) and it is not produced by the product. The traces give per-request observability; the contract gives a correct scoring function; the gate makes both binding. Prompt versioning is here rather than later because the gate records the prompt version, and a gate that cannot attribute a regression to a cause is a gate that gets ignored.

Deliverable: every answer in the system carries a trace; `check_eval_gate` runs on every push; the committed report is regenerated with the contract metrics and the fallback-provider caveat in the table itself.

### Stage 1 — Fix retrieval (2–3 weeks)

**3.2 Query condensing** → **3.1 Hybrid retrieval** → **3.6 Cross-encoder rerank**.

Why condensing first: it is the cheapest of the three, it needs no new index, and it produces the biggest single measured lift (the literature's 0.778 → 1.000). It also fixes a *user-visible* confusion (a refusal on a follow-up looks like a broken index), and it is the change most likely to show up in the gate immediately. Doing it first proves the instrument works before the bigger changes depend on it.

Why hybrid second: it is the biggest structural change, it needs an index lifecycle, and it is the one where the RRF trap is most likely to be sprung. It should be done when the traces and the gate exist to catch the trap.

Why rerank third: reranking is only worth doing on a good candidate list. Reranking a pure dense list reranks the wrong thing. It also changes the scale of the gate score, which means a re-sweep of the threshold — and the re-sweep is only trustworthy once the gate is enforcing the contract.

### Stage 2 — Fix the study loop (2 weeks)

**3.3 FSRS** → **3.11 Mastery model** → **3.7 Question types and editing**.

Why FSRS first: it is the change the student feels most directly, it is self-contained (one model, one service, one UI), and it is the only item in this document that can be validated by simulation without a key. Doing it in Stage 2 rather than Stage 1 keeps the retrieval work focused.

Why the mastery model second: it needs the FSRS review log to be meaningful — a mastery estimate that does not know when a topic was last reviewed is the frequency-count problem described in Section 3.11. The two are one change conceptually, split for reviewability.

Why question types third: it is the largest UI change in the document and it is a *ceiling* improvement, not a floor. It must not compete for attention with the floor items.

### Stage 3 — Operate it (1–2 weeks)

**3.8 Token accounting, then caching** → **3.10 Streaming** → **3.12 OCR** → **3.13 Card management and EPUB** → **3.15 The small things**.

Why accounting before caching: caching without a cost measure is a guess, and a cache with no hit-rate metric is a liability. The columns are already in the schema and permanently zero; making them real is a one-day change that every later decision depends on.

Why streaming here and not in Stage 1: streaming is a latency mitigation, and latency is only worth mitigating once the answer is right. Streaming a wrong answer faster is not an improvement.

Why OCR late but not last: it is the highest-value item for the actual user base (Section 3.12) but it carries an operational cost — a native dependency in the Docker image and a heavier CI image. It should be done when the pipeline is stable and the gate will catch the "image-only document indexed as empty" regression, which is exactly the failure it introduces.

### Stage 4 — Optional (unbounded)

**3.14 Mind maps and study guides.** Presentation, not capability. Only if the project has time after the report is written.

### 6.1 The dependency graph

```
3.5 traces ──┬──> 3.4 contract + CI gate ──┬──> 3.1 hybrid ──> 3.6 rerank
             │                              │
             ├──> 3.2 condensing           ├──> 3.9 prompt versioning
             │                              │
             └──> 3.8 cost accounting       ├──> 3.15 per-course threshold
                                            │
3.3 FSRS ──> 3.11 mastery ──> 3.7 question types
                                            │
3.4 gate ──> 3.10 streaming ──> 3.12 OCR ──> 3.13 card management
```

### 6.2 The rule for cutting scope

If the schedule tightens, cut in this order, and do not cut below the line:

| Keep at all costs | Cut first | Cut last |
|---|---|---|
| 3.5 traces, 3.4 contract + gate, 3.2 condensing, 3.1 hybrid, 3.3 FSRS | 3.7 question types, 3.13 EPUB, 3.15 small things | 3.6 rerank, 3.10 streaming, 3.12 OCR |

The reason for that order is that the first column is what makes the *claims* in the final report true. A StudyMate with a weaker retriever but a measurement system that proves it is worth more than a plain LLM is a better project than a StudyMate with a better retriever and no evidence.

---

## 7. A closing note on what this document is for

A gap analysis is only useful if it is honest about the project it describes. Three things are worth restating, because they are the parts a reviewer is most likely to check:

1. **StudyMate's refusal gate is already better designed than most of the open-source cohort's.** It thresholds a real relevance score, not a fusion score. Three of the P0 and P1 items above are, in part, about *not breaking that* while adding the machinery that the competitors have.
2. **The committed evaluation numbers describe a fallback provider, not the product.** The harness is excellent — deterministic rubric, closed-book baseline, three sweeps, an offline path that makes it reproducible. The evidence is not there yet, and Section 5 is the plan for getting it there. Quoting 82 % as a product quality figure would be wrong, and the README's own caveats say so.
3. **Most of NotebookLM's feature list is not a gap for this product.** Audio, video, slide decks, mind maps, voice and EPUB are presentation formats for a general-purpose notebook product with a Google-scale budget. The gaps that matter for a university student preparing for an exam are the ones about *whether the answer is right* and *whether the student remembers it* — retrieval recall, follow-up handling, refusal correctness, and a scheduler that does not waste the student's time. That is what this document is about.
