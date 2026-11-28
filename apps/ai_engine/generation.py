"""Generation of the automated study tools.

Every function here retrieves the course material first and then asks the
model to produce a *validated* structure.  The result is returned as a
Pydantic model so the views can persist it without re-parsing free text.
"""

from __future__ import annotations

import logging
import random
from dataclasses import dataclass, field
from typing import Callable, Sequence

from django.conf import settings

from .exceptions import AIEngineError, StructuredOutputError, UserFacingAIError
from .gemini_client import GeminiClient
from . import quiz_freshness as freshness
from .quiz_freshness import Candidate, QuizHistory
from .prompts import (
    ANSWER_EVALUATION_PROMPT,
    FLASHCARD_PROMPT,
    GLOSSARY_PROMPT,
    QUIZ_MIX_INSTRUCTIONS,
    QUIZ_PROMPT,
    SUMMARY_PROMPT,
    VIVA_PROMPT,
    WEAK_TOPIC_QUIZ_PROMPT,
    DIAGNOSTIC_QUIZ_PROMPT,
    MARKING_PROMPT,
    build_context_block,
    material_markers,
    new_nonce,
    sanitize_untrusted_text,
)
from .rag import RAGService, SearchResult
from .schemas import (
    AnswerEvaluation,
    FlashcardOutput,
    GeneratedFlashcard,
    GeneratedQuestion,
    GeneratedVivaQuestion,
    GlossaryOutput,
    QuizOutput,
    SummaryOutput,
    VivaOutput,
)

logger = logging.getLogger("studymate.ai")


@dataclass
class FreshQuizRun:
    """How a fresh quiz was made (``GenerationService.last_quiz``).

    ``chunk_ids``: every passage the prompts carried (stored on the quiz for
    the next rotation); ``repeats_dropped``: questions thrown away as
    near-duplicates; ``calls``: model calls made (1, or 2 with a top-up).
    """

    chunk_ids: list[str] = field(default_factory=list)
    requested: int = 0
    created: int = 0
    repeats_dropped: int = 0
    calls: int = 0
    #: Earlier questions on the do-not-repeat list (the offline writer skips them itself).
    avoided: int = 0

    @property
    def topped_up(self) -> bool:
        return self.calls > 1

    @property
    def exhausted(self) -> bool:
        """Nothing new came back although the student had questions before: no new questions left."""
        return self.created == 0 and (self.repeats_dropped > 0 or self.avoided > 0)

    def as_dict(self) -> dict:
        return {
            "requested": self.requested,
            "created": self.created,
            "repeats_dropped": self.repeats_dropped,
            "top_up": self.topped_up,
        }


#: The query a quiz without a topic searched for before passage rotation, and
#: still the fallback when the course's passages cannot be listed.
DEFAULT_QUIZ_QUERY = "the most testable topics and concepts in this material"


@dataclass
class GenerationContext:
    """The retrieved material a generation task runs against."""

    contexts: list[dict]
    top_similarity: float = 0.0
    source_documents: list[str] = None  # type: ignore[assignment]

    def __post_init__(self):
        if self.source_documents is None:
            self.source_documents = []


class GenerationService:
    """Creates summaries, quizzes, flashcards, viva sets and feedback."""

    def __init__(self, client: GeminiClient | None = None, rag: RAGService | None = None,
                 rng: random.Random | None = None):
        self.client = client or GeminiClient()
        self.rag = rag or RAGService(client=self.client)
        self.rng = rng or random.Random()
        #: Set by a quiz generated with a ``history`` (see :class:`FreshQuizRun`).
        self.last_quiz: FreshQuizRun | None = None

    # -- context gathering ---------------------------------------------
    def build_context(
        self,
        *,
        user_id: str,
        course_id: str,
        query: str = "",
        top_k: int | None = None,
        document_ids: list[str] | None = None,
    ) -> GenerationContext:
        """Retrieve the material that a generation task should be based on.

        For summaries and glossaries the whole course is used; for quizzes the
        query narrows the material to the relevant part.
        """
        search = self.rag.search(
            query or "summary of the whole document, key concepts, definitions and topics",
            user_id=user_id,
            course_id=course_id,
            top_k=top_k or max(settings.RAG_TOP_K, 12),
            document_ids=document_ids,
        )
        document_ids_found = list(
            {chunk.document_id for chunk in search.chunks}
        )
        return GenerationContext(
            contexts=search.contexts,
            top_similarity=search.top_similarity,
            source_documents=document_ids_found,
        )

    # -- summary --------------------------------------------------------
    def generate_summary(
        self,
        *,
        user_id: str,
        course_id: str,
        detail: str = "simple",
        document_ids: list[str] | None = None,
        language: str = "en",
    ) -> SummaryOutput:
        """Generate a section-by-section summary of the course material."""
        context = self.build_context(
            user_id=user_id,
            course_id=course_id,
            query="summarise every section, chapter and slide of this material",
            top_k=max(settings.RAG_TOP_K, 14),
            document_ids=document_ids,
        )
        self._require_material(context)

        material_open, material_close = self._markers()
        prompt = SUMMARY_PROMPT.format(
            material_open=material_open,
            material_close=material_close,
            context=build_context_block(context.contexts),
            detail="detailed" if detail == "detailed" else "concise",
        )
        return self._generate(prompt, SummaryOutput, temperature=0.3)

    # -- quiz -----------------------------------------------------------
    def generate_quiz(
        self,
        *,
        user_id: str,
        course_id: str,
        count: int = 10,
        difficulty: str = "medium",
        document_ids: list[str] | None = None,
        topic_hint: str = "",
        mixed_types: bool = False,
        history: QuizHistory | None = None,
    ) -> QuizOutput:
        """Generate a quiz from the course material.

        Multiple choice only by default; ``mixed_types`` asks for the
        configured mix of multiple-choice, true/false and short-answer
        questions (see ``apps.quizzes.question_types.question_mix``).

        With ``history`` (what this student was asked on the course, see
        ``apps.quizzes.freshness.quiz_history``) the quiz is *fresh*: written
        from passages the student has not been quizzed on, told not to repeat
        earlier questions, deduplicated and topped up once (see
        :meth:`_fresh_quiz`).  ``self.last_quiz`` then says how it went.
        Without it the quiz is written from the passages that best match one
        fixed query, as before (the evaluation relies on that).
        """
        def render(contexts: list[dict], wanted: int) -> str:
            return self._quiz_prompt(
                contexts, count=wanted, difficulty=difficulty, topic_hint=topic_hint, mixed_types=mixed_types,
            )

        if history is not None:
            budget = freshness.passage_budget(count, base=max(settings.RAG_TOP_K, 12))
            return self._fresh_quiz(
                count=count,
                history=history,
                candidates=self._quiz_candidates(
                    user_id=user_id, course_id=course_id, document_ids=document_ids,
                    query=topic_hint, budget=budget,
                ),
                budget=budget,
                render=render,
            )

        context = self.build_context(
            user_id=user_id,
            course_id=course_id,
            query=topic_hint or DEFAULT_QUIZ_QUERY,
            top_k=max(settings.RAG_TOP_K, 12),
            document_ids=document_ids,
        )
        self._require_material(context)
        return self._generate(render(context.contexts, count), QuizOutput, temperature=0.5)

    def _quiz_prompt(
        self,
        contexts: list[dict],
        *,
        count: int,
        difficulty: str = "medium",
        topic_hint: str = "",
        mixed_types: bool = False,
    ) -> str:
        material_open, material_close = self._markers()
        prompt = QUIZ_PROMPT.format(
            material_open=material_open,
            material_close=material_close,
            context=build_context_block(contexts),
            count=count,
        )
        if difficulty and difficulty != "medium":
            prompt += (
                f"\n\nTarget difficulty for every question: {difficulty}."
            )
        if topic_hint:
            prompt += (
                "\n\nFocus the questions on this topic: "
                f"{sanitize_untrusted_text(topic_hint, max_length=200)}."
            )
        if mixed_types:
            from apps.quizzes.question_types import question_mix

            mix = question_mix(count)
            if mix.is_mixed:
                prompt += "\n" + QUIZ_MIX_INSTRUCTIONS.format(
                    mcq=mix.mcq, true_false=mix.true_false, short_answer=mix.short_answer
                )
        return prompt

    def generate_diagnostic_quiz(
        self,
        *,
        user_id: str,
        course_id: str,
        topics: Sequence[str],
        count: int = 8,
    ) -> QuizOutput:
        """A first-day check: one question on the central idea of each topic, in order."""
        if not topics:
            raise UserFacingAIError("No topics were supplied.")
        listed = "\n".join(f"- {sanitize_untrusted_text(name, max_length=120)}" for name in topics[:12])
        context = self.build_context(
            user_id=user_id,
            course_id=course_id,
            query="key concepts: " + ", ".join(topics[:12]),
            top_k=max(settings.RAG_TOP_K, 16),
        )
        self._require_material(context)
        material_open, material_close = self._markers()
        prompt = DIAGNOSTIC_QUIZ_PROMPT.format(
            material_open=material_open,
            material_close=material_close,
            context=build_context_block(context.contexts),
            count=count,
            topics=listed,
        )
        return self._generate(prompt, QuizOutput, temperature=0.4)

    def generate_weak_topic_quiz(
        self,
        *,
        user_id: str,
        course_id: str,
        weak_topics: Sequence[str],
        count: int = 8,
        history: QuizHistory | None = None,
    ) -> QuizOutput:
        """Generate a quiz targeting the topics the student gets wrong.

        ``history``: as for :meth:`generate_quiz` - rotation among the
        passages about these topics, the do-not-repeat list and dedupe.
        """
        if not weak_topics:
            raise UserFacingAIError("No weak topics were supplied.")

        topics = sanitize_untrusted_text(", ".join(weak_topics[:12]), max_length=600)

        def render(contexts: list[dict], wanted: int) -> str:
            material_open, material_close = self._markers()
            return WEAK_TOPIC_QUIZ_PROMPT.format(
                material_open=material_open,
                material_close=material_close,
                context=build_context_block(contexts),
                count=wanted,
                weak_topics=topics,
            )

        query = f"key concepts about {topics}"
        if history is not None:
            budget = max(settings.RAG_TOP_K, 12)
            return self._fresh_quiz(
                count=count,
                history=history,
                candidates=self._quiz_candidates(
                    user_id=user_id, course_id=course_id, document_ids=None, query=query, budget=budget,
                ),
                budget=budget,
                render=render,
            )

        context = self.build_context(
            user_id=user_id,
            course_id=course_id,
            query=query,
            top_k=max(settings.RAG_TOP_K, 12),
        )
        self._require_material(context)
        return self._generate(render(context.contexts, count), QuizOutput, temperature=0.5)

    # -- fresh quizzes --------------------------------------------------
    def _quiz_candidates(
        self,
        *,
        user_id: str,
        course_id: str,
        document_ids: list[str] | None,
        query: str,
        budget: int,
    ) -> list[Candidate]:
        """The passages a fresh quiz may be written from.

        With a topic (a topic hint, the weak topics): the passages a search
        for it finds, best first - a pool about three quizzes deep, so the
        topic still narrows the quiz.  Without one: every passage of the
        course (or of ``document_ids``), listed without a search - no query
        embedding, so it is also quicker.  A store that cannot list them
        falls back to the old fixed search.
        """
        if query:
            return self._searched_candidates(
                query, user_id=user_id, course_id=course_id, document_ids=document_ids, top_k=max(3 * budget, 24),
            )
        try:
            from apps.courses.access import material_owner_id

            owner = material_owner_id(user_id, course_id)  # class mode: a member quizzes on the owner's material
            chunks = self.rag.store.chunks_in_scope(user_id=str(owner), course_id=str(course_id),
                                                    document_ids=document_ids)
        except Exception:  # noqa: BLE001 - listing is an optimisation; searching still works
            logger.warning("Could not list the course's passages for a quiz; searching instead", exc_info=True)
            chunks = []
        if not chunks:
            return self._searched_candidates(
                DEFAULT_QUIZ_QUERY, user_id=user_id, course_id=course_id, document_ids=document_ids,
                top_k=max(3 * budget, 24),
            )
        return [Candidate(chunk.chunk_id, _chunk_context(chunk)) for chunk in chunks if (chunk.text or "").strip()]

    def _searched_candidates(self, query: str, *, user_id, course_id, document_ids, top_k: int) -> list[Candidate]:
        search = self.rag.search(query, user_id=user_id, course_id=course_id, top_k=top_k,
                                 document_ids=document_ids)
        return [
            Candidate(chunk.chunk_id, _chunk_context(chunk), rank=rank)
            for rank, chunk in enumerate(search.chunks)
            if (chunk.text or "").strip()
        ]

    def _fresh_quiz(
        self,
        *,
        count: int,
        history: QuizHistory,
        candidates: list[Candidate],
        budget: int,
        render: Callable[[list[dict], int], str],
    ) -> QuizOutput:
        """Write ``count`` questions the student has not had, from passages they were not quizzed on.

        1. Pick ``budget`` passages by rotation (:func:`quiz_freshness.select_passages`).
        2. One call, with the student's recent stems as a do-not-repeat list,
           a request for varied angles and a higher temperature.
        3. Drop near-duplicates of earlier questions and of each other.
        4. Still short: at most ONE more call for the missing number, from
           passages not used yet (the same ones when there are none) and with
           every question seen so far on the do-not-repeat list.  A failed
           top-up keeps what the first call wrote.

        Never returns a repeat; may return fewer than ``count`` questions
        (none at all when the material has nothing new left).
        """
        self.last_quiz = run = FreshQuizRun(requested=count, avoided=len(history.prompt_stems))
        first = freshness.select_passages(candidates, history.chunk_ages, budget, rng=self.rng)
        if not first:
            raise UserFacingAIError("No material is available for this course yet. Upload a document first.")
        seen = freshness.SeenQuestions(history.fingerprints)

        def call(passages: list[Candidate], wanted: int, avoid: list[str]) -> QuizOutput:
            prompt = render([c.context for c in passages], wanted)
            prompt += freshness.avoid_block(avoid) + "\n\n" + freshness.VARIETY_RULE
            run.calls += 1
            return self._generate(prompt, QuizOutput, temperature=freshness.FRESH_TEMPERATURE)

        run.chunk_ids = [c.chunk_id for c in first]
        output = call(first, count, history.prompt_stems)
        kept, dropped = freshness.drop_repeats(output.questions, seen)
        missing = count - len(kept)
        if missing > 0:
            used = set(run.chunk_ids)
            unused = [c for c in candidates if c.chunk_id not in used]
            # Same passages and nothing was dropped: the model already wrote all it could from them.
            if unused or dropped:
                second = freshness.select_passages(
                    unused or candidates, history.chunk_ages, freshness.top_up_budget(missing), rng=self.rng,
                )
                avoid = [freshness.question_text(q) for q in kept + dropped] + history.prompt_stems
                try:
                    more = call(second, missing, avoid[: freshness.PROMPT_STEMS + count])
                except AIEngineError as exc:
                    if not kept:
                        raise
                    logger.warning("Quiz top-up failed; keeping the %d new questions: %s", len(kept), exc)
                    more = None
                run.chunk_ids += [c.chunk_id for c in second if c.chunk_id not in used]
                if more is not None:
                    extra, repeats = freshness.drop_repeats(more.questions, seen)
                    kept += extra[:missing]
                    dropped += repeats
        run.created = len(kept[:count])
        run.repeats_dropped = len(dropped)
        if dropped:
            logger.info("Fresh quiz: %d of %d questions new, %d repeats dropped, %d model calls",
                        run.created, count, run.repeats_dropped, run.calls)
        return QuizOutput(questions=kept[:count])

    # -- flashcards -----------------------------------------------------
    def generate_flashcards(
        self,
        *,
        user_id: str,
        course_id: str,
        count: int = 15,
        document_ids: list[str] | None = None,
    ) -> FlashcardOutput:
        """Generate flashcards from the course material."""
        context = self.build_context(
            user_id=user_id,
            course_id=course_id,
            query="the most important definitions, concepts and facts worth memorising",
            top_k=max(settings.RAG_TOP_K, 12),
            document_ids=document_ids,
        )
        self._require_material(context)

        material_open, material_close = self._markers()
        prompt = FLASHCARD_PROMPT.format(
            material_open=material_open,
            material_close=material_close,
            context=build_context_block(context.contexts),
            count=count,
        )
        return self._generate(prompt, FlashcardOutput, temperature=0.4)

    # -- viva -----------------------------------------------------------
    def generate_viva(
        self,
        *,
        user_id: str,
        course_id: str,
        count: int = 10,
        document_ids: list[str] | None = None,
    ) -> list[GeneratedVivaQuestion]:
        """Generate oral-exam style questions with model answers."""
        context = self.build_context(
            user_id=user_id,
            course_id=course_id,
            query="the topics an examiner would ask viva questions about",
            top_k=max(settings.RAG_TOP_K, 12),
            document_ids=document_ids,
        )
        self._require_material(context)

        material_open, material_close = self._markers()
        prompt = VIVA_PROMPT.format(
            material_open=material_open,
            material_close=material_close,
            context=build_context_block(context.contexts),
            count=count,
        )
        output = self._generate(prompt, VivaOutput, temperature=0.5)
        return output.questions

    # -- glossary -------------------------------------------------------
    def generate_glossary(
        self,
        *,
        user_id: str,
        course_id: str,
        document_ids: list[str] | None = None,
    ) -> GlossaryOutput:
        """Extract key terms and their definitions."""
        context = self.build_context(
            user_id=user_id,
            course_id=course_id,
            query="important technical terms, definitions, named concepts and formulas",
            top_k=max(settings.RAG_TOP_K, 14),
            document_ids=document_ids,
        )
        self._require_material(context)

        material_open, material_close = self._markers()
        prompt = GLOSSARY_PROMPT.format(
            material_open=material_open,
            material_close=material_close,
            context=build_context_block(context.contexts),
        )
        return self._generate(prompt, GlossaryOutput, temperature=0.3)

    # -- written answer feedback ----------------------------------------
    def evaluate_written_answer(
        self,
        *,
        user_id: str,
        course_id: str,
        student_answer: str,
        question: str = "",
        document_ids: list[str] | None = None,
    ) -> AnswerEvaluation:
        """Evaluate a typed exam-style answer against the course material."""
        student_answer = (student_answer or "").strip()
        if not student_answer:
            raise UserFacingAIError("The answer to evaluate cannot be empty.")

        context = self.build_context(
            user_id=user_id,
            course_id=course_id,
            query=question or student_answer[:400],
            top_k=max(settings.RAG_TOP_K, 10),
            document_ids=document_ids,
        )
        self._require_material(context)

        material_open, material_close = self._markers()
        prompt = ANSWER_EVALUATION_PROMPT.format(
            material_open=material_open,
            material_close=material_close,
            context=build_context_block(context.contexts),
            student_answer=sanitize_untrusted_text(student_answer, max_length=8000),
        )
        if question:
            prompt += (
                "\n\nThe question that was being answered: "
                f"{sanitize_untrusted_text(question, max_length=2000)}"
            )

        return self._generate(prompt, AnswerEvaluation, temperature=0.3)

    def mark_written_answer(
        self,
        *,
        question: str,
        marks: float,
        student_answer: str,
        contexts: list[dict],
    ):
        """Mark an exam answer out of ``marks`` against ``contexts`` (see apps.learner.marking)."""
        from .schemas import MarkedAnswer

        if not contexts:
            raise UserFacingAIError("No material is available for this course yet. Upload a document first.")
        material_open, material_close = self._markers()
        prompt = MARKING_PROMPT.format(
            material_open=material_open,
            material_close=material_close,
            context=build_context_block(contexts),
            marks=f"{marks:g}",
            question=sanitize_untrusted_text(question, max_length=2000),
            student_answer=sanitize_untrusted_text(student_answer, max_length=12000),
        )
        return self._generate(prompt, MarkedAnswer, temperature=0.2)

    # -- helpers --------------------------------------------------------
    @staticmethod
    def _markers() -> tuple[str, str]:
        """Return a fresh pair of material delimiters.

        The nonce makes the delimiters unguessable, so a document cannot
        close the protected block and place instructions outside it.
        """
        return material_markers(new_nonce())

    @staticmethod
    def _require_material(context: GenerationContext) -> None:
        if not context.contexts:
            raise UserFacingAIError(
                "No material is available for this course yet. Upload a document first."
            )

    def _generate(self, prompt: str, schema, *, temperature: float):
        try:
            return self.client.generate_structured(
                prompt,
                pydantic_model=schema,
                temperature=temperature,
                max_output_tokens=8192,
            )
        except StructuredOutputError as exc:
            logger.exception("Structured generation failed")
            raise UserFacingAIError(
                "The AI could not produce a correctly formatted result. Please try again."
            ) from exc
        except AIEngineError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.exception("Generation failed")
            raise AIEngineError(f"Generation failed: {exc}") from exc


def _chunk_context(chunk) -> dict:
    """A stored chunk in the shape the prompt builder expects (as ``SearchResult.contexts``)."""
    metadata = getattr(chunk, "metadata", None) or {}
    return {
        "text": chunk.text,
        "document_id": str(chunk.document_id or ""),
        "document_title": chunk.document_title,
        "page_label": chunk.page_label,
        "page_number": chunk.page_number,
        "similarity": chunk.similarity,
        "chunk_index": int(metadata.get("chunk_index", 0) or 0),
    }
