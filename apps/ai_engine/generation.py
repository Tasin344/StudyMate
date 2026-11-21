"""Generation of the automated study tools.

Every function here retrieves the course material first and then asks the
model to produce a *validated* structure.  The result is returned as a
Pydantic model so the views can persist it without re-parsing free text.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Sequence

from django.conf import settings

from .exceptions import AIEngineError, StructuredOutputError, UserFacingAIError
from .gemini_client import GeminiClient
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

    def __init__(self, client: GeminiClient | None = None, rag: RAGService | None = None):
        self.client = client or GeminiClient()
        self.rag = rag or RAGService(client=self.client)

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
    ) -> QuizOutput:
        """Generate a quiz from the course material.

        Multiple choice only by default; ``mixed_types`` asks for the
        configured mix of multiple-choice, true/false and short-answer
        questions (see ``apps.quizzes.question_types.question_mix``).
        """
        context = self.build_context(
            user_id=user_id,
            course_id=course_id,
            query=topic_hint or "the most testable topics and concepts in this material",
            top_k=max(settings.RAG_TOP_K, 12),
            document_ids=document_ids,
        )
        self._require_material(context)

        material_open, material_close = self._markers()
        prompt = QUIZ_PROMPT.format(
            material_open=material_open,
            material_close=material_close,
            context=build_context_block(context.contexts),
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

        return self._generate(prompt, QuizOutput, temperature=0.5)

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
    ) -> QuizOutput:
        """Generate a quiz targeting the topics the student gets wrong."""
        if not weak_topics:
            raise UserFacingAIError("No weak topics were supplied.")

        topics = sanitize_untrusted_text(", ".join(weak_topics[:12]), max_length=600)
        context = self.build_context(
            user_id=user_id,
            course_id=course_id,
            query=f"key concepts about {topics}",
            top_k=max(settings.RAG_TOP_K, 12),
        )
        self._require_material(context)

        material_open, material_close = self._markers()
        prompt = WEAK_TOPIC_QUIZ_PROMPT.format(
            material_open=material_open,
            material_close=material_close,
            context=build_context_block(context.contexts),
            count=count,
            weak_topics=topics,
        )
        return self._generate(prompt, QuizOutput, temperature=0.5)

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
