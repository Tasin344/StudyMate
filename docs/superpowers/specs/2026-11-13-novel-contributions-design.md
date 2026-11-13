# StudyMate: novel contributions (design)

Date: 2026-11-13. Status: approved for implementation (student asked to build all three).

## Why

The supervisor judged StudyMate "too simple": every feature also exists in
NotebookLM, Quizlet, Anki or ChatGPT's study mode, so the project reads as a good
combination rather than a contribution. The supervisor expects **something that
visibly does what no other app does in the live demo**. More features will not
fix that; three components that no comparable app has, each with a demo moment
and a measured result for the report, will.

## Goals

1. **Learner model on an auto-built concept map** ("why am I getting this wrong?").
2. **Self-checking tutor** ("every sentence verified against your material").
3. **Bangla-English study** ("ask in Bangla or Banglish, learn from English slides").
4. Each has (a) a demo moment that is visible within 30 seconds, (b) an offline
   evaluation with real numbers for the report, (c) tests.
5. The tutor and generation use a **free OpenRouter model** when configured.

## Non-goals

- Training our own ML models. Everything runs on the existing stack (Django,
  MySQL, Chroma, an LLM via OpenRouter or Gemini, the local fallback).
- Instructor/class dashboards, voice tutoring, mobile apps.

## Anti-goals (a failure even if it works)

- A demo that depends on a paid API, or breaks when the free model is
  rate-limited: every feature must degrade to the local fallback and still show
  its demo moment (with lower quality), and the demo course must be seeded.
- Claims in the report that were not measured. Every number comes from a script
  in the repo that anyone can rerun.
- Slower everyday use: verification and mastery updates must not delay the first
  token of a tutor answer.

## Constraints

- MySQL (MariaDB locally). Strict CSP (no CDNs, no eval). English + Bangla UI
  (every string through `t()` in both catalogs). Accessibility suite stays at 0
  violations. Free model rate limits (~20 requests/minute, daily caps).
- This machine reaches the internet only through Tor: outbound AI calls use
  `AI_HTTP_PROXY` (e.g. `socks5h://127.0.0.1:9050`) when set; production servers
  leave it empty.

## 0. AI provider: OpenRouter (shared foundation)

- New provider for the existing AI client (`apps/ai_engine`): OpenAI-compatible
  chat completions at `https://openrouter.ai/api/v1/chat/completions`, with
  streaming (SSE), JSON output for structured generation (validate with the
  existing pydantic schemas; repair/retry once), timeouts, retries with backoff
  on 429/5xx, and the request header `X-Title: StudyMate`.
- Settings: `OPENROUTER_API_KEY`, `OPENROUTER_MODELS` (comma list, sent as the
  OpenRouter `models` fallback array; default
  `nvidia/nemotron-3-ultra-550b-a55b:free,openrouter/free,google/gemma-4-31b-it:free`),
  `AI_PROVIDER` (`auto` default: OpenRouter if its key is set, else Gemini if its
  key is set, else local), `AI_HTTP_PROXY`.
- Provider order at runtime for text generation: OpenRouter -> Gemini -> local
  fallback (when `AI_FALLBACK_ENABLED`). Embeddings stay as today (Gemini
  embeddings if a Gemini key exists, else the local embedder): OpenRouter has
  no embeddings endpoint.
- Usage accounting: record the model OpenRouter actually served (response
  `model` field) and its token usage; free models cost 0. The quota, the staff
  console and `ai_cost_report` keep working unchanged.
- Measured on this machine (2026-11-13, via Tor): Nemotron Ultra answered a
  Bangla question in good Bangla in 11 s; `openrouter/free` in 5 s; Gemma was
  rate-limited upstream. Streaming is therefore required for the tutor.

## 1. Learner model on an auto-built concept map

**Demo moment.** The student uploads material; a concept map of *that* material
appears (concepts plus "needs" arrows). They take a quiz; as each answer is
graded the map updates live (mastery colours and percentages animate). Then a
card says: "You missed 3 questions about the Calvin cycle. They all build on
the light reactions, where your mastery is 35%. Fix that first", with a
one-click 5-minute repair session (a short quiz + the right flashcards + the
reader at the right page). No other study app infers prerequisite root causes
from the student's own material.

**How.**
- New app `apps/learner`: `Concept` (course, name, normalized key, description,
  source document/page, embedding-free aliases), `ConceptEdge` (prerequisite ->
  dependent, weight, evidence, source llm|heuristic), `ConceptMastery` (user,
  concept, probability, evidence count, last update), `MasteryEvent` (append-only
  log of observations: source quiz|flashcard|tutor|hint, correctness or score,
  before/after probability) for replay and evaluation.
- Concept extraction per document after processing (Celery task, also runnable
  by a management command): LLM structured output (concepts with short
  definitions and prerequisite pairs, grounded to chunks) with a deterministic
  fallback (key terms from the existing summaries/key_terms, prerequisite
  heuristics: definition order, "builds on/requires/uses" cues, co-occurrence
  ordering). Merge across documents of a course by normalized name and aliases.
- Linking items to concepts: questions and flashcards get concept links
  (by topic/term match, falling back to similarity), stored as M2M.
- Knowledge tracing: Bayesian Knowledge Tracing per (user, concept) with
  guess/slip/learn parameters (defaults from the literature, fit per course when
  enough data exists), observations from quiz answers (partial credit as a
  fractional observation), flashcard ratings (grade 1-4 mapped to correctness),
  tutor hint requests (weak negative evidence). Prerequisite propagation: a
  failure on a dependent concept lowers the *inferred* readiness of its
  prerequisites in proportion to edge weight; root-cause diagnosis ranks
  prerequisites by (low mastery x number of failed dependents x edge weight).
- Next-best-step: recommend the concept with the highest expected gain
  (low mastery, many dependents, due flashcards) and generate a repair session.
- Integration: mastery feeds the exam-prep plan weighting and the tutor's Hint
  mode (low mastery -> smaller hints, more scaffolding); the dashboard shows
  "focus next".
- UI: the knowledge map page becomes the concept map (SVG force layout written
  in-house, no chart library; accessible list view alongside the graph), live
  updates during a quiz (the quiz page shows a mini map that animates as answers
  are graded; reduced-motion respected), root-cause card, repair session.

**Evaluation (RQ1).** "Does a prerequisite-aware learner model predict the next
answer better than per-item spaced repetition?" Next-response prediction on
replayed logs (AUC, accuracy, log-loss) for: BKT with propagation, BKT without
propagation, SM-2 recall probability, per-concept running average, global
average. Data: the dev database logs plus a simulator of students with known
ground-truth mastery and prerequisite structure (also checks that root-cause
diagnosis recovers the true weak prerequisite: top-1/top-3 accuracy). Command
`manage.py evaluate_learner_model --report docs/evaluation/learner-model.md`.

## 2. Self-checking tutor

**Demo moment.** Ask the tutor a question. Each sentence of the answer gets a
chip: Supported (green), Partly supported (amber), Not in your material (red),
plus an overall grounding score. Click a sentence: the reader opens at the page
with the exact supporting sentence highlighted. Ask something the material does
not cover: the unsupported sentences are flagged in red, and "Strict mode"
regenerates the answer keeping only what the material supports. NotebookLM shows
citations but does not check them or flag unsupported claims.

**How.**
- After the answer finishes streaming (never delaying the first token), the
  server splits it into claims (sentences), finds candidate evidence sentences
  in the retrieved chunks (BM25 + embedding similarity at sentence level), and
  judges each claim: an LLM judge in one batched structured call (verdict,
  evidence sentence id, short reason) with a deterministic fallback (lexical
  and key-term coverage, number/negation consistency). Results stream as a
  follow-up SSE event and are stored in message metadata.
- Evidence highlighting: the reader accepts `?page=N&hl=<chunk or sentence id>`
  and highlights the evidence (PDF text layer for PDFs, the page text for other
  types).
- Strict mode (per chat): regenerate with only supported claims, or drop
  unsupported sentences when the model is unavailable.
- Grounding score feeds the quality metrics in the staff console.

**Evaluation (RQ2).** A labelled set (extend the existing evaluation set) of
answers with planted unsupported, contradicted and correct sentences over the
seeded material: precision/recall/F1 of "unsupported" detection for the LLM
judge and for the fallback; answer faithfulness (share of supported sentences)
with and without strict mode on real tutor answers. Command
`manage.py evaluate_verification --report docs/evaluation/tutor-verification.md`.

## 3. Bangla-English study

**Demo moment.** On a course with English slides, type (or say) a question in
Bangla, or in Banglish ("photosynthesis e chlorophyll er kaj ki?"). The tutor
shows "Searched your material for: role of chlorophyll in photosynthesis", cites
the English slide pages and answers in Bangla with the English technical terms
in brackets. Hovering a key term anywhere (reader, tutor, flashcards) shows its
Bangla explanation from an auto-built course glossary. Bengali-script documents
are searchable too. No mainstream study app handles Banglish questions over
English course material.

**How.**
- Query understanding: detect script/language (Bengali script, Banglish = Latin
  script with Bangla function words, English); translate/normalize the query to
  English with the LLM (cached), with a fallback that maps Banglish/Bangla
  function words and a course glossary of known terms; retrieve with both the
  original and the translated query and fuse (existing reciprocal-rank fusion).
- Answer language follows the question's language (or the user's preference),
  keeping technical terms in English plus the existing citation markers.
- Course glossary: per concept (reuses the learner-model concepts) an English
  term, a Bangla term/transliteration and a one-line Bangla explanation (LLM,
  cached; fallback: none, the hover just shows the English definition).
- Bengali-script material: Unicode normalization, Bengali-aware tokenization for
  BM25, sentence splitting on "।", and the quiz fallback no longer limited to
  English patterns where cheap.
- Voice input (optional, progressive): Web Speech API with `bn-BD` where the
  browser supports it; hidden otherwise.

**Evaluation (RQ3).** A set of Bangla and Banglish questions (written by us,
paired with the English source page that answers them) over the seeded
material: retrieval hit@1/hit@5 and MRR with no translation vs. translation vs.
translation + fusion; plus answer language correctness. Command
`manage.py evaluate_crosslingual --report docs/evaluation/crosslingual.md`.

## 4. Demo and report

- `manage.py seed_showcase` (DEBUG only): a showcase course ("Biology 101:
  Photosynthesis" with English slides that have a real prerequisite chain, one
  Bengali-script handout), a showcase student with a quiz history that makes
  the root-cause card meaningful, and a fixed set of questions for the demo.
- `docs/demo-script.md`: a 7-minute live demo walkthrough (what to click, what
  to say, what to do if the free model is slow), with the fallback path.
- `docs/evaluation/README.md`: the three research questions, method, results
  tables (from the scripts), limitations, threats to validity.
- E2E tests for the three demo moments (fallback provider, deterministic).

## Approaches considered

- **Contribution type.** (a) More features: rejected, does not address the
  critique. (b) One research component with evaluation only: strongest for a
  thesis but weak in a live demo. (c) **Three demo-visible components, each with
  a small rigorous evaluation** (chosen by the student; the supervisor wants
  visible novelty, the report needs measured results).
- **Learner model.** Deep knowledge tracing (needs large datasets we do not
  have), item response theory (no concept structure), **BKT + prerequisite
  propagation** (chosen: interpretable, works with little data, explains its
  diagnosis, which is the demo moment).
- **Verification.** NLI model locally (no GPU, heavy dependency), LLM self-check
  only (fails when the free model is unavailable), **LLM judge with a
  deterministic fallback** (chosen).
- **Cross-lingual retrieval.** Multilingual embeddings (needs a model download
  and re-indexing; not available offline here), **query translation + fusion**
  (chosen: works with the current index, measurable, degrades gracefully).
- **Provider.** OpenRouter free models via the `models` fallback array (chosen;
  the student supplied a key), keeping Gemini and the local fallback.

## Left to the builders

Exact prompts, parameter defaults, UI layout details within the design system,
table/field names beyond those listed, how to batch LLM calls within rate
limits, and the size of the evaluation sets (aim: 100+ simulated students,
40+ labelled tutor answers, 40+ Bangla/Banglish questions).
