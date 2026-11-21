"""Pydantic schemas for validated structured output.

Every generated artefact (summary, quiz, flashcards, viva set, glossary,
answer evaluation) has a schema here.  The Gemini client validates the model's
JSON against these schemas and retries with corrective feedback when the
response does not conform, which is what makes the JSON usable without
defensive parsing scattered through the views.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator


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
#: Options of every true/false question, in this order.
TRUE_FALSE_OPTIONS = ["True", "False"]

_QUESTION_TYPE_ALIASES = {
    "mcq": "mcq",
    "multiple_choice": "mcq",
    "multiple choice": "mcq",
    "true_false": "true_false",
    "true/false": "true_false",
    "true false": "true_false",
    "truefalse": "true_false",
    "tf": "true_false",
    "boolean": "true_false",
    "short_answer": "short_answer",
    "short answer": "short_answer",
    "short": "short_answer",
    "open": "short_answer",
}


def _true_false_option_index(text: str) -> int | None:
    word = str(text or "").strip().lower().rstrip(".")
    if word in {"true", "t", "yes"}:
        return 0
    if word in {"false", "f", "no"}:
        return 1
    return None


class GeneratedQuestion(BaseModel):
    question: str = Field(description="The question text.")
    question_type: Literal["mcq", "true_false", "short_answer"] = Field(
        default="mcq",
        description="mcq (four options), true_false (options True/False) or short_answer (no options).",
    )
    options: list[str] = Field(
        default_factory=list,
        description='Four options for mcq, ["True", "False"] for true_false, empty for short_answer.',
    )
    correct_index: int = Field(
        default=0, ge=0, le=3, description="Index of the correct option (0 for short_answer)."
    )
    answer_text: str = Field(
        default="", description="short_answer only: a concise model answer."
    )
    rubric: list[str] = Field(
        default_factory=list,
        description="short_answer only: two to four key points a full-credit answer contains.",
    )
    explanation: str = Field(default="", description="Why the answer is correct.")
    topic: str = Field(default="", description="Short topic tag, at most five words.")
    difficulty: Literal["easy", "medium", "hard"] = Field(default="medium")
    source_page: int | None = Field(default=None, description="Page in the source document.")

    @field_validator("question_type", mode="before")
    @classmethod
    def _coerce_type(cls, value):
        key = " ".join(str(value or "mcq").strip().lower().replace("-", " ").split())
        return _QUESTION_TYPE_ALIASES.get(key, _QUESTION_TYPE_ALIASES.get(key.replace(" ", "_"), "mcq"))

    @field_validator("options", mode="before")
    @classmethod
    def _coerce_options(cls, value):
        if value is None:
            return []
        if isinstance(value, str):
            return [value]
        return [str(item) for item in value]

    @field_validator("rubric", mode="before")
    @classmethod
    def _coerce_rubric(cls, value):
        if value is None:
            return []
        if isinstance(value, str):
            value = value.splitlines()
        return [" ".join(str(item).split()) for item in value if str(item).strip()][:8]

    @field_validator("answer_text", mode="before")
    @classmethod
    def _coerce_answer_text(cls, value):
        return " ".join(str(value or "").split())

    @model_validator(mode="after")
    def _check_answer_key(self):
        if self.question_type == "short_answer":
            if not self.answer_text:
                raise ValueError("A short_answer question needs an answer_text.")
            self.options = []
            self.correct_index = 0
        elif self.question_type == "true_false":
            if self.options:
                if self.correct_index >= len(self.options):
                    raise ValueError("correct_index is out of range for the options.")
                index = _true_false_option_index(self.options[self.correct_index])
                if index is None:
                    raise ValueError('A true_false question needs the options ["True", "False"].')
                self.correct_index = index
            elif self.correct_index > 1:
                raise ValueError("correct_index of a true_false question must be 0 or 1.")
            self.options = list(TRUE_FALSE_OPTIONS)
        else:
            if len(self.options) < 2:
                raise ValueError("A question needs at least two options.")
            if self.correct_index >= len(self.options):
                raise ValueError(
                    f"correct_index {self.correct_index} is out of range for "
                    f"{len(self.options)} options."
                )
        return self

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
        """The text of the correct option (the model answer of a short answer)."""
        if self.question_type == "short_answer":
            return self.answer_text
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


# --------------------------------------------------------------------------
# Self-checking tutor: one batched judgement of every claim of an answer
# --------------------------------------------------------------------------
_VERDICT_SYNONYMS = {
    "supported": "supported",
    "support": "supported",
    "fully supported": "supported",
    "entailed": "supported",
    "yes": "supported",
    "partial": "partial",
    "partially": "partial",
    "partially supported": "partial",
    "partly supported": "partial",
    "partly": "partial",
    "unsupported": "unsupported",
    "not supported": "unsupported",
    "not in material": "unsupported",
    "not found": "unsupported",
    "no evidence": "unsupported",
    "neutral": "unsupported",
    "no": "unsupported",
    "contradicted": "contradicted",
    "contradiction": "contradicted",
    "contradicts": "contradicted",
    "refuted": "contradicted",
    "false": "contradicted",
}


class ClaimJudgement(BaseModel):
    """The judge's verdict on one numbered claim."""

    claim: int = Field(ge=1)
    verdict: Literal["supported", "partial", "unsupported", "contradicted"]
    evidence: str | None = Field(default=None, description="Id of the best evidence sentence, e.g. E3.")
    reason: str = Field(default="", max_length=400)

    @field_validator("verdict", mode="before")
    @classmethod
    def _normalise_verdict(cls, value):
        key = " ".join(str(value or "").strip().lower().replace("_", " ").replace("-", " ").split())
        return _VERDICT_SYNONYMS.get(key, key)

    @field_validator("evidence", mode="before")
    @classmethod
    def _normalise_evidence(cls, value):
        if value is None:
            return None
        text = str(value).strip().upper()
        if not text or text in {"NULL", "NONE", "N/A", "-"}:
            return None
        digits = "".join(ch for ch in text if ch.isdigit())
        return f"E{digits}" if digits else None

    @field_validator("reason", mode="before")
    @classmethod
    def _short_reason(cls, value):
        return str(value or "").strip()[:400]


class VerificationOutput(BaseModel):
    """All verdicts of one answer."""

    verdicts: list[ClaimJudgement] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def _accept_a_bare_list(cls, data):
        if isinstance(data, list):
            return {"verdicts": data}
        if isinstance(data, dict) and "verdicts" not in data:
            for key in ("claims", "results", "judgements", "judgments"):
                if isinstance(data.get(key), list):
                    return {"verdicts": data[key]}
        return data


class MarkedPoint(BaseModel):
    """One point of a marking scheme and how the answer did on it."""

    point: str = Field(description="What a full-marks answer must say.")
    marks: float = Field(default=1.0, description="Marks the point is worth.")
    awarded: float = Field(default=0.0, description="Marks the answer earns on it.")
    status: Literal["made", "partial", "missing"] = Field(default="missing")
    quote: str = Field(default="", description="The student's own words that earned it.")
    source: int | None = Field(default=None, description="Number of the passage the point comes from.")

    @field_validator("status", mode="before")
    @classmethod
    def _coerce_status(cls, value):
        value = str(value or "").strip().lower()
        return value if value in ("made", "partial", "missing") else "missing"

    @field_validator("source", mode="before")
    @classmethod
    def _coerce_source(cls, value):
        try:
            return int(str(value).strip().strip("[]"))
        except (TypeError, ValueError):
            return None


class MarkedAnswer(BaseModel):
    """A written exam answer marked against a scheme built from the material."""

    points: list[MarkedPoint] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list, description="Statements the material contradicts.")
    comment: str = Field(default="", description="The examiner's comment.")
    model_answer: str = Field(default="", description="An answer worth full marks.")
    next_time: str = Field(default="", description="One specific thing to do next time.")

    @field_validator("errors", mode="before")
    @classmethod
    def _coerce_errors(cls, value):
        if value is None:
            return []
        if isinstance(value, str):
            return [value] if value.strip() else []
        return [str(item) for item in value if str(item).strip()]
