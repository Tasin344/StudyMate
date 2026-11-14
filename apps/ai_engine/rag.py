"""The RAG pipeline.

This module implements the core academic claim of the project: an answer is
produced *only* from the authenticated student's own material, with page-level
citations, and the system explicitly refuses when retrieval confidence is too
low rather than hallucinating.

Flow:
    question -> embed -> cosine search (user + course filter)
             -> threshold check -> "not found" OR grounded answer
             -> optional web search fallback (clearly labelled external)
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field

from django.conf import settings

from .exceptions import AIEngineError
from .gemini_client import GeminiClient
from .language import Lexicon, QueryUnderstanding, detect_language, normalize_text, understand_query
from .prompts import (
    build_context_block,
    build_tutor_prompt,
    build_tutor_system_prompt,
    contains_injection,
    material_markers,
    new_nonce,
    sanitize_injected_text,
    strip_delimiters,
)
from .safety import scan_contexts
from .vector_store import RetrievedChunk, VectorStore

logger = logging.getLogger("studymate.ai")

#: Version of the tutor prompt template.  Bump when the prompt changes so
#: regressions can be attributed to a specific prompt.
PROMPT_VERSION = "v2"

#: Marker the model is asked to emit when the material does not answer.
NOT_FOUND_MARKER = "NOT_FOUND_IN_MATERIAL"


@dataclass
class SearchResult:
    """Outcome of a retrieval step."""

    chunks: list[RetrievedChunk] = field(default_factory=list)
    top_similarity: float = 0.0
    query_embedding: list[float] = field(default_factory=list)
    latency_ms: int = 0
    threshold: float = 0.55
    #: The question's language and the English query it was searched with.
    understanding: QueryUnderstanding | None = None

    @property
    def retrieval_query(self) -> str:
        """The English query the material was searched with ("" for English questions)."""
        return self.understanding.translated if self.understanding else ""

    @property
    def prompt_query(self) -> str:
        """The English query to show the model next to a Bengali-script question.

        A Banglish question already carries the English terms, so it needs none.
        """
        if self.understanding is None or self.understanding.language not in ("bn", "mixed"):
            return ""
        return self.understanding.translated

    @property
    def query_info(self) -> dict:
        """``{text, language, method}`` for the client and the stored trace."""
        if self.understanding is None:
            return {"text": "", "language": "en", "method": "none"}
        return self.understanding.as_dict()

    @property
    def is_confident(self) -> bool:
        return self.top_similarity >= self.threshold

    @property
    def contexts(self) -> list[dict]:
        """The chunks in the shape the prompt builder expects."""
        return [
            {
                "text": chunk.text,
                "document_title": chunk.document_title,
                "page_label": chunk.page_label,
                "page_number": chunk.page_number,
                "similarity": chunk.similarity,
            }
            for chunk in self.chunks
        ]


@dataclass
class TutorAnswer:
    """A completed tutor turn."""

    answer: str
    status: str
    chunks: list[RetrievedChunk] = field(default_factory=list)
    top_similarity: float = 0.0
    latency_ms: int = 0
    model: str = ""
    prompt_tokens: int = 0
    response_tokens: int = 0
    web_results: list[dict] = field(default_factory=list)
    injection_detected: bool = False
    #: The prompt-injection report (see :func:`safety_report`).
    safety: dict = field(default_factory=dict)
    prompt_version: str = "v1"
    retrieval_trace: dict = field(default_factory=dict)
    #: ``{text, language, method}``: the English query a Bangla/Banglish question was searched with.
    retrieval_query: dict = field(default_factory=dict)

    @property
    def is_not_found(self) -> bool:
        return self.status == "not_found"


class RAGService:
    """Retrieval-augmented generation over a student's own material."""

    def __init__(
        self,
        client: GeminiClient | None = None,
        store: VectorStore | None = None,
        bm25=None,
    ):
        self.client = client or GeminiClient()
        self.store = store or VectorStore()
        #: A lexical index to use instead of the course's own (the evaluation's).
        self.bm25 = bm25

    @property
    def embeds_locally(self) -> bool:
        """True when the vectors come from the local (lexical) embedder.

        That is the case with the local fallback, and also when OpenRouter
        writes the answers but there is no Gemini key for embeddings.
        """
        return bool(getattr(self.client, "embeddings_use_fallback", self.client.use_fallback))

    @property
    def threshold(self) -> float:
        """The refusal threshold for the active provider.

        The local fallback's hashed embeddings score systematically lower on
        cosine similarity than Gemini's semantic embeddings, so a lower
        threshold is used for it.
        """
        if self.embeds_locally:
            return settings.RAG_FALLBACK_SIMILARITY_THRESHOLD
        return settings.RAG_SIMILARITY_THRESHOLD

    # -- retrieval ------------------------------------------------------
    def lexical_index(self, user_id, course_id):
        """The BM25 index of the scope, or ``None`` when it cannot be built.

        Any failure (missing index, DB error, ...) means vector-only search,
        so retrieval never breaks because of BM25.
        """
        if self.bm25 is not None:
            return self.bm25
        try:
            from .retrieval import get_bm25_index

            return get_bm25_index(user_id, course_id)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Hybrid retrieval failed, using vector-only: %s", exc)
            return None

    def understand(self, question: str, *, course_id=None, index=None, use_llm: bool | None = None) -> QueryUnderstanding:
        """Detect the question's language and, if it is not English, translate it for search.

        The fallback translator gets the course glossary and the material's
        English vocabulary; English questions skip all of that.
        """
        if detect_language(question).is_english:
            return understand_query(question)
        glossary: dict = {}
        if course_id:
            try:
                from apps.learner.glossary import translation_map

                glossary = translation_map(course_id)
            except Exception as exc:  # noqa: BLE001 - the glossary only helps
                from django.core.exceptions import ValidationError

                if isinstance(exc, ValidationError):
                    # A synthetic course (the evaluation's) has no glossary.
                    logger.debug("No course glossary for %r: %s", course_id, exc)
                else:
                    logger.warning("Could not read the course glossary: %s", exc)
        vocabulary = None
        if index is not None:
            try:
                vocabulary = index.vocabulary
            except Exception as exc:  # noqa: BLE001
                logger.warning("Could not read the course vocabulary: %s", exc)
        return understand_query(
            question, client=self.client, lexicon=Lexicon(glossary=glossary, vocabulary=vocabulary), use_llm=use_llm,
        )

    def search(
        self,
        question: str,
        *,
        user_id: str,
        course_id: str,
        top_k: int | None = None,
        document_ids: list[str] | None = None,
        translate: bool = True,
        understanding: QueryUnderstanding | None = None,
    ) -> SearchResult:
        """Retrieve the passages most similar to a question.

        The search is always scoped to ``user_id`` and ``course_id``; this is
        the enforcement point for per-user and per-course data isolation.

        A Bangla or Banglish question is searched twice - as asked and as
        translated into English (see :meth:`understand`) - and the dense and
        lexical lists of both are fused with reciprocal-rank fusion.  Pass
        ``understanding`` to fix the queries (the evaluation does), or
        ``translate=False`` to search the question as it is.
        """
        started = time.perf_counter()
        question = normalize_text(question or "").strip()
        if not question:
            return SearchResult()

        top_k = top_k or settings.RAG_TOP_K
        candidates = max(top_k, top_k * 2)
        scope_course = str(course_id) if course_id else None

        index = self.lexical_index(user_id, course_id)

        if understanding is None and translate:
            understanding = self.understand(question, course_id=course_id, index=index)
        queries = understanding.queries if understanding is not None else [question]

        dense_lists: list[list] = []
        lexical_lists: list[list] = []
        embedding: list[float] = []
        for position, query in enumerate(queries):
            vector = self.client.embed_query(query)
            if position == 0:
                embedding = vector
            # ``top_similarity`` is deliberately kept as a *dense* score (see
            # the RRF caveat): fusion only reorders passages, it never
            # becomes the refusal gate.
            dense_lists.append(self.store.query(
                embedding=vector,
                user_id=str(user_id),
                course_id=scope_course,
                document_ids=document_ids,
                top_k=candidates,
                # The fallback provider's vectors are lexical, so the score is
                # computed from the query text rather than the vector.
                query_text=query if self.embeds_locally else None,
            ))
            lexical: list = []
            if index is not None:
                try:
                    lexical = index.search(query, user_id=str(user_id), course_id=scope_course, top_k=candidates)
                except Exception as exc:  # noqa: BLE001
                    logger.warning("Hybrid retrieval failed, using vector-only: %s", exc)
            lexical_lists.append(lexical)

        top = max((chunk.similarity for hits in dense_lists for chunk in hits), default=0.0)
        chunks = self._fuse(dense_lists, lexical_lists, top_k)
        elapsed = int((time.perf_counter() - started) * 1000)

        logger.info(
            "RAG search user=%s course=%s queries=%d chunks=%d top=%.3f in %dms",
            user_id, course_id, len(queries), len(chunks), top, elapsed,
        )

        return SearchResult(
            chunks=chunks,
            top_similarity=top,
            query_embedding=embedding,
            latency_ms=elapsed,
            threshold=self.threshold,
            understanding=understanding,
        )

    @staticmethod
    def _fuse(dense_lists: list[list], lexical_lists: list[list], top_k: int) -> list:
        """Dense and lexical lists of every query, fused into the top ``top_k``."""
        from .fusion import rrf_fuse, rrf_fuse_many

        dense = dense_lists[0]
        try:
            if len(dense_lists) == 1:
                fused = rrf_fuse(dense, lexical_lists[0], k=60, top_k=top_k) if lexical_lists[0] else []
            else:
                # A dense hit that shares nothing with its query (a zero score
                # from the lexical embedder) is noise, not a candidate.
                cleaned = [[c for c in hits if c.similarity > 0] for hits in dense_lists]
                fused = rrf_fuse_many(cleaned + lexical_lists, k=60, top_k=top_k, dense_lists=len(cleaned))
        except Exception as exc:  # noqa: BLE001
            logger.warning("Hybrid retrieval failed, using vector-only: %s", exc)
            fused = []
        return list(fused or dense)[:top_k]

    # -- answering ------------------------------------------------------
    def answer_question(
        self,
        question: str,
        *,
        user_id: str,
        course_id: str,
        answer_style: str = "simple",
        language: str = "en",
        top_k: int | None = None,
        document_ids: list[str] | None = None,
        hint_depth: dict | None = None,
        understanding: QueryUnderstanding | None = None,
    ) -> TutorAnswer:
        """Answer a question strictly from the student's material.

        ``hint_depth`` (from :func:`apps.learner.hinting.hint_plan`) adapts
        hint mode to the student's mastery.

        Returns a :class:`TutorAnswer` whose ``status`` is one of
        ``grounded``, ``not_found`` or ``error``.
        """
        started = time.perf_counter()
        question = (question or "").strip()

        if not question:
            return TutorAnswer(
                answer="Please enter a question.",
                status="error",
            )

        question_flagged = contains_injection(question)

        try:
            search = self.search(
                question,
                user_id=user_id,
                course_id=course_id,
                top_k=top_k,
                document_ids=document_ids,
                understanding=understanding,
            )
        except AIEngineError as exc:
            logger.exception("Retrieval failed")
            return TutorAnswer(
                answer=(
                    "I could not reach the study material right now. "
                    "Please try again in a moment."
                ),
                status="error",
                latency_ms=int((time.perf_counter() - started) * 1000),
            )

        safety = safety_report(question_flagged, search.contexts)
        injection_detected = safety["injection_detected"]

        # --- below-threshold: refuse rather than hallucinate -----------
        if not search.is_confident or not search.chunks:
            logger.info(
                "Refusing to answer: top_similarity=%.3f below threshold %.3f",
                search.top_similarity, search.threshold,
            )
            return TutorAnswer(
                answer=self._build_not_found_message(language),
                status="not_found",
                chunks=search.chunks,
                top_similarity=search.top_similarity,
                latency_ms=int((time.perf_counter() - started) * 1000),
                injection_detected=injection_detected,
                safety=safety,
                prompt_version=PROMPT_VERSION,
                retrieval_trace=_build_trace(search, started),
                retrieval_query=search.query_info,
            )

        # --- grounded answer -------------------------------------------
        # The delimiters carry a per-request nonce, so a document cannot
        # close the protected block and slip instructions outside it.
        nonce = new_nonce()
        system_prompt = build_tutor_system_prompt(answer_style, language, nonce=nonce, hint_depth=hint_depth)
        prompt = build_tutor_prompt(
            question, search.contexts, NOT_FOUND_MARKER, nonce=nonce, search_query=search.prompt_query,
        )

        try:
            raw, prompt_tokens, response_tokens = self.client.generate_with_usage(
                prompt,
                system_instruction=system_prompt,
                temperature=0.0,
                max_output_tokens=4096,
            )
        except AIEngineError as exc:
            logger.exception("Tutor generation failed")
            return TutorAnswer(
                answer=(
                    "Something went wrong while generating the answer. "
                    "Please try again."
                ),
                status="error",
                chunks=search.chunks,
                top_similarity=search.top_similarity,
                latency_ms=int((time.perf_counter() - started) * 1000),
            )

        # The model may still say it could not find the answer; honour that.
        #
        # The heuristic looks for the model's *own* words.  The local
        # fallback quotes the material verbatim, and a passage that talks
        # about refusing - "say that the material does not contain the
        # answer" - would otherwise be mistaken for a refusal, so a question
        # the material answers would be reported as not found.
        if NOT_FOUND_MARKER in raw.upper() or (
            not self.client.use_fallback and _looks_like_refusal(raw)
        ):
            return TutorAnswer(
                answer=self._build_not_found_message(language),
                status="not_found",
                chunks=search.chunks,
                top_similarity=search.top_similarity,
                latency_ms=int((time.perf_counter() - started) * 1000),
                injection_detected=injection_detected,
                safety=safety,
                prompt_version=PROMPT_VERSION,
                retrieval_trace=_build_trace(search, started),
                retrieval_query=search.query_info,
            )

        return TutorAnswer(
            answer=raw.strip(),
            status="grounded",
            chunks=search.chunks,
            top_similarity=search.top_similarity,
            latency_ms=int((time.perf_counter() - started) * 1000),
            model=self.client.active_model,
            prompt_tokens=prompt_tokens,
            response_tokens=response_tokens,
            injection_detected=injection_detected,
            safety=safety,
            prompt_version=PROMPT_VERSION,
            retrieval_trace=_build_trace(search, started),
            retrieval_query=search.query_info,
        )

    # -- web fallback ---------------------------------------------------
    def answer_with_web_sources(
        self,
        question: str,
        *,
        user_id: str,
        course_id: str,
        web_results: list[dict],
        language: str = "en",
    ) -> TutorAnswer:
        """Answer using external web sources, clearly labelled as such.

        The returned answer is explicitly flagged so the UI can render it in a
        separate, visually distinct block.
        """
        from .prompts import WEB_SEARCH_ANSWER_PROMPT, WEB_SEARCH_SYSTEM

        started = time.perf_counter()
        if not web_results:
            return TutorAnswer(answer="", status="not_found")

        contexts = [
            {
                "text": f"{item.get('title', '')}\n{item.get('snippet', '')}\n{item.get('url', '')}",
                "document_title": item.get("title") or item.get("url", "Web source"),
                "page_label": "Source",
                "page_number": index,
            }
            for index, item in enumerate(web_results, start=1)
        ]

        # A web result title is attacker-controlled too, so the delimiters
        # carry a nonce and the titles are scrubbed.
        nonce = new_nonce()
        material_open, material_close = material_markers(nonce)
        prompt = WEB_SEARCH_ANSWER_PROMPT.format(
            material_open=material_open,
            material_close=material_close,
            context=build_context_block(contexts),
            question=strip_delimiters(
                sanitize_injected_text(question, max_length=2000)
            ),
        )

        system_prompt = WEB_SEARCH_SYSTEM
        if language == "bn":
            system_prompt += (
                "\n\nউত্তর বাংলায় দিন। (Answer in Bangla.)"
            )

        try:
            raw = self.client.generate(
                prompt,
                system_instruction=system_prompt,
                temperature=0.4,
                max_output_tokens=3072,
            )
        except AIEngineError:
            logger.exception("Web-source answer failed")
            return TutorAnswer(
                answer="The external web search could not be summarised.",
                status="error",
                web_results=web_results,
            )

        return TutorAnswer(
            answer=raw.strip(),
            status="web_source",
            web_results=web_results,
            latency_ms=int((time.perf_counter() - started) * 1000),
            model=self.client.active_model,
        )

    # -- helpers --------------------------------------------------------
    @staticmethod
    def _build_not_found_message(language: str) -> str:
        if language == "bn":
            return (
                "আপনার আপলোড করা উপকরণে এই প্রশ্নের উত্তর পাওয়া যায়নি। "
                "আপনি সংশ্লিষ্ট ফাইলটি আপলোড করতে পারেন, অথবা AI টিউটরকে বলতে পারেন "
                "ওয়েব সার্চ চালাতে (ফলাফলগুলো বাইরের উৎস হিসেবে আলাদা করে দেখানো হবে)।"
            )
        return (
            "This answer was not found in your uploaded material for this course. "
            "You can upload the relevant file, or ask the AI tutor to run a web "
            "search — those results will be shown separately and clearly marked "
            "as external sources."
        )


def safety_report(question_flagged: bool, contexts: list[dict]) -> dict:
    """The prompt-injection report stored with a tutor turn.

    Retrieved passages are scored with the weighted heuristic; the question
    is checked with the stricter pattern list, since anything a student
    types straight into the prompt is suspicious on its own.
    """
    report = scan_contexts(contexts)
    report["question_flagged"] = bool(question_flagged)
    report["injection_detected"] = report["injection_detected"] or report["question_flagged"]
    if report["injection_detected"]:
        logger.warning(
            "Possible prompt injection: question=%s passages=%s signals=%s",
            report["question_flagged"], report["flagged_passages"], report["injection_signals"],
        )
    return report


def _build_trace(search: "SearchResult", started: float) -> dict:
    """Build a JSON-serialisable retrieval trace for one answer."""
    return {
        "top_similarity": search.top_similarity,
        "threshold": search.threshold,
        "latency_ms": search.latency_ms,
        "query": search.query_info,
        "num_candidates": len(search.chunks),
        "candidates": [
            {
                "rank": i + 1,
                "document_id": str(chunk.document_id),
                "document_title": chunk.document_title,
                "page_number": chunk.page_number,
                "page_label": chunk.page_label,
                "similarity": chunk.similarity,
                "text_preview": (chunk.text or "")[:200],
            }
            for i, chunk in enumerate(search.chunks)
        ],
    }

def _looks_like_refusal(text: str) -> bool:
    """Is the model's answer a refusal ("I could not find this ...")?

    Only an answer that *opens* with a refusal and says little else counts:
    an answer that quotes a passage about "not found" responses further on,
    or explains what the material does cover, is a real answer (and the
    self-checking tutor verifies it sentence by sentence).
    """
    if not text:
        return True
    lowered = " ".join(text.lower().split())
    markers = (
        "not found in your material",
        "not in your material",
        "could not find",
        "cannot find",
        "can't find",
        "does not contain",
        "doesn't contain",
        "no information about",
        "cannot answer this question",
        "can't answer this question",
        "not specified in the material",
        "not mentioned in the material",
        "does not appear in the material",
    )
    opening = lowered[:200]
    return len(lowered) <= 600 and any(marker in opening for marker in markers)
