"""Pydantic schemas for validated structured output.

Every generated artefact (summary, quiz, flashcards, viva set, glossary,
answer evaluation) has a schema here.  The Gemini client validates the model's
JSON against these schemas and retries with corrective feedback when the
response does not conform, which is what makes the JSON usable without
defensive parsing scattered through the views.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator


# --------------------------------------------------------------------------
# Summary
# --------------------------------------------------------------------------
class SummarySection(BaseModel):
    heading: str = Field(description="Short title for this section.")
    summary: str = Field(default="", description="Prose summary of the section.")
    key_points: list[str] = Field(
        default_factory=list, description="Bullet points for the section."
    )

    @field_validator("key_points", mode="before")
    @classmethod
    def _coerce_points(cls, value):
        if value is None:
            return []
        if isinstance(value, str):
            return [value]
        return value


class SummaryOutput(BaseModel):
    sections: list[SummarySection] = Field(default_factory=list)
    overview: str = Field(default="", description="Short overview of the whole material.")


# --------------------------------------------------------------------------
# Quiz
# --------------------------------------------------------------------------
class GeneratedQuestion(BaseModel):
    question: str = Field(description="The question text.")
    options: list[str] = Field(description="Exactly four answer options.")
    correct_index: int = Field(ge=0, le=3, description="Index of the correct option.")
    explanation: str = Field(default="", description="Why the answer is correct.")
    topic: str = Field(default="", description="Short topic tag, at most five words.")
    difficulty: Literal["easy", "medium", "hard"] = Field(default="medium")
    source_page: int | None = Field(default=None, description="Page in the source document.")

    @field_validator("options", mode="before")
    @classmethod
    def _coerce_options(cls, value):
        if value is None:
            return []
        if isinstance(value, str):
            return [value]
        return [str(item) for item in value]

    @field_validator("options")
    @classmethod
    def _check_options(cls, value):
        if len(value) < 2:
            raise ValueError("A question needs at least two options.")
        return value

    @field_validator("correct_index")
    @classmethod
    def _check_index(cls, value, info):
        options = info.data.get("options") or []
        if options and value >= len(options):
            raise ValueError(
                f"correct_index {value} is out of range for {len(options)} options."
            )
        return value

    @field_validator("question")
    @classmethod
    def _check_question(cls, value):
        if not value or not value.strip():
            raise ValueError("Question text cannot be empty.")
        return value.strip()

    @field_validator("topic")
    @classmethod
    def _clean_topic(cls, value):
        if not value:
            return ""
        # Keep topic tags short so they group cleanly in the analytics views.
        return " ".join(str(value).split())[:60]

    @property
    def correct_answer(self) -> str:
        """The text of the correct option."""
        if 0 <= self.correct_index < len(self.options):
            return self.options[self.correct_index]
        return ""


class QuizOutput(BaseModel):
    questions: list[GeneratedQuestion] = Field(default_factory=list)


# --------------------------------------------------------------------------
# Flashcards
# --------------------------------------------------------------------------
class GeneratedFlashcard(BaseModel):
    front: str = Field(description="The question or prompt side.")
    back: str = Field(description="The answer side.")
    topic: str = Field(default="", description="Short topic tag.")
    source_page: int | None = Field(default=None)

    @field_validator("front")
    @classmethod
    def _check_front(cls, value):
        if not value or not value.strip():
            raise ValueError("Flashcard front cannot be empty.")
        return value.strip()

    @field_validator("back")
    @classmethod
    def _check_back(cls, value):
        if not value or not value.strip():
            raise ValueError("Flashcard back cannot be empty.")
        return value.strip()

    @field_validator("topic")
    @classmethod
    def _clean_topic(cls, value):
        return " ".join(str(value or "").split())[:60]


class FlashcardOutput(BaseModel):
    cards: list[GeneratedFlashcard] = Field(default_factory=list)


# --------------------------------------------------------------------------
# Viva
# --------------------------------------------------------------------------
class GeneratedVivaQuestion(BaseModel):
    question: str = Field(description="The oral-exam question.")
    model_answer: str = Field(default="", description="A complete model answer.")
    follow_ups: list[str] = Field(default_factory=list)
    topic: str = Field(default="", description="Short topic tag.")
    source_page: int | None = Field(default=None)

    @field_validator("follow_ups", mode="before")
    @classmethod
    def _coerce_follow_ups(cls, value):
        if value is None:
            return []
        if isinstance(value, str):
            return [value]
        return [str(item) for item in value]

    @field_validator("question")
    @classmethod
    def _check_question(cls, value):
        if not value or not value.strip():
            raise ValueError("Viva question cannot be empty.")
        return value.strip()

    @field_validator("topic")
    @classmethod
    def _clean_topic(cls, value):
        return " ".join(str(value or "").split())[:60]


class VivaOutput(BaseModel):
    questions: list[GeneratedVivaQuestion] = Field(default_factory=list)


# --------------------------------------------------------------------------
# Glossary
# --------------------------------------------------------------------------
class GlossaryTerm(BaseModel):
    term: str = Field(description="The term itself.")
    definition: str = Field(default="", description="Definition of the term.")
    context: str = Field(default="", description="Where the term appears.")

    @field_validator("term")
    @classmethod
    def _check_term(cls, value):
        if not value or not value.strip():
            raise ValueError("Glossary term cannot be empty.")
        return value.strip()


class GlossaryOutput(BaseModel):
    terms: list[GlossaryTerm] = Field(default_factory=list)


# --------------------------------------------------------------------------
# Document auto-summary (generated on upload)
# --------------------------------------------------------------------------
class DocumentSummaryOutput(BaseModel):
    summary: str = Field(default="", description="A short 2-3 sentence summary of the document.")
    key_terms: list[str] = Field(default_factory=list, description="Key terms from the document.")

    @field_validator("key_terms", mode="before")
    @classmethod
    def _coerce_key_terms(cls, value):
        if value is None:
            return []
        if isinstance(value, str):
            return [value]
        return [str(item) for item in value]

    @field_validator("summary")
    @classmethod
    def _clean_summary(cls, value):
        return (value or "").strip()


# Backwards/alternative names that callers or tests may use.
DocumentSummary = DocumentSummaryOutput
DocumentAutoSummary = DocumentSummaryOutput
AutoSummaryOutput = DocumentSummaryOutput
DocumentSummarySchema = DocumentSummaryOutput


class AnswerEvaluation(BaseModel):
    score: int = Field(ge=0, le=100, description="Score out of 100.")
    max_score: int = Field(default=100)
    verdict: str = Field(default="", description="One-sentence overall judgement.")
    strengths: list[str] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list, description="Specific missing points.")
    errors: list[str] = Field(default_factory=list)
    model_answer: str = Field(default="", description="An exam-ready model answer.")
    suggestions: list[str] = Field(default_factory=list)

    @field_validator("strengths", "gaps", "errors", "suggestions", mode="before")
    @classmethod
    def _coerce_list(cls, value):
        if value is None:
            return []
        if isinstance(value, str):
            return [value]
        return [str(item) for item in value if str(item).strip()]

    @field_validator("model_answer")
    @classmethod
    def _clean_model_answer(cls, value):
        return (value or "").strip()
