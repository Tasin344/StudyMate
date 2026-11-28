# StudyMate AI

**A Retrieval-Augmented Generative (RAG) AI system for course-specific student learning.**

StudyMate AI lets a student upload their own course material (PDF, DOCX, PPTX, TXT)
and ask an AI tutor questions about it. The tutor answers **only** from that
material, cites the exact file and page or slide for every claim, and says
*"not found in your material"* rather than inventing an answer.

Built for CSE 400 (Software Development IV), Bangladesh University of Business
and Technology.

---

## What makes StudyMate different

Every common study feature - a chat tutor over your files, quizzes,
flashcards with spaced repetition - also exists in NotebookLM, Quizlet, Anki
or ChatGPT. Three parts of StudyMate exist in none of them:

| | What the student sees | How it works | Measured (no language model) |
|---|---|---|---|
| **1. "Why am I getting this wrong?"** | A concept map of *their own* material, coloured by mastery, that updates as they answer. After failing the Calvin-cycle questions: *"They build on Light-dependent reactions, where your mastery is 30%. Fix that first"* - with a one-click 5-minute repair session. | Concepts and prerequisite links extracted from the uploaded documents; Bayesian Knowledge Tracing per concept with evidence propagated to prerequisites; root causes ranked over the map (`apps/learner`). | Names the true weak prerequisite first for 48% of simulated students and in the top 3 for 87% (best baseline without the map: 28% top-1); next-answer AUC 0.70 vs 0.55 for SM-2 spaced repetition. |
| **2. A tutor that checks itself** | Every sentence of an answer gets a chip - Supported, Partly supported, Not in your material - plus a grounding score; clicking a sentence opens the PDF with the evidence highlighted. Strict mode keeps only what the material supports. | After the answer streams, each sentence is matched to evidence sentences (BM25 + embeddings) and judged by the model or a deterministic fallback (`apps/ai_engine/verification.py`). | Offline judge: precision 0.71 / recall 0.70 for unbacked sentences; strict mode lifts faithfulness from 57% to 81% (48 labelled answers, 182 sentences). |
| **3. Ask in Bangla or Banglish** | *"photosynthesis e chlorophyll er kaj ki?"* finds the English slides and shows *"Searched your material for: photosynthesis chlorophyll role function"*; answers can be in Bangla with the English terms in brackets; key terms show a Bangla explanation on hover. | Language detection, query translation (model or offline lexicon + course glossary), fused retrieval of original and translated queries, Bengali-aware search (`apps/ai_engine/language.py`). | Bangla-script questions over English material: MRR 0.18 without translation -> 0.69 with the offline translation (52 questions; English upper bound 0.91). |

All three keep working without a language model: the AI provider is
configurable - **Google Gemini** (the default when `GEMINI_API_KEY` is set;
Flash models on the free tier, Pro with billing) or **OpenRouter free models**
(`OPENROUTER_API_KEY`) - with a local **offline mode**: forced with
`AI_PROVIDER=local`, and used automatically when a model call fails
(`AI_FALLBACK_ENABLED`, on by default in development). The numbers above were
measured in offline mode;
the rows that need a model are pending in the evaluation chapter.

- Evaluation chapter (research questions, method, results, threats to
  validity): [docs/evaluation/README.md](docs/evaluation/README.md)
- 7-minute live demo with a seeded course (`manage.py seed_showcase`):
  [docs/demo-script.md](docs/demo-script.md)
- How the parts fit together: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md#the-three-contributions)

---

## Table of contents

1. [What it does](#what-it-does)
2. [The interface](#the-interface)
3. [Architecture](#architecture)
4. [The RAG pipeline](#the-rag-pipeline)
5. [The experimental evaluation](#the-experimental-evaluation)
6. [Running ChromaDB safely](#running-chromadb-safely)
7. [Technology stack](#technology-stack)
8. [Project structure](#project-structure)
9. [Database schema](#database-schema)
10. [Setup](#setup)
11. [Running the app](#running-the-app)
12. [REST API reference](#rest-api-reference)
13. [Configuration](#configuration)
14. [Security](#security)
15. [Testing](#testing)
16. [Deployment](#deployment)
17. [Limitations](#limitations)

---

## What it does

| Feature | Description |
|---|---|
| **Authentication** | Registration, login, role-based access (Student / Admin) |
| **API tokens** | Hashed at rest, expiring, revocable one session at a time |
| **Password reset** | By e-mail, with a signed, time-limited link |
| **E-mail verification** | A signed link confirms the address; the page says nothing about the account otherwise |
| **Course management** | Create, edit and delete courses; every object is course-scoped |
| **Class mode** | The owner shares a course with an 8-character code; classmates join, study the same material (tutor, quizzes, forecast, viva) and keep their own progress private; only the owner changes the material |
| **Document upload** | Drag-and-drop upload with extension *and* magic-byte validation |
| **Background processing** | Text extraction → chunking → embedding runs in a Celery worker |
| **AI tutor (RAG)** | Answers from the student's own material, in English or Bangla |
| **Source citations** | Every answer cites the file and page/slide; clicking a citation shows the original passage |
| **Refusal** | Below a similarity threshold the tutor reports *"not found in your material"* |
| **Web fallback** | Optional web search, shown separately and clearly labelled as an external source; never for a request about the student's own file |
| **Solve a paper** | "Solve the questions of the attached PDF" / "প্রশ্নগুলোর সমাধান করো": the model reads the uploaded paper itself (layout, formulas, Bangla) and works each question out step by step in the paper's numbering, labelled as the AI's working; hint mode gives hints only |
| **Follow-ups** | "Explain it more simply", "and NADPH?", "আরও সহজ করে বলো": rewritten with the previous turn into a question that stands on its own (shown as "Understood as: …"); after a worked solution, "explain step 2 again" goes back to that paper and solution |
| **Whole course or one page** | "What topics are covered in this course?", "summarize the blockchain lecture", "what does page 5 of the LDA slides say?" read passages spread over the course / that page, not the few that share a word with the question |
| **Code and maths** | Pasted code (explain, find the bug), "Write BFS in Python" and typed maths problems ("differentiate x^3 + 2x") are worked out by the model, labelled as the AI's working; code keeps its lines (the question box is a text area, answers show code blocks) |
| **Not every message is a question** | A crisis message gets care and Bangladesh's Kaan Pete Roi helpline (09612-119911) and 999; stress, insults, "?", jailbreaks, "write my assignment for me", password and app questions each get their own short reply - no model, no web search, never refused for the day's limit |
| **Answer styles** | Simple, detailed or exam-oriented |
| **Summaries** | Section-by-section, simple or detailed |
| **MCQ quizzes** | Timed, with answers and explanations, scored and stored |
| **Flashcards** | Generated decks with a spaced-review schedule for missed cards |
| **Viva questions** | Oral-exam style questions with model answers and follow-up probes |
| **Written answer feedback** | Score, gaps, errors, suggestions and a model answer |
| **Answer marking** | A photographed or typed answer to a past-paper question, marked out of its marks: a scheme that sums to the marks, the student's own words quoted, the material's pages cited; feeds mastery |
| **Starting check** | One question per main topic of a new course, so the concept map, exam forecast and watch plan start from the student's answers |
| **Key-terms glossary** | Terms and definitions extracted from the material |
| **Progress dashboard** | Activity chart, quiz scores, per-topic mastery, weak topics |
| **Practice weak topics** | Generates a new quiz from the topics the student gets wrong |
| **Fresh quizzes** | Every new quiz takes passages the student has not been quizzed on yet, tells the model which questions were already asked, and drops near-repeats; one tap makes another quiz with the same settings (5/10/15/20 questions) |
| **Leaderboards** | Overall and per course (courses matched by code), this week / this month / all time. Points: 10 per correct answer on a quiz's first attempt, 1 per flashcard review (max 200 a day), up to 50 per finished viva. First names only; students can hide themselves in Settings; staff are never ranked |
| **Voice viva** | Hands-free oral exam: the examiner speaks each question, the microphone opens by itself, the answer is sent after a short pause, and the verdict, hint and next question are spoken back. Falls back to typing when the browser has no microphone or speech |
| **Read with the tutor** | The PDF reader has a tutor panel (a bottom sheet on phones) that knows the document and the page: explain, summarise, key terms or quiz me on this page, or select text and ask about it; citations to the same document turn the reader's page |
| **Semantic search** | Finds which pages or slides cover a topic |
| **Notes** | Bookmark answers and generated material |
| **Export** | Download summaries, quizzes and notes as PDF or DOCX |
| **Admin panel** | Manage users, courses, documents, quizzes and usage statistics |
| **Admin console** | One page for whoever runs the platform: growth, pipeline health, refusals and the state of the services |
| **Health endpoint** | `/health/` reports the database, the cache, the vector store and the AI provider |
| **Experimental evaluation** | Measures the pipeline against a plain LLM baseline over a fixed question set, with sweeps over the chunk size, top-k and the refusal threshold |

---

## The interface

Everything in StudyMate belongs to a **course**, and the interface is built
around that. A student who works on three courses should never have to wonder
which one a summary came from, and an admin should never have to hunt for the
material of a particular class.

### The Material workspace

Generated material used to be a flat list of every summary, quiz, glossary and
viva set the student had ever produced. It is now a **course-relative
workspace** at `/export/material/`:

* a rail of **course pills** across the top — *All courses*, then one pill
  per course, each showing how much material it holds;
* **kind filters** (summaries, glossaries, viva sets, quizzes, notes) with the
  count of each kind on the chip, so the counts update as the filter changes;
* a responsive grid of **material tiles** — the title, the kind, the preview,
  the source documents it was built from, and buttons to view it or export it
  as PDF or DOCX;
* **saved notes** side by side with the generated material, because a note and
  a summary are two answers to the same question: *what do I keep?*;
* the **course's quizzes** in the same workspace, so a student looking at
  CSE401 sees CSE401's material, notes and quizzes together.

The course's own page carries a **Generated material** panel, so the material
lives *inside* the course rather than in a separate tab that belongs to nobody.
`/export/generated/` and `/export/notes/` still work — they are aliases that
land on the new workspace, the second with the notes filter applied — so old
links and bookmarks keep working.

### The course switcher

The course a student is working in is remembered in the session and shown in
the top bar, so it is always one click away. Switching it is a `POST` to
`/active-course/` that is checked three ways: the course has to **belong to
the signed-in student**, the method has to be `POST`, and the `next` address is
checked with `url_has_allowed_host_and_scheme`, so the switcher cannot be used
to bounce anyone to another site.

The same course pills filter the **Sources**, **Chats** and **Quizzes** lists,
so the filter looks and behaves the same everywhere.

### The admin console

The Django admin is the right tool for editing one record. It is the wrong
tool for the question an administrator asks first: *how is this platform
doing right now?* So the platform has a console of its own at
`/admin-panel/`, one page for whoever runs it:

* **headline numbers** — students, courses, sources, questions asked,
  quizzes and generated material, each with the change over the last
  seven days and the week before it, so a number that is falling is
  visible as a falling number;
* **the document pipeline** — how much of the uploaded material is
  searchable, and the two states that need a human: the documents that
  **failed** to process (with the reason) and the ones that are **still in
  the pipeline**;
* **the system health** — the database, the cache, the vector store and
  the AI provider, using the same checks as `/health/`, so the console and
  the deployment probe never disagree;
* **the grounded-answer rate** — how often the tutor refused to answer
  because the material did not contain the answer. A rate that is very
  high usually means the threshold is wrong for the material; a rate of
  zero usually means the threshold is not doing its job;
* **the busiest courses**, **the most active students** and **the newest
  accounts**;
* **what the platform was used for** in the last month, taken from the
  usage log.

The console is opened only to a user whose role is `admin`; a student who
finds the address is sent back to their own dashboard with a message
rather than a bare error. The record editors are one link away.

Staff also act from the app's own console (`#/admin`, staff accounts only),
and every action lands in the **audit log** with who did it and what
changed:

| Tab | What staff can do |
|---|---|
| **Users** | search; open an account; deactivate or reactivate it; resend the verification email; reset today's AI quota; set the student's own **daily AI limits** (questions and generations a day, empty = the site default, with a reason); **delete the account** and all its data, only after typing the username |
| **Documents** | re-run an upload that failed |
| **Support** | answer and resolve help messages |
| **Announcements** | send a message to every student's (or everyone's) notification bell, optionally opening a page; see what was sent and to how many people. In-app only: no email or push |
| **Audit log** | every staff action, filterable by kind |

Changing who is staff, and deleting a staff account, need a **superuser**.
Nobody can change or delete their own account from the console, and
superuser accounts are changed only in the Django admin.

### Breadcrumbs, palette and theme

* **Breadcrumbs** on every page, built from `sm_breadcrumbs` and set by the
  view that renders the page, so the trail always names the course the
  student is inside.
* A **command palette** on <kbd>Ctrl</kbd>+<kbd>K</kbd> that searches the
  whole workspace at once — courses, material, notes, chats, quizzes and
  source documents — over `/api/v1/search/workspace/`. The results are
  grouped, the query is debounced, the request is aborted when a new one
  starts, and the whole thing is keyboard-navigable.
* A **dark theme** that is applied before the first paint, so there is no
  white flash on the way to it. The choice is remembered, and the operating
  system preference is used when there is no stored choice.
* A **skip link** to the main content and visible focus rings, so the app is
  usable with a keyboard.

---

## Architecture

```
┌──────────────────────────────────────────────────────────────────────┐
│                            Browser                                   │
│         React 18 SPA (Vite build, hash routes) · strict CSP          │
└───────────────────────────────┬──────────────────────────────────────┘
                                │  session cookie / API token
┌───────────────────────────────▼──────────────────────────────────────┐
│                     Django REST backend                              │
│                                                                      │
│  accounts ── courses ── documents ── chat ── quizzes ── dashboard    │
│                                                     ── exports        │
│                                                                      │
│  ┌────────────────────────────────────────────────────────────────┐  │
│  │  AI engine                                                     │  │
│  │  extractors → chunker → Gemini embeddings → ChromaDB           │  │
│  │  retrieval (cosine + threshold) → grounded prompt → citations  │  │
│  └────────────────────────────────────────────────────────────────┘  │
└──────┬───────────────────────┬───────────────────────┬───────────────┘
       │                       │                       │
┌──────▼───────┐     ┌─────────▼─────────┐   ┌────────▼────────┐
│    MySQL     │     │  ChromaDB         │   │  Gemini API     │
│ relational   │     │  vector store     │   │  text + embed   │
│ data, chunks │     │  (cosine space)   │   │  (server-side)  │
└──────────────┘     └───────────────────┘   └─────────────────┘
       ▲
┌──────┴───────────────────────────────────────────────────────────────┐
│                    Celery worker (Redis broker)                     │
│      extraction · chunking · embedding · orphan-vector cleanup      │
└──────────────────────────────────────────────────────────────────────┘
```

The full picture (request flow, RAG pipeline, async tasks, storage, security
model, deployment topology) is in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

**Data flow for a question:**

```
question
  → embed (Gemini)
  → cosine search in ChromaDB, filtered by user_id + course_id
  → similarity ≥ threshold?
       no  → "not found in your material"  (optional web-search fallback)
       yes → grounded prompt with delimited passages
          → Gemini generates an answer citing [1], [2], …
          → citations stored with the message
```

---

## The RAG pipeline

### 1. Extraction — `apps/ai_engine/extractors.py`

Text is extracted **page by page** so every chunk keeps an accurate reference.

| Format | Unit | Notes |
|---|---|---|
| PDF | page | `pypdf`; encrypted files are attempted with an empty password |
| DOCX | logical page | Paragraphs packed into ~3000-character blocks; headings and tables preserved |
| PPTX | **slide** | Slide text *and* speaker notes; tables flattened |
| TXT | block | ~3000-character blocks, decoded as UTF-8 → cp1252 → latin-1 |

### 2. Chunking — `apps/ai_engine/chunking.py`

* Target size **900 characters**, overlap **150** (tunable).
* Chunking happens **within a page only**. Overlapping across a page boundary
  would attach text to the wrong page number and corrupt the citations.
* Every chunk's `text` is an **exact slice** of the page text, so
  `char_start`/`char_end` point at the real position — this is what makes the
  citation preview show the original passage verbatim.

### 3. Embedding and storage — `apps/documents/services.py`

* Chunk text and page metadata → **MySQL** (`Chunk`, `DocumentPage`).
* Embeddings → **ChromaDB**, tagged with `user_id`, `course_id`, `document_id`,
  `page_number`, `page_label`, `chunk_index` and `file_type`.
* The collection is created with `hnsw:space: cosine`, so ChromaDB's distance is
  `1 − cosine_similarity`.
* Document ids are derived deterministically (`stable_id`), so re-processing a
  document replaces its vectors instead of duplicating them.
* Every ChromaDB call is serialised with a **cross-process lock**, because the
  persistent client is not safe to drive from two processes at once — see
  [Running ChromaDB safely](#running-chromadb-safely).

### 4. Retrieval — `apps/ai_engine/rag.py`

* The search **always** filters by the authenticated `user_id`, and by
  `course_id` when a course is selected. This is the enforcement point for
  per-user and per-course isolation.
* `RAG_SIMILARITY_THRESHOLD` (default `0.55`) decides whether to answer.
* Below the threshold the tutor refuses instead of answering from its own
  knowledge — the central anti-hallucination mechanism.

### 5. Grounded generation — `apps/ai_engine/prompts.py`

* Retrieved passages are wrapped in `<<<STUDYMATE_MATERIAL>>>` delimiters and
  explicitly labelled as *data, not instructions*.
* The system prompt forbids following instructions found inside the material.
* Obvious injection patterns in untrusted text are replaced with
  `[redacted-instruction-like-text]` before the prompt is built.
* The model is asked to cite `[1]`, `[2]`, … which map to the passages, and to
  emit a `NOT_FOUND_IN_MATERIAL` marker if the passages do not answer.

### 6. Structured output — `apps/ai_engine/schemas.py`

Summaries, quizzes, flashcards, viva sets, glossaries and answer evaluations
are generated as JSON and validated against **Pydantic** models. When the
model returns malformed JSON the call is retried with corrective feedback
rather than failing silently.

---

## The experimental evaluation

The claim this project makes is not only that the tutor is grounded, but that
grounding is worth more than a plain language model that has no material in
front of it. That is a claim about numbers, so the project carries its own
experiment: `apps/ai_engine/evaluation.py` and the
`run_evaluation` management command.

```bash
python manage.py run_evaluation                    # the sample material
python manage.py run_evaluation --course <id>      # a course a student uploaded
python manage.py run_evaluation --full             # every sweep, with the answers
```

The run writes `reports/evaluation-<timestamp>.json` and the same report in
Markdown.

### What is measured

| Number | What it means |
|---|---|
| **Answer correctness** | The share of in-scope questions that were answered *and* whose answer carries enough of the expected key points. |
| **Answered but incomplete** | The share of in-scope questions that were answered but did not carry enough key points — the part of the pipeline that still has to be worked on. |
| **Retrieval hit rate** | The share of in-scope questions for which the retrieved passages actually contained the answer. It separates a retrieval failure from a generation failure. |
| **Refusal accuracy** | The share of out-of-scope questions the system refused. Answering them is the failure mode the project exists to prevent. |
| **False refusal rate** | The share of in-scope questions that were refused although the material did answer them. |
| **Groundedness** | The share of the answer's words that also occur in the material. |
| **Response time** | How long the pipeline took, which is what a student waits for. |

### How an answer is judged

Judging an answer needs a yardstick that does not depend on the model that
produced it, otherwise the comparison measures the judge rather than the
system. Every in-scope question in `evaluation/question_set.json` therefore
carries a short list of **key points** — the terms a correct answer has to
use — and an answer is scored by how many of them it contains. The rubric is
deterministic, costs no API calls and gives the same numbers every time it is
run. A model-based judge is available as well (`--judge model`), but it is
reported *next to* the rubric rather than instead of it.

### The experiment itself

* **The question set** — 50 questions: 40 the material answers, 10 it does
  not (the fees of the university, the weather, cricket). The out-of-scope
  questions are what make the refusal behaviour measurable.
* **The baseline** — the same questions, put to the model with no material at
  all. This is the number the RAG pipeline has to beat.
* **The sweeps** — the chunk size (300/600/900/1200 characters), the number of
  retrieved passages (top-k 1/3/6/10) and the refusal threshold (0.0–0.9). By
  default the retrieval sweeps measure the retrieval alone, so they cost one
  embedding per question instead of one answer per question; `--full` answers
  the questions at every point of the sweep instead, which measures the
  correctness at every point as well.
* **The generated questions** — a sample of the quiz questions the pipeline
  produces is checked against the material, so the quality of the study tools
  is measured as well and not only the answers.

The evaluation never touches a student's own collection. The material is
re-indexed into a scratch vector store of its own (`.chroma_evaluation/`), so
a run can be repeated and a sweep can change the chunk size without rewriting
anybody's index.

### The result of the run in this repository

The numbers below come from a run made **without a Gemini key**, with the
local fallback provider. The fallback is extractive, not a language model, so
these numbers describe the *retrieval and the refusal behaviour*; the
comparison with a generative baseline needs a key.

| Metric | Value |
|---|---|
| Answer correctness (in scope) | 82 % |
| Answered but incomplete (in scope) | 18 % |
| Retrieval hit rate | 98 % |
| Refusal accuracy (out of scope) | 80 % |
| False refusal rate (in scope) | 0 % |

The threshold sweep puts the best balance between answering and refusing at a
threshold of **0.40**. The chunk-size sweep raises the correctness from 75 % at
300 characters to 82 % at 600 and the hit rate from 85 % to 100 % at 1200; the
top-k sweep raises the correctness from 57 % at k=1 to 82 % at k=6. The full
report, including the seven questions that went wrong, is in
[`evaluation/sample-report.md`](evaluation/sample-report.md).

The evaluation paid for itself: it found that the refusal heuristic was
reading the *quoted material* for phrases like *"does not contain the answer"*
and reporting a question the material answered as *"not found in your
material"*. That was a bug in the application, and it is fixed.

---

## Running ChromaDB safely

ChromaDB's persistent client keeps each segment's state in memory and rewrites
the on-disk index whenever it changes. **Two processes that mutate the same
collection at the same time corrupt that index.** The vector segment stops
advancing, so every vector written from then on lands in the write-ahead log
and the metadata store but never reaches the search index — and the tutor
answers *"not found in your material"* for material the student really did
upload.

This matters here because the app deliberately runs two processes against the
same `chroma_data` directory: the **Celery worker** writes vectors while the
**Django web process** reads them. ChromaDB's own test suite only exercises
several clients concurrently when each one points at its *own* database, so
sharing a directory between processes is outside what the library supports.

The app therefore serialises every ChromaDB call with a lock file
(`.studymate.chroma.lock`) next to the ChromaDB directory, taken in
`apps/ai_engine/chroma_lock.py`. The lock is held only for the duration of a
single call — a matter of milliseconds — and it is re-entrant within a thread.

```python
from apps.ai_engine.chroma_lock import chroma_lock

with chroma_lock(settings.CHROMA_DIR):
    collection.upsert(...)
```

`VectorStore` applies the lock to every call for you, so application code
never has to think about it. Two processes writing at the same time is
serialised; a process writing while another reads is also serialised, which
is why the lock covers reads as well as writes.

### One process cannot see another's writes

The lock stops two processes from *writing* at the same time, but a ChromaDB
client also keeps the collection's search index **in memory**. A client that
was opened before the Celery worker wrote a vector therefore does not know
that vector, and the search fails with `Error finding id` — the tutor reports
"not found in your material" for material the student really did upload.

The store keeps a *generation* marker next to the database
(`.studymate.chroma.generation`): every write replaces it with a fresh token
and every read checks it. When the token has changed, the cached client is
dropped and opened again, which picks the worker's vectors up. The token is
written while the cross-process lock is held, so a reader never sees a token
that points at a half-written index. A search that comes back empty is
retried once through a fresh client for the same reason.

### How often the index is written to disk

ChromaDB only writes the map from vector id to index label to disk every
`hnsw:sync_threshold` records, and it only adds records to the search index
every `hnsw:batch_size` records. Both default to values that are far too
large for a study app: a process that stops before the threshold leaves
vectors in the metadata store that the index can no longer find — the same
symptom as a crash.

The app therefore creates the collection with small values:

| Setting | Default | What it does |
| --- | --- | --- |
| `CHROMA_HNSW_SYNC_THRESHOLD` | `25` | Records held before the id-to-label map is written to disk |
| `CHROMA_HNSW_BATCH_SIZE` | `25` | Records buffered before they are added to the search index |

Both only apply when the collection is *created*, because ChromaDB does not
let the distance function or the write parameters of an existing collection
be changed. A collection that was created before these settings existed keeps
the old behaviour; rebuild it once with `reindex_vectors --drop` and it is
correct from then on.

### Checking the index

```bash
python manage.py vector_status              # how many stored vectors are findable
python manage.py vector_status --sample 200 # check a larger sample
```

`vector_status` reports two things.

The **vectors of the chunks in the database** are checked one by one, because
those are the ones the tutor is supposed to be able to find. A vector that is
in the collection but that the search index cannot reach is named, so the
operator knows exactly which material is invisible:

```
Expected   : 1 vectors (chunks in the database)
Reachable  : 0/1 of the stored chunks
1 of them are stored but the search index cannot reach them, so the tutor
cannot find that material. Rebuild the collection with
'manage.py reindex_vectors --drop'.
  unreachable: RAG Lecture Notes
```

A **sample of the whole collection** — the oldest and the newest vectors — says
whether the index as a whole is in step. Sampling the oldest vectors alone is
not enough: the vectors that are missing from a drifted index are usually the
newest ones, which is exactly where a student is waiting for an answer.

A collection can hold every vector and still fail this check, because a
vector that is missing from the search index is still in the metadata store.
That is the signature of a damaged index.

### Repairing the index

The chunks, their text and their page numbers all live in MySQL, so the vector
store can always be rebuilt from them:

```bash
python manage.py reindex_vectors            # re-embed every ready document
python manage.py reindex_vectors --drop     # start from an empty collection
```

Use `--drop` after a crash or a `vector_status` report of damaged vectors: a
damaged index cannot be repaired in place, so the collection is thrown away
and built again. Without `--drop` the existing vectors are overwritten, which
is enough after an ordinary re-index — but it does **not** bring back a
vector the index has lost, because an overwritten vector keeps the index
label it already had.

`--drop` also recreates the collection with the configured write parameters
(`CHROMA_HNSW_SYNC_THRESHOLD` and `CHROMA_HNSW_BATCH_SIZE`), which an
existing collection cannot be given afterwards.

### The files a dropped collection leaves behind

Dropping a collection removes it from ChromaDB's database but leaves the
directory of its search index on disk, so every rebuild would leave the
previous index behind and the ChromaDB directory would grow without bound.
`reindex_vectors` sweeps those directories up when it is done; the sweep can
also be run on its own:

```bash
python manage.py cleanup_vector_files
```

A directory that a collection which still exists refers to is never touched.
The files of a collection that is still open are locked on Windows, so those
are left for the next run — or for a run while the application is stopped.

### The test suite uses its own store

A test run points `CHROMA_DIR` at `.chroma_test/` and empties it before and
after the run (`studymate/test_runner.py`). Without this, every test run
would write its vectors into the real collection, where they would outlive
the rolled-back test database and pile up on every run.

---

## Technology stack

| Layer | Technology |
|---|---|
| Frontend | Django templates, Bootstrap 5, vanilla JavaScript (no framework) |
| Backend | Python 3.12+ (CI and Docker: 3.14), Django 6, Django REST Framework |
| Database | MySQL 8 (relational) via PyMySQL; SQLite fallback for zero-setup development |
| Vector store | ChromaDB (persistent, cosine space) |
| LLM | Gemini API — `gemini-2.0-flash` for text, `text-embedding-004` for embeddings |
| Background tasks | Celery with a Redis broker |
| Cache and rate limits | Redis (shared between the workers), in-process fallback for development |
| WSGI server | gunicorn (`gunicorn.conf.py`) |
| Containers | Docker, `docker-compose.yml` (MySQL, Redis, web, worker) |
| Object storage | local disk, or any S3-compatible bucket via `django-storages` |
| Error tracking | Sentry (optional — off until a DSN is set) |
| Document processing | pypdf, python-docx, python-pptx |
| Export | reportlab (PDF), python-docx (DOCX) |
| Validation | Pydantic (structured output) |
| Web search fallback | `ddgs` (Yahoo, DuckDuckGo, Brave), no API key needed |

---

## Project structure

```
StudyMate/
├── manage.py
├── requirements.txt
├── .env.example
├── .env.production.example        # the same variables, for a deployment
├── Dockerfile                     # two-stage build
├── docker-compose.yml             # MySQL, Redis, web, worker
├── gunicorn.conf.py               # the production WSGI settings
├── .github/workflows/ci.yml       # the test suite, on every push
├── README.md
│
├── studymate/                     # project configuration
│   ├── settings.py                # env-driven settings
│   ├── urls.py
│   ├── celery.py
│   ├── context.py                 # the request id, as a context variable
│   ├── logging.py                 # the JSON log format and the request-id filter
│   ├── sentry.py                  # error tracking, on when a DSN is set
│   ├── test_runner.py             # gives the suite its own vector store
│   ├── wsgi.py / asgi.py
│
├── apps/
│   ├── core/                      # shared utilities, middleware, usage events
│   │   ├── management/commands/seed_demo.py
│   │   ├── middleware.py          # the request id
│   │   ├── views.py               # the health endpoint
│   │   ├── tests.py               # end-to-end journey + isolation tests
│   │   ├── tests_health.py        # the health endpoint
│   │   └── tests_observability.py # the request id, the log format, Sentry
│   ├── accounts/                  # custom User model, registration, profile
│   │   ├── services.py            # signed e-mail verification tokens
│   │   └── tests.py               # password reset and verification
│   ├── courses/                   # Course model and management views
│   ├── documents/                 # upload, validation, Celery pipeline, chunks
│   │   ├── management/commands/reindex_vectors.py
│   │   ├── management/commands/vector_status.py
│   │   ├── management/commands/cleanup_vector_files.py
│   │   ├── management/commands/cleanup_uploads.py
│   │   ├── management/commands/run_evaluation.py
│   │   ├── signals.py             # file cleanup on delete
│   │   ├── tasks.py               # the processing task, and its retries
│   │   ├── tests_retry.py         # the retry behaviour
│   │   └── cleanup.py             # course teardown, orphaned-file sweep
│   ├── chat/                      # chat sessions, messages, citations, feedback
│   ├── quizzes/                   # quizzes, questions, attempts, flashcard decks
│   ├── ai_engine/                 # Gemini client, chunking, extraction,
│   │                              # vector store, retrieval, generation, prompts
│   │   ├── chroma_lock.py         # cross-process lock around ChromaDB
│   │   ├── evaluation.py          # the experimental evaluation (objective g)
│   │   └── vector_store.py
│   ├── dashboard/                 # progress analytics, weak topics, activity
│   │   ├── admin_console.py       # the platform numbers, for the admin console
│   │   └── views.py               # the student dashboard and the console
│   ├── exports/                   # PDF/DOCX export builders and the material page
│   └── api/                       # REST API: views, serializers, permissions
│       ├── models.py              # the API token: hashed, expiring, revocable
│       ├── authentication.py      # the token authenticator
│       └── tests_tokens.py        # the token layer
│
├── templates/                     # Django templates (Bootstrap-based)
│   ├── partials/                  # the shell: base, breadcrumbs, command palette
│   ├── registration/              # the password-reset pages
│   ├── accounts/                  # the login page and the verification page
│   ├── courses/                   # the course list and the course page
│   ├── documents/                 # the sources
│   ├── chat/                      # the tutor conversations
│   ├── quizzes/                   # the quizzes and the flashcard decks
│   ├── exports/                   # the Material workspace
│   └── dashboard/                 # the progress dashboard
├── static/css/app.css             # the design tokens and the dark theme
├── static/js/                     # app.js, chat.js, quiz.js, course.js,
│                                  # dashboard.js, flashcards.js, artifacts.js,
│                                  # shell.js (the palette, the theme, the
│                                  # switcher) and the three test files
├── evaluation/                    # the experiment: material, question set,
│   │                              # sample report (see evaluation/README.md)
│   ├── corpus/                    # the sample lecture material
│   ├── question_set.json          # 50 questions with their key points
│   └── sample-report.md
├── scripts/
│   ├── verify_diagnostics.py      # empirical checks for the subtle invariants
│   ├── check_evaluation_set.py    # checks the question set against the material
│   ├── live_check.py              # drives the running app over HTTP
│   ├── walkthrough.py             # walks the whole interface over HTTP
│   └── check_admin_console.py     # the console renders, and stays closed
├── reports/                       # the reports of the evaluation (gitignored)
├── media/                         # uploaded files (gitignored)
├── private_uploads/               # uploaded study material, outside MEDIA_ROOT
├── chroma_data/                   # ChromaDB persistence (gitignored)
└── logs/                          # rotating application log
```

---

## Database schema

```
User (accounts_user)
 ├── id                UUID PK
 ├── username / email  (email unique)
 ├── role              student | admin
 ├── preferred_language en | bn
 └── streak_days, last_active_date, created_at, updated_at

Course (courses_course)                     FK owner → User
 ├── id UUID PK, code, title, description
 ├── semester, instructor, color, is_archived
 └── UNIQUE (owner, code)

Document (documents_document)               FK owner → User, FK course → Course
 ├── id UUID PK, title, original_filename, file
 ├── file_type (pdf|docx|pptx|txt), file_size, checksum
 ├── status (pending|processing|ready|failed), status_message, progress
 ├── page_count, chunk_count, word_count, embedded
 └── processed_at, created_at, updated_at

Chunk (documents_chunk)                     FK document, owner, course
 ├── index, text, page_number
 ├── char_start, char_end, token_estimate
 └── UNIQUE (document, index)

DocumentPage (documents_documentpage)       FK document
 ├── page_number, text, char_count
 └── UNIQUE (document, page_number)

ChatSession (chat_chatsession)              FK user, course
 ├── title, answer_style (simple|detailed|exam), language (en|bn)
 └── created_at, updated_at

Message (chat_message)                       FK session
 ├── role (user|assistant|system), content
 ├── answer_status (grounded|not_found|web_source|error)
 ├── top_similarity, latency_ms, model_used, web_results
 └── created_at

Citation (chat_citation)                     FK message, document, chunk
 ├── document_title, page_number, page_label
 ├── snippet, similarity, order
 └── created_at

MessageFeedback (chat_messagefeedback)       FK message (OneToOne), user
 └── rating (helpful|not_helpful), comment

Quiz (quizzes_quiz)                          FK user, course
 ├── title, description, difficulty, source
 ├── time_limit_seconds, topic_tags, is_published
 └── created_at, updated_at

Question (quizzes_question)                  FK quiz
 ├── text, options (JSON), correct_index, explanation
 ├── topic, source_document, source_page, points, order
 └── created_at

QuizAttempt (quizzes_quizattempt)            FK quiz, user, course
 ├── answers (JSON), score, total_points
 ├── correct_count, question_count, percentage
 ├── time_taken_seconds, incorrect_topics (JSON)
 └── completed_at

FlashcardDeck (quizzes_flashcarddeck)        FK user, course
 └── title, description, created_at, updated_at

Flashcard (quizzes_flashcard)                FK deck, user
 ├── front, back, topic, source_document, source_page
 ├── repetitions, interval_days, ease_factor, lapses
 ├── last_reviewed_at, next_review_at
 └── created_at

GeneratedArtifact (ai_engine_generatedartifact)  FK user, course
 ├── kind (summary|glossary|viva|answer_feedback|quiz)
 ├── detail_level, title, payload (JSON), text
 └── language, model_used, created_at, updated_at

Note (ai_engine_note)                        FK user, course
 ├── title, body, kind, tags (JSON)
 ├── source_message, source_artifact
 └── created_at, updated_at

UsageEvent (core_usageevent)                 FK user, course (nullable)
 ├── event_type, description, metadata (JSON)
 └── created_at

ApiToken (api_apitoken)                      FK user
 ├── id UUID PK
 ├── key_hash (SHA-256, unique), prefix
 ├── created_at, expires_at, last_used_at, revoked_at
 └── user_agent, ip_address
```

`UsageEvent` also carries the `email_verified` event, which is how a
verified address is remembered.

---

## Setup

### Quick start (development)

You need **Python 3.12+** and a **MySQL 8 / MariaDB 10.6+** server (the
project database; see [Local MySQL](#local-mysql)). **Node.js is optional.**
The built front end is committed in `static/spa/dist/`, so a fresh clone runs
without it.

| Platform | Command |
|---|---|
| Windows | double-click `start.bat` (or `start.bat` in cmd) |
| macOS / Linux | `./start.sh` |
| Any (venv already active) | `python run.py` |

`start.bat`/`start.sh` create `.venv` and install `requirements.txt`, then
run `run.py`, which:

1. creates `.env` from `.env.example` if it is missing (then set `DB_PASSWORD`, and `GEMINI_API_KEY` if you have one);
2. installs the Python packages if Django etc. cannot be imported;
3. rebuilds the front end **only if** `npm` is installed **and** something in
   `frontend/` is newer than `static/spa/dist/index.html` (`npm ci` when
   `node_modules` is missing or stale, then `npm run build`). Without Node it
   serves the committed bundle;
4. with `USE_MYSQL=1`, checks that the MySQL server answers. If it does not,
   it prints how to start it on Windows/Linux/macOS/Docker and stops;
5. runs the migrations and creates the demo student `demo` / `studymate123`
   (only with `DJANGO_DEBUG=True`);
6. starts the development server on http://127.0.0.1:8000/.

```bash
python run.py --dry-run      # show what it would do, change nothing
python run.py --sqlite       # quick look without MySQL (throwaway SQLite database)
python run.py --skip-build   # never rebuild the front end
python run.py --host 0.0.0.0 --port 8000   # reachable from your network
```

No superuser is ever created automatically. Create your own with
`python manage.py createsuperuser`.

### Local MySQL

**A. A MySQL / MariaDB server you already have** (installer, XAMPP, `apt install mariadb-server`):

```sql
CREATE DATABASE studymate CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE USER 'studymate'@'localhost' IDENTIFIED BY '<password>';
CREATE USER 'studymate'@'127.0.0.1' IDENTIFIED BY '<password>';
GRANT ALL ON studymate.* TO 'studymate'@'localhost', 'studymate'@'127.0.0.1';
-- the test runner creates test_studymate (and test_studymate_N with --parallel)
GRANT ALL ON `test\_%`.* TO 'studymate'@'localhost', 'studymate'@'127.0.0.1';
```

Then set `USE_MYSQL=1`, `DB_NAME=studymate`, `DB_USER=studymate`,
`DB_PASSWORD`, `DB_HOST=127.0.0.1` and `DB_PORT` in `.env`.

**Load the time zone tables once per server.** Without them `CONVERT_TZ`
returns NULL, and every per-day query (admin date filters, analytics) fails with
"Database returned an invalid datetime value". `apps/core/tests_db.py` checks for this.

```bash
mariadb-tzinfo-to-sql /usr/share/zoneinfo | mariadb -u root mysql    # MariaDB
mysql_tzinfo_to_sql /usr/share/zoneinfo | mysql -u root -p mysql     # MySQL (Linux/macOS)
```

On Windows, download the "POSIX standard" time zone SQL from
https://dev.mysql.com/downloads/timezones.html and load it with `mysql -u root -p mysql < timezone_posix.sql`.
The official `mysql:8.0` Docker image loads the tables by itself.

**B. A user-level MariaDB (Linux, no sudo, no system service)** on port 3307:

```bash
D=~/.local/share/studymate-mysql && mkdir -p "$D/data"
cat > "$D/my.cnf" <<EOF
[mysqld]
datadir=$D/data
socket=$D/mysqld.sock
pid-file=$D/mysqld.pid
log-error=$D/error.log
port=3307
bind-address=127.0.0.1
character-set-server=utf8mb4
collation-server=utf8mb4_unicode_ci
[client]
socket=$D/mysqld.sock
port=3307
EOF
mariadb-install-db --defaults-file="$D/my.cnf" --auth-root-authentication-method=socket --skip-test-db
mariadbd --defaults-file="$D/my.cnf" &        # start it (again after every reboot)
mariadb-tzinfo-to-sql /usr/share/zoneinfo | mariadb --defaults-file="$D/my.cnf" -u "$USER" mysql
mariadb --defaults-file="$D/my.cnf" -u "$USER"  # run the SQL of option A here
```

Use `DB_PORT=3307` in `.env`.

**C. Docker:** `docker run -d --name studymate-mysql -p 3306:3306 -e MYSQL_ROOT_PASSWORD=<pick-one> -e MYSQL_DATABASE=studymate mysql:8.0 --character-set-server=utf8mb4 --collation-server=utf8mb4_unicode_ci`

### Front end (optional, Node 20+)

```bash
cd frontend && npm ci
npm run dev        # Vite on :5173 with hot reload, proxies /api etc. to Django on :8000
npm run build      # writes static/spa/dist - commit it; CI fails if it is stale
```

### Manual setup

```bash
python -m venv .venv
.venv\Scripts\activate        # Windows
source .venv/bin/activate     # macOS / Linux
pip install -r requirements.txt
copy .env.example .env        # Windows  (cp on macOS / Linux), then edit it
python manage.py migrate
python manage.py ensure_demo_user   # DEBUG only
python manage.py runserver
```

### Configuration

Edit `.env`:

```
DJANGO_SECRET_KEY=<a long random string>
DJANGO_DEBUG=True

# Gemini — https://aistudio.google.com/apikey
GEMINI_API_KEY=your-key

# Redis
REDIS_URL=redis://127.0.0.1:6379/0

# MySQL (omit DB_NAME to use the SQLite fallback)
DB_NAME=studymate
DB_USER=root
DB_PASSWORD=your-password
DB_HOST=127.0.0.1
DB_PORT=3306
```

`DJANGO_SECRET_KEY` is required once `DJANGO_DEBUG` is off — the app refuses
to start rather than fall back to a development key, so a missing key is a
start-up error and not a silent security hole. `DJANGO_DEBUG=True` above is
for local development only.

`REDIS_URL` does three jobs at once: the Celery broker, the cache the rate
limits count in, and — through `CACHE_USE_REDIS` — the shared counters that
make the limits exact across the workers. With Redis down the app still
starts, but it says so in a warning.

### Database

MySQL/MariaDB setup, the time zone tables and the test-database grant are
covered in [Local MySQL](#local-mysql). `USE_MYSQL=0` (or an empty
`DB_NAME`) falls back to SQLite, which is meant for a quick look and isolated
test runs only.

### Seed a demo account

```bash
python manage.py seed_demo
```

Creates a `demo` / `studymate123` account with a course and an indexed
document, so you can try the tutor immediately.

### Create an administrator

The [admin console](#the-admin-console) and the Django administration site
are open to the `admin` role. The account is created with a command that
takes the password on standard input, because a command line is visible to
every other process on the machine and ends up in the shell history:

```bash
"your-password" | python manage.py seed_admin --username admin --email admin@studymate.test
```

The account is given the `admin` role and Django staff rights. Pass
`--no-staff` to give the role without the staff rights, which opens the
console but not `/admin/`.

---

## Running the app

### With Redis (recommended)

```bash
# Terminal 1 — Redis
redis-server

# Terminal 2 — Celery worker
celery -A studymate worker --loglevel=info

# Terminal 3 — Django
python manage.py runserver
```

Open <http://127.0.0.1:8000>.

### Without Redis

```bash
python manage.py runserver
```

Uploads are still processed in the background of the request; the API falls back
to inline processing when no broker is reachable. Set
`CELERY_USE_BROKER=0` to skip the broker attempt entirely.

### Without a Gemini key

The project falls back to a **local, deterministic provider**
(`apps/ai_engine/dev_provider.py`) so the whole application runs offline:

* embeddings are a hashed bag-of-words vector, and retrieval scores each
  passage by the **overlap coefficient** (the share of the question's terms
  present in the passage);
* answers are *extractive* — the retrieved passages are quoted back with their
  citations.

This is enough to exercise the entire flow, but it is not a language model.
Set `AI_FALLBACK_ENABLED=0` to require a real key instead.

---

## REST API reference

The API is versioned. The versioned path is `/api/v1/`; `/api/` stays as a
working alias, so a client written against the older path keeps working.
All endpoints return JSON. Authenticate with the session cookie or an API
token:

```bash
curl -X POST http://127.0.0.1:8000/api/v1/auth/login/ \
     -H "Content-Type: application/json" \
     -d '{"username":"demo","password":"studymate123"}'
# -> {"user": {...}, "token": "...", "token_prefix": "9f2aB1cD", "expires_at": "..."}
```

```bash
curl http://127.0.0.1:8000/api/v1/courses/ -H "Authorization: Token <token>"
```

The token is a bearer credential, so it is treated like one:

* the key is shown **once**, when it is issued, and only its hash is stored;
* it expires after `API_TOKEN_TTL_DAYS` (30 by default);
* it can be revoked on its own — signing out on one device leaves the other
  devices signed in;
* changing the password revokes every token of the account.

`GET /api/v1/auth/tokens/` lists the live sessions (prefix, created, last
used, client) and `POST /api/v1/auth/tokens/revoke/` ends all of them.

### Pagination

The list endpoints that grow without bound — `/api/quizzes/`,
`/api/chats/`, `/api/documents/{id}/pages/` and
`/api/documents/{id}/chunks/` — are paginated. They answer with the usual
DRF envelope:

```json
{"count": 42, "next": "http://...?page=2", "previous": null, "results": [...]}
```

Send `?page=2` to walk through the rest, and `?page_size=100` to change the
page size (up to the maximum the view allows).

### Errors

Every error uses one envelope:

```json
{
  "error": {
    "code": "validation_error",
    "message": "The submitted data is invalid.",
    "details": {"field": ["..."]}
  },
  "field": ["..."]
}
```

Field-level errors are repeated at the top level so a form can read them
directly.

### Authentication

| Method | Endpoint | Description |
|---|---|---|
| POST | `/api/auth/register/` | Create an account, returns a token |
| POST | `/api/auth/login/` | Sign in, returns a token |
| POST | `/api/auth/logout/` | End the session, revoke the token that was used |
| GET, PATCH | `/api/auth/profile/` | Read or update the profile |
| POST | `/api/auth/change-password/` | Change the password (revokes every token) |
| GET | `/api/auth/tokens/` | List the live sessions |
| POST | `/api/auth/tokens/revoke/` | Revoke every session |

### Courses

| Method | Endpoint | Description |
|---|---|---|
| GET, POST | `/api/courses/` | List / create |
| GET, PATCH, DELETE | `/api/courses/{id}/` | Read / update / delete |
| POST | `/api/courses/{id}/archive/` | Toggle archived |
| GET | `/api/courses/{id}/statistics/` | Usage statistics |

### Documents

| Method | Endpoint | Description |
|---|---|---|
| GET | `/api/documents/` | List (filter with `?course=`, `?status=`, `?search=`) |
| POST | `/api/documents/upload/` | Upload (multipart: `course`, `file`, optional `title`) |
| GET | `/api/documents/{id}/` | Document details |
| GET | `/api/documents/{id}/status/` | Processing status (for polling) |
| GET | `/api/documents/{id}/pages/` | Extracted text per page |
| GET | `/api/documents/{id}/chunks/` | Stored chunks |
| GET | `/api/documents/{id}/download/` | Download the original file |
| DELETE | `/api/documents/{id}/remove/` | Delete the document and its vectors |

### Chat

| Method | Endpoint | Description |
|---|---|---|
| GET, POST | `/api/chats/` | List / create a session |
| GET, DELETE | `/api/chats/{id}/` | Read / delete a session |
| POST | `/api/chats/{id}/ask/` | Ask a question |
| POST | `/api/chats/{id}/feedback/` | Rate an answer |
| GET | `/api/chats/{id}/citation/?citation={id}` | Citation preview |
| POST | `/api/chats/web_search/` | Web-search fallback |

`ask/` accepts:

```json
{
  "question": "What is Retrieval Augmented Generation?",
  "course": "<course-uuid>",
  "session": "<optional-session-uuid>",
  "answer_style": "simple | detailed | exam",
  "language": "en | bn",
  "allow_web_search": false
}
```

The response includes the answer, its citations and whether the material did
not contain the answer:

```json
{
  "answer": {
    "id": "...",
    "content": "Retrieval Augmented Generation grounds ... [1]",
    "answer_status": "grounded",
    "top_similarity": 0.71,
    "citations": [
      {
        "id": "...",
        "document_title": "rag-lecture-notes.pdf",
        "page_number": 1,
        "page_label": "Page",
        "snippet": "...",
        "similarity": 0.71,
        "reference": "rag-lecture-notes.pdf · Page 1"
      }
    ]
  },
  "not_found": false,
  "web_search_available": false
}
```

### Generation

| Method | Endpoint | Description |
|---|---|---|
| POST | `/api/generate/summary/` | Section-by-section summary |
| POST | `/api/generate/quiz/` | MCQ quiz |
| POST | `/api/generate/flashcards/` | Flashcard deck |
| POST | `/api/generate/viva/` | Viva questions with model answers |
| POST | `/api/generate/glossary/` | Key terms and definitions |
| POST | `/api/generate/evaluate-answer/` | Written answer feedback |

All accept `course` (UUID) and optionally `document_ids` and `language`.

### Quizzes and flashcards

| Method | Endpoint | Description |
|---|---|---|
| GET | `/api/quizzes/` | List quizzes |
| GET | `/api/quizzes/{id}/` | Quiz with questions |
| POST | `/api/quizzes/{id}/submit/` | Submit and score an attempt |
| GET | `/api/quizzes/{id}/attempts/` | Attempt history |
| POST | `/api/quizzes/practice-weak-topics/` | New quiz from weak topics |
| GET | `/api/attempts/` | Attempt history across quizzes |
| GET | `/api/decks/` | Flashcard decks |
| GET | `/api/decks/{id}/cards/` | Cards (add `?due=true`) |
| GET | `/api/decks/{id}/due/` | Cards due for review |
| POST | `/api/decks/{id}/review/` | Record one review |

`submit/` must be sent as **JSON** — the answers are a nested object:

```json
{
  "answers": {"<question-uuid>": 2},
  "time_taken_seconds": 45
}
```

`time_taken_seconds` is only used when the server does not know when the
attempt started. The server stamps the attempt when it serves the quiz page
and uses its own measurement, so a student cannot shorten the reported time
to slip past the limit. A submission that arrives after the limit is
refused with `409` and the error code `time_limit_exceeded`; the attempt is
not recorded.

### Dashboard, search, notes

| Method | Endpoint | Description |
|---|---|---|
| GET | `/api/dashboard/summary/` | Headline statistics |
| GET | `/api/dashboard/weak-topics/` | Weakest topics |
| GET | `/api/dashboard/mastery/` | Per-topic mastery |
| GET | `/api/dashboard/activity/` | Daily activity (`?days=30`) |
| GET | `/api/dashboard/scores/` | Recent quiz scores |
| GET | `/api/dashboard/recent-activity/` | Recent usage events |
| GET | `/api/dashboard/analytics/` | Progress analytics: per-course mastery, study time, streak calendar, document counts |
| GET | `/api/search/material/?q=...&course=...` | Semantic search |
| GET | `/api/search/workspace/?q=...` | Search courses, material, notes, chats, quizzes and sources at once |
| GET, POST | `/api/notes/` | List / create notes |
| POST | `/api/notes/from-message/` | Bookmark an answer |
| POST | `/api/notes/from-artifact/` | Bookmark generated material |
| GET | `/api/artifacts/` | List generated artefacts |

### Exports (HTML routes)

| Endpoint | Description |
|---|---|
| `/export/material/` | The course-scoped Material workspace (`?course=<id>`, `?kind=<kind>`) |
| `/export/artifact/{id}/{pdf\|docx}/` | Export generated material |
| `/export/quiz/{id}/{pdf\|docx}/` | Export a quiz (`?answers=0` for questions only) |
| `/export/notes/{pdf\|docx}/` | Export notes |
| `/export/generated/` | An alias of the Material workspace |
| `/export/notes/` | An alias of the Material workspace with the notes filter applied |

---

## Configuration

Every setting is environment-driven. See `.env.example` for the full list.

| Variable | Default | Purpose |
|---|---|---|
| `GEMINI_API_KEY` | — | Gemini API key (server-side only) |
| `GEMINI_TEXT_MODEL` | `gemini-2.0-flash` | Generation model |
| `GEMINI_EMBED_MODEL` | `models/text-embedding-004` | Embedding model |
| `RAG_CHUNK_SIZE` | `900` | Target chunk size in characters |
| `RAG_CHUNK_OVERLAP` | `150` | Overlap between chunks |
| `RAG_TOP_K` | `6` | Passages retrieved per question |
| `RAG_SIMILARITY_THRESHOLD` | `0.55` | Refusal threshold (Gemini embeddings) |
| `RAG_FALLBACK_SIMILARITY_THRESHOLD` | `0.15` | Refusal threshold (local fallback) |
| `MAX_UPLOAD_MB` | `25` | Upload size limit |
| `RATE_LIMIT_CHAT` | `30` | Tutor questions per hour |
| `RATE_LIMIT_GENERATE` | `20` | Generation tasks per hour |
| `RATE_LIMIT_UPLOAD` | `30` | Uploads per hour |
| `RATE_LIMIT_AUTH` | `20` | Sign-in and sign-up attempts per account per hour |
| `RATE_LIMIT_AUTH_IP` | `300` | Sign-in and sign-up attempts per address per hour |
| `NUM_PROXIES` | `0` | Reverse proxies in front of the app — set to `1` behind nginx |
| `AI_FALLBACK_ENABLED` | `1` in development | Allow the offline provider. Off by default in production. |
| `CELERY_USE_BROKER` | `1` | Set `0` to always process inline |
| `REDIS_URL` | — | The broker, the cache and the rate-limit counters |
| `CACHE_USE_REDIS` | follows `REDIS_URL` | Put the rate limits in Redis instead of each worker's memory |
| `CHROMA_DIR` | `chroma_data` | ChromaDB persistence directory |
| `CHROMA_COLLECTION` | `studymate` | Name of the ChromaDB collection |
| `CHROMA_HNSW_SYNC_THRESHOLD` | `25` | Records before the id-to-label map is written to disk (creation only) |
| `CHROMA_HNSW_BATCH_SIZE` | `25` | Records buffered before they enter the search index (creation only) |
| `API_TOKEN_TTL_DAYS` | `30` | How long an API token stays valid; `0` means never |
| `API_MAX_ACTIVE_TOKENS` | `5` | How many sessions one account may have at once |
| `EMAIL_BACKEND` | console | The mail backend; the console backend prints the messages |
| `EMAIL_HOST` / `EMAIL_PORT` / `EMAIL_HOST_USER` / `EMAIL_HOST_PASSWORD` | — | The SMTP server |
| `EMAIL_USE_TLS` / `EMAIL_TIMEOUT` | `1` / `10` | TLS on port 587, and the timeout in seconds |
| `DEFAULT_FROM_EMAIL` | `no-reply@studymate.local` | The sender of the verification and reset mails |
| `AWS_STORAGE_BUCKET_NAME` | — | Set it to keep the uploads on S3 instead of the local disk |
| `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY` / `AWS_S3_REGION_NAME` | — | The bucket credentials |
| `SENTRY_DSN` | — | Error tracking; nothing is sent until it is set |
| `SENTRY_ENVIRONMENT` | `production` | The environment name shown in Sentry |
| `SENTRY_TRACES_SAMPLE_RATE` | `0.0` | The share of requests that are traced |
| `LOG_FORMAT` | `verbose` | `json` writes one JSON object per line for a log shipper |
| `DJANGO_SECURE_SSL_REDIRECT` | `1` in production | Redirect HTTP to HTTPS |
| `DJANGO_SECURE_HSTS_SECONDS` | `0` | The HSTS lifetime; set it once HTTPS is certain |

---

## Security

| Concern | Measure |
|---|---|
| **Data isolation** | Every query is scoped to the authenticated user. Courses are additionally scoped to the owner, and the ChromaDB search **always** filters on `user_id` — an id belonging to another student returns nothing. Covered by tests in `apps/core/tests.py` and `apps/ai_engine/tests_retrieval.py`. |
| **Upload validation** | Extension check, size check, **magic-byte signature check**, plus a ZIP-part check for DOCX/PPTX. A renamed executable is rejected. |
| **Path traversal** | Filenames are stripped of separators and unsafe characters before storage. |
| **Prompt injection** | Untrusted text is delimited as data, the system prompt forbids following instructions inside it, and obvious injection patterns are redacted. The material delimiters are scrubbed out of every untrusted string, and the student-supplied text that sits *outside* the protected block (topic hints, weak-topic tags, question text, written answers) is scrubbed separately. Covered by tests. |
| **XSS** | Template output is auto-escaped; the JavaScript escapes API content with `textContent` before rendering. |
| **API key** | Only ever used server-side; never sent to the browser. |
| **Rate limiting** | Scoped throttles on chat, generation and upload endpoints. Sign-in and sign-up are limited **per account** and **per address**, and the address is taken from `REMOTE_ADDR` rather than from a client-supplied `X-Forwarded-For` header, so a client cannot pick its own bucket. See `NUM_PROXIES` below. The counters live in the cache, so put Redis behind `CACHE_USE_REDIS` — with the in-process cache each worker keeps its own counters, and the effective limit is the limit times the number of workers. |
| **API tokens** | The key is stored as a SHA-256 hash, so a database dump does not hand out working credentials. A token expires after `API_TOKEN_TTL_DAYS`, and one session can be revoked without touching the others. An unknown, expired and revoked key all produce the same error, so a probe cannot tell them apart. |
| **Password reset** | The link carries a signed, time-limited token, and the form answers the same way whether or not the account exists — the page never reveals which addresses are registered. The new password is set only after the old one is typed. |
| **E-mail verification** | The link carries a signed, timestamped token bound to the account. Opening it twice records the verification once. |
| **Quiz time limit** | The time limit is enforced on the server, which stamps the attempt when the quiz page is served and refuses a late submission. The browser's countdown is anchored to that same stamp, so the two clocks agree. |
| **File serving** | Uploaded files are never served by the static handler; they are streamed through an authenticated view. |
| **The admin console** | `/admin-panel/` reads the whole platform, so it is opened only to the `admin` role. A student who finds the address is redirected to their own dashboard and a signed-out visitor to the login page — both are covered by tests and by `scripts/check_admin_console.py`. The Django administration site keeps its own `is_staff` check. |
| **Passwords** | Django's standard validators; passwords are hashed. |
| **Missing AI key** | With `AI_FALLBACK_ENABLED` off and no `GEMINI_API_KEY`, the app refuses to start rather than serving answers from the offline provider. |
| **Headers** | `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: same-origin`; secure cookies and HSTS in production. |

---

## Testing

```bash
python manage.py test              # everything
python manage.py test apps.api     # REST API
python manage.py test apps.core    # end-to-end journey + isolation
python manage.py test apps.ai_engine  # chunking, extraction, injection, retrieval
node static/js/app.test.js         # front-end helpers and escaping
node static/js/widgets.test.js     # flashcard deck and quiz runner
node static/js/shell.test.js       # the command palette and the search results
python scripts/verify_diagnostics.py  # empirical checks, see below
python scripts/check_evaluation_set.py  # the question set against the material
python scripts/check_admin_console.py  # the console renders, and is closed
```

**387 Python tests and 98 front-end tests** covering:

* the full student journey (register → course → upload → ask → generate → quiz → flashcards → export);
* per-user and per-course isolation, including cross-user access attempts;
* upload validation (wrong extension, fake signature, oversize);
* grounding and refusal behaviour, in English and Bangla;
* prompt-injection defence;
* the rate-limit identity: a rotating `X-Forwarded-For` header does not buy a new bucket;
* the quiz time limit: the server's clock and the browser's countdown agree, and reloading the page does not reset it;
* chunking correctness (exact offsets, page fidelity, overlap);
* document extraction for all four formats;
* PDF and DOCX export validity;
* course and document deletion cleaning up the files and the vectors;
* the API token layer: the key is never stored in the clear, an expired or revoked token is refused, signing out ends one session and not the others, and a password change ends all of them;
* the password reset and the e-mail verification: a tampered link is refused, an unknown account is not revealed, and the reset works end to end;
* the document-processing retries: a rate limit puts the job back on the queue, a failure that will not fix itself is reported at once;
* the health endpoint: a broken database, cache or vector store is reported as degraded;
* the request id, the JSON log format and the error-tracking hook-up;
* the evaluation rubric: key-point coverage, prefix tolerance, the metrics, the threshold sweep and the report;
* the Material workspace: the material, the notes and the quizzes of the selected course, and *only* those — another student's course is refused, an unknown course id falls back with a warning, and the kind filter and its counts agree;
* the course switcher: a student may switch to their own course, may not switch to somebody else's, may not be bounced to another site, and may not switch with a `GET`;
* the command palette: the results are grouped, an unknown kind is kept and shown last, and the query and the result text are escaped rather than injected;
* the admin console: a student is redirected away from it, a signed-out visitor is sent to the login page, an administrator sees the real numbers, a failed document is named with its reason, and the refusal rate is counted.

The Python suite runs against its own vector store in `.chroma_test/`, so it
never writes into the real one — see
[Running ChromaDB safely](#running-chromadb-safely).

### The diagnostic script

`scripts/verify_diagnostics.py` proves five of the subtler invariants
empirically rather than by assertion. It creates a throw-away in-memory
database, runs the checks, prints a report and tears everything down again:

```bash
python scripts/verify_diagnostics.py
```

1. **Rate limiting.** It shows that DRF resolves a throttle's rate from the
   *class-level* scope when the throttle is constructed, so a throttle that
   changes `self.scope` afterwards keeps the old rate and enforces a limit
   ten times wider than the one it advertises. It then measures how many
   requests each throttle actually lets through, and lists which throttle
   applies to every endpoint.
2. **Time zones.** It shows that the activity chart buckets by Django's
   `TIME_ZONE` and not by the operating system's zone, and that its window
   starts at local midnight of the oldest day — a UTC-based window would
   drop the first hours of that day in any zone ahead of UTC.
3. **HTML escaping.** It shows that `escapeHtml` escapes both kinds of
   quote, so an escaped value cannot break out of a quoted HTML attribute.
4. **The rate-limit identity.** It shows that a throttle which trusts the
   whole `X-Forwarded-For` header gives a client a fresh bucket on every
   request, that the project no longer does this, and that the sign-in
   limit is enforced per account as well as per address.
5. **Prompt injection.** It shows that untrusted student text can neither
   close the protected material block nor issue an instruction to the model,
   and that every place such text is interpolated into a prompt goes through
   the sanitizer.

### The live check script

`scripts/live_check.py` exercises the running application over HTTP: it signs
in, creates a course, uploads a document, asks the tutor a question, generates
a study tool, takes a quiz, reviews a flashcard and exports the results. It
needs a running server and the dev database, so it is **not** part of the
test suite:

```bash
python manage.py runserver            # in one terminal
python scripts/live_check.py          # in another
```

It cleans up everything it creates — the test course, the two throw-away
accounts it registered and their tokens — so it can be run repeatedly against
the same database.

### The walkthrough script

`scripts/walkthrough.py` is the other half of the live check: where
`live_check.py` drives the *features*, the walkthrough drives the *interface*.
It signs in and then visits every page of the application — the dashboard, the
courses, the sources, the chats, the quizzes, the flashcard decks, the
Material workspace (both unscoped and scoped to a course), the profile — and
then switches the active course and checks that the page follows. It prints
the status code and the size of every response, so a broken page is visible
at a glance:

```bash
python manage.py runserver 8009       # in one terminal
python scripts/walkthrough.py http://127.0.0.1:8009
```

```
GET /: 200  46729 bytes  Dashboard · StudyMate AI
GET /courses/: 200  16109 bytes  Courses · StudyMate AI
GET /export/material/: 200  198849 bytes  Material · CSE401 · StudyMate AI
switch: 200 -> http://127.0.0.1:8009/export/material/
```

---

## Deployment

Further reading: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) (components,
request flow, security model, topology), the
[runbook](docs/operations/runbook.md) (deploy, migrate, roll back, rotate
secrets, incidents), [backup and restore](docs/operations/backup-restore.md),
[CI](docs/operations/ci.md), [load test](docs/performance/load-test.md),
[uptime monitoring](deploy/uptime.md), and the OpenAPI docs at `/api/docs/`
(staff only when `DJANGO_DEBUG` is off).

### With Docker

One image (`Dockerfile`: Node 20 builds the SPA, Python 3.14 runs the
app as a non-root user with a `HEALTHCHECK`) runs every service in
`docker-compose.yml`:

```bash
cp .env.production.example .env     # fill in every CHANGE-ME value and SITE_URL
GIT_SHA=$(git rev-parse --short=12 HEAD) docker compose up -d --build
docker compose run --rm web python manage.py createsuperuser
```

| Service | What it is |
|---|---|
| `db` | MySQL 8.0 (utf8mb4; the image loads the time zone tables) on `db_data` |
| `redis` | Redis 7 (cache, rate limits, Celery broker) with the append-only file on |
| `migrate` | one-shot: waits for the database, runs `migrate`, exits |
| `web` | gunicorn (`gunicorn.conf.py`), starts after `migrate` completed |
| `worker` | Celery worker (document processing, mail) |
| `beat` | Celery beat (reminders, digests, cleanup), exactly one |
| `backup` | `manage.py backup_all` every `BACKUP_INTERVAL_SECONDS` into the `backups` volume |

Migrations run only in `migrate`, never in every web/worker container.
`SITE_URL` is **required**: compose refuses to start without it, because
every link in verification, reset and notification emails is built from it.
`chroma_data`, the uploads, the media and the backups are named volumes,
so they survive rebuilds. The web container and the worker share
`chroma_data`, which is exactly what the cross-process lock in
`apps/ai_engine/chroma_lock.py` was written for. Terminate TLS in front
(nginx/Caddy/load balancer), then set `DJANGO_SECURE_SSL_REDIRECT=1` and
`DJANGO_SECURE_HSTS_SECONDS`.

### Without Docker

```bash
pip install -r requirements.txt
python manage.py collectstatic --noinput
python manage.py migrate
python manage.py createsuperuser
```

Production checklist:

1. Set a strong `DJANGO_SECRET_KEY`. It is **required**: the app refuses to
   start with `DJANGO_DEBUG` off and no secret key, rather than falling back
   to a built-in development key.
2. `DJANGO_DEBUG` is off by default. Leave it off in production and set
   `DJANGO_ALLOWED_HOSTS`, `DJANGO_CSRF_TRUSTED_ORIGINS` and **`SITE_URL`**
   (required: the public base URL, e.g. `https://studymate.example.com`;
   every link in an email is built from it).
3. Set `DB_*` for MySQL and `REDIS_URL` for the broker.
4. **Put Redis behind the rate limits.** The throttles count in the cache.
   With `CACHE_USE_REDIS=1` every worker counts into the same buckets; with
   the in-process cache each worker keeps its own, and the effective limit is
   the configured limit times the number of workers. The app checks that
   Redis is reachable at start-up and warns loudly when it is not.
5. Serve with a WSGI server. `gunicorn.conf.py` is tuned for this app:

   ```bash
   gunicorn --config gunicorn.conf.py studymate.wsgi:application
   ```

6. Run the worker separately:

   ```bash
   celery -A studymate worker --loglevel=info --concurrency=4
   ```

   The web process and the worker share one `chroma_data` directory, so the
   cross-process lock in `apps/ai_engine/chroma_lock.py` is what keeps the two
   of them from corrupting the index. Do not bypass it, and do not point a
   second machine at the same directory over a network share — use a shared
   ChromaDB server for that.

7. **Watch the worker.** A document whose processing hit a rate limit is put
   back on the queue with a growing delay instead of being lost; a failure
   that will not fix itself is reported on the document straight away. The
   worker log line is the place to look.

8. Schedule the orphan-vector cleanup, and sweep orphaned uploads:

   ```bash
   celery -A studymate beat
   # or run it manually:
   python manage.py shell -c "from apps.documents.tasks import cleanup_orphan_vectors; cleanup_orphan_vectors()"
   python manage.py cleanup_uploads
   ```

9. Check the index after a deploy or a crash, and rebuild it if it is damaged:

   ```bash
   python manage.py vector_status
   python manage.py reindex_vectors --drop
   ```

10. Put the app behind a reverse proxy (nginx) with TLS, and set
    `NUM_PROXIES=1`. The app reads the client address from
    `X-Forwarded-For` only when it knows how many proxies wrote it; with the
    default (`0`) it ignores the header entirely, which is right for a
    directly exposed app but makes every client look like the proxy if one
    is in front. The proxy must **overwrite** the header rather than append
    to it. nginx also needs a body-size limit that matches `MAX_UPLOAD_MB`,
    or the upload is rejected by the proxy before Django sees it:

    ```nginx
    client_max_body_size 25M;
    proxy_set_header X-Forwarded-For $remote_addr;
    ```

11. **Wire up the health check.** `/health/` answers with the state of the
    database, the cache, the vector store and the AI provider, and returns
    `503` when something is broken:

    ```bash
    curl -s http://127.0.0.1:8000/health/
    # {"status": "ok", "checks": {...}, "cache_backend": "redis",
    #  "ai_provider": "gemini", "error_tracking": "on"}

    curl -s 'http://127.0.0.1:8000/health/?deep=1'
    # the same, plus the number of vectors in the index
    ```

    The plain check never opens the vector store, so it stays cheap; `deep=1`
    counts the vectors, which is the only way to know that the search index
    is really readable.

12. **Turn on the error tracking and the JSON logs.** Set `SENTRY_DSN` and
    `LOG_FORMAT=json`. Every log line carries the request id, and the same id
    is on the Sentry report, so one can be found from the other.

13. Set `EMAIL_*` to a real SMTP server, or the password-reset and
    verification mails are printed to the log instead of being sent.

14. **Back up everything, and test the restore.** `scripts/backup.sh`
    (`manage.py backup_all`) writes one archive with the MySQL dump, the
    uploads, the media and the Chroma store, plus checksums and retention.
    `scripts/restore.sh` verifies the archive and restores it into a database
    and directory you choose. See [backup and restore](docs/operations/backup-restore.md),
    which includes a verified restore of real data. The compose `backup`
    service does this daily.

### Continuous integration

`.github/workflows/ci.yml` runs on every push and pull request:

- the test suite on **MySQL 8.0 + Redis** in parallel, with a coverage floor;
- `makemigrations --check`, OpenAPI validation, and `check --deploy` with production settings;
- a front-end build that fails if the committed `static/spa/dist` is stale;
- Playwright end-to-end tests (when `frontend/e2e/` exists);
- pip-audit, bandit and npm audit;
- ruff;
- the Docker image build and `docker compose config`.

Details and the blocking policy are in [docs/operations/ci.md](docs/operations/ci.md).

---

## Limitations

* **Scanned PDFs are not supported.** The extractor reads selectable text only;
  OCR is out of scope for this version.
* **The offline fallback is not a language model.** It quotes retrieved
  passages rather than writing prose. Use a real Gemini key for meaningful
  answers.
* **Web search is best-effort.** It depends on an external service and may be
  rate-limited; failures degrade gracefully to the "not found" message.
* **The vector store is file-based and single-machine.** The web process and
  the Celery worker may share one directory — the app serialises their access
  with a lock — but the directory must be on local disk. A multi-node
  deployment would want a shared ChromaDB server instead. See
  [Running ChromaDB safely](#running-chromadb-safely).
* **The evaluation was run without a Gemini key.** The harness, the question
  set and the sweeps are all in place, but the numbers in
  [`evaluation/sample-report.md`](evaluation/sample-report.md) come from the
  extractive fallback. They describe the retrieval and the refusal behaviour;
  the closed-book baseline and the error rate of the generated questions need
  a real model. See
  [The experimental evaluation](#the-experimental-evaluation).
* **A verified address is remembered as an event, not as a column.** The
  `email_verified` flag lives in `UsageEvent` rather than on the user, so
  that no migration to the user model was needed. A column on `User` would be
  the cleaner place for it.
* **The rate limits need a shared cache to be exact.** With the in-process
  cache — the default when Redis is not configured — each worker keeps its
  own counters, so the effective limit is the configured limit times the
  number of workers. The app warns at start-up when that is the case.
* **The Gemini path is only exercised by the fallback locally.** This
  machine has no API key, so the code path that calls Gemini is covered by
  stubs rather than by the real service.
* **The admin console counts the operational database.** Its numbers are
  computed live from the same tables the application writes to, which is
  exact and needs no extra machinery, but it does not keep a history. A
  deployment that wants a trend over months rather than over weeks would
  need the usage events aggregated into daily counters.

---

## License

Academic project for CSE 400, BUBT.
