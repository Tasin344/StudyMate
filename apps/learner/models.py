"""Learner model: a concept map per course and a mastery estimate per student.

* ``Concept`` / ``ConceptEdge`` form the course's concept map, extracted from
  its documents (``apps.learner.extraction``).  An edge points from a
  prerequisite to the concept that needs it; the map is kept acyclic.
* ``QuestionConcept`` / ``FlashcardConcept`` link existing study items to
  concepts (defined here so the quizzes app's models stay untouched).
* ``ConceptMastery`` holds the Bayesian Knowledge Tracing estimate per
  (student, concept); ``MasteryEvent`` is the append-only log of observations
  it was computed from, used for replay and evaluation.
* ``ConceptMap`` keeps the build status and the fitted BKT parameters of a
  course; ``DocumentExtraction`` caches one document's extracted concepts so a
  rebuild does not call the model again.
* ``GlossaryEntry`` is a concept's bilingual glossary card (English term,
  Bangla term, one-line Bangla explanation), written by the model once per
  concept definition (``apps.learner.glossary``).
* ``TeachBackAttempt`` is a student's own explanation of a concept, checked
  sentence by sentence against the material (``apps.learner.teachback``).
* ``PastPaper`` / ``PastQuestion`` are a course's past exam papers split into
  questions with marks, linked to concepts (``PastQuestionConcept``) for the
  exam forecast (``apps.learner.papers``, ``apps.learner.forecast``).
* ``VivaSession`` / ``VivaTurn`` are a rehearsed oral exam: the examiner's
  planned main questions, every question asked (main, probing follow-up,
  retry after a hint) with the student's answer, its verdicts and rubric
  scores, and the scorecard (``apps.learner.viva``).
"""

from __future__ import annotations

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from .text import normalize_key


class Method(models.TextChoices):
    LLM = "llm", "Language model"
    HEURISTIC = "heuristic", "Heuristic"


class Concept(models.Model):
    """One concept of a course's material."""

    course = models.ForeignKey("courses.Course", on_delete=models.CASCADE, related_name="concepts")
    name = models.CharField(max_length=150)
    key = models.CharField(max_length=150, help_text="Normalised name used to merge duplicates.")
    description = models.TextField(blank=True, help_text="One-line definition from the material.")
    aliases = models.JSONField(default=list, blank=True, help_text="Other names (normalised keys).")
    source_document = models.ForeignKey(
        "documents.Document", on_delete=models.SET_NULL, null=True, blank=True, related_name="concepts",
    )
    source_page = models.PositiveIntegerField(null=True, blank=True)
    method = models.CharField(max_length=10, choices=Method.choices, default=Method.HEURISTIC)
    importance = models.FloatField(default=0.0, help_text="Extraction score; the map keeps the top concepts.")
    order = models.PositiveIntegerField(default=0, help_text="Order of first appearance in the material.")
    questions = models.ManyToManyField(
        "quizzes.Question", through="QuestionConcept", related_name="concepts", blank=True,
    )
    flashcards = models.ManyToManyField(
        "quizzes.Flashcard", through="FlashcardConcept", related_name="concepts", blank=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["course", "order", "name"]
        constraints = [models.UniqueConstraint(fields=["course", "key"], name="learner_concept_unique_key")]
        indexes = [models.Index(fields=["course", "order"])]

    def __str__(self) -> str:
        return self.name

    def save(self, *args, **kwargs):
        self.name = (self.name or "").strip()[:150]
        if not self.key:
            self.key = normalize_key(self.name)
        super().save(*args, **kwargs)


class ConceptEdge(models.Model):
    """``prerequisite`` is needed to understand ``dependent``."""

    course = models.ForeignKey("courses.Course", on_delete=models.CASCADE, related_name="concept_edges")
    prerequisite = models.ForeignKey(Concept, on_delete=models.CASCADE, related_name="dependent_edges")
    dependent = models.ForeignKey(Concept, on_delete=models.CASCADE, related_name="prerequisite_edges")
    weight = models.FloatField(default=0.5, help_text="Strength of the dependency, 0..1.")
    evidence = models.TextField(blank=True, help_text="The sentence the dependency was read from.")
    method = models.CharField(max_length=10, choices=Method.choices, default=Method.HEURISTIC)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["course", "-weight"]
        constraints = [
            models.UniqueConstraint(fields=["prerequisite", "dependent"], name="learner_edge_unique_pair"),
            models.CheckConstraint(condition=~Q(prerequisite=F("dependent")), name="learner_edge_no_self_loop"),
        ]
        indexes = [models.Index(fields=["course"])]

    def __str__(self) -> str:
        return f"{self.prerequisite} -> {self.dependent}"


class LinkMethod(models.TextChoices):
    TOPIC = "topic", "Topic match"
    TERM = "term", "Term match"
    SIMILARITY = "similarity", "Text similarity"
    MANUAL = "manual", "Manual"


class QuestionConcept(models.Model):
    question = models.ForeignKey("quizzes.Question", on_delete=models.CASCADE, related_name="concept_links")
    concept = models.ForeignKey(Concept, on_delete=models.CASCADE, related_name="question_links")
    weight = models.FloatField(default=1.0)
    method = models.CharField(max_length=12, choices=LinkMethod.choices, default=LinkMethod.TERM)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["question", "concept"], name="learner_question_concept_unique")]

    def __str__(self) -> str:
        return f"{self.question_id} ~ {self.concept}"


class FlashcardConcept(models.Model):
    flashcard = models.ForeignKey("quizzes.Flashcard", on_delete=models.CASCADE, related_name="concept_links")
    concept = models.ForeignKey(Concept, on_delete=models.CASCADE, related_name="flashcard_links")
    weight = models.FloatField(default=1.0)
    method = models.CharField(max_length=12, choices=LinkMethod.choices, default=LinkMethod.TERM)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["flashcard", "concept"], name="learner_flashcard_concept_unique"),
        ]

    def __str__(self) -> str:
        return f"{self.flashcard_id} ~ {self.concept}"


class ConceptMastery(models.Model):
    """The current probability that ``user`` has mastered ``concept``."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="concept_mastery")
    concept = models.ForeignKey(Concept, on_delete=models.CASCADE, related_name="mastery")
    course = models.ForeignKey("courses.Course", on_delete=models.CASCADE, related_name="concept_mastery")
    probability = models.FloatField(default=0.2)
    evidence_count = models.PositiveIntegerField(default=0, help_text="Direct observations.")
    inferred_weight = models.FloatField(default=0.0, help_text="Evidence propagated from related concepts.")
    last_observed_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name_plural = "concept mastery"
        constraints = [models.UniqueConstraint(fields=["user", "concept"], name="learner_mastery_unique")]
        indexes = [models.Index(fields=["user", "course"])]

    def __str__(self) -> str:
        return f"{self.user} · {self.concept} ({self.probability:.0%})"


class MasteryEvent(models.Model):
    """One observation of a student on a concept (append-only)."""

    class Source(models.TextChoices):
        QUIZ = "quiz", "Quiz answer"
        FLASHCARD = "flashcard", "Flashcard review"
        TUTOR = "tutor", "Tutor"
        HINT = "hint", "Hint request"
        TEACHBACK = "teachback", "Teach-back explanation"
        VIVA = "viva", "Viva answer"
        WRITTEN = "written", "Written exam answer"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="mastery_events")
    concept = models.ForeignKey(Concept, on_delete=models.CASCADE, related_name="events")
    course = models.ForeignKey("courses.Course", on_delete=models.CASCADE, related_name="mastery_events")
    source = models.CharField(max_length=10, choices=Source.choices)
    score = models.FloatField(help_text="Correctness 0..1 (partial credit is fractional).")
    weight = models.FloatField(default=1.0, help_text="How strongly the observation counts.")
    p_before = models.FloatField(default=0.0)
    p_after = models.FloatField(default=0.0)
    question = models.ForeignKey(
        "quizzes.Question", on_delete=models.SET_NULL, null=True, blank=True, related_name="mastery_events",
    )
    flashcard = models.ForeignKey(
        "quizzes.Flashcard", on_delete=models.SET_NULL, null=True, blank=True, related_name="mastery_events",
    )
    attempt = models.ForeignKey(
        "quizzes.QuizAttempt", on_delete=models.SET_NULL, null=True, blank=True, related_name="mastery_events",
    )
    occurred_at = models.DateTimeField(default=timezone.now)
    replayed = models.BooleanField(default=False, help_text="Created by the backfill command.")

    class Meta:
        ordering = ["occurred_at", "id"]
        indexes = [
            models.Index(fields=["user", "course", "occurred_at"]),
            models.Index(fields=["user", "concept", "occurred_at"]),
        ]

    def __str__(self) -> str:
        return f"{self.user} · {self.concept} · {self.source} {self.score:.2f}"


class ConceptMap(models.Model):
    """Build status and fitted tracing parameters of one course's concept map."""

    class Status(models.TextChoices):
        EMPTY = "empty", "Not built"
        BUILDING = "building", "Building"
        READY = "ready", "Ready"
        FAILED = "failed", "Failed"

    course = models.OneToOneField("courses.Course", on_delete=models.CASCADE, related_name="concept_map")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.EMPTY)
    method = models.CharField(max_length=10, choices=Method.choices, blank=True)
    message = models.CharField(max_length=255, blank=True)
    concept_count = models.PositiveIntegerField(default=0)
    edge_count = models.PositiveIntegerField(default=0)
    built_at = models.DateTimeField(null=True, blank=True)
    # Bayesian Knowledge Tracing parameters (literature defaults until fitted).
    p_init = models.FloatField(default=0.2)
    p_learn = models.FloatField(default=0.15)
    p_guess = models.FloatField(default=0.2)
    p_slip = models.FloatField(default=0.1)
    fitted_on = models.PositiveIntegerField(default=0, help_text="Observations the parameters were fitted on.")
    fitted_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self) -> str:
        return f"Concept map of {self.course}"


class DocumentExtraction(models.Model):
    """The concepts and prerequisites extracted from one document (cached)."""

    document = models.OneToOneField("documents.Document", on_delete=models.CASCADE, related_name="concept_extraction")
    method = models.CharField(max_length=10, choices=Method.choices)
    model_name = models.CharField(max_length=100, blank=True)
    payload = models.JSONField(default=dict, blank=True)
    extracted_at = models.DateTimeField(auto_now=True)

    def __str__(self) -> str:
        return f"Concepts of {self.document}"


class GlossaryEntry(models.Model):
    """A concept's bilingual glossary card, cached until its definition changes."""

    concept = models.OneToOneField(Concept, on_delete=models.CASCADE, related_name="glossary_entry")
    course = models.ForeignKey("courses.Course", on_delete=models.CASCADE, related_name="glossary_entries")
    term_en = models.CharField(max_length=150, help_text="The English term (the concept's name).")
    term_bn = models.CharField(max_length=150, blank=True, help_text="Bangla term or transliteration.")
    explanation_bn = models.CharField(max_length=400, blank=True, help_text="One-line explanation in Bangla.")
    method = models.CharField(max_length=10, choices=Method.choices, default=Method.LLM)
    model_name = models.CharField(max_length=100, blank=True)
    source_hash = models.CharField(max_length=64, help_text="Hash of the name and definition it was written for.")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["course", "term_en"]
        indexes = [models.Index(fields=["course", "term_en"])]
        verbose_name_plural = "glossary entries"

    def __str__(self) -> str:
        return f"{self.term_en} · {self.term_bn or '-'}"


class TeachBackAttempt(models.Model):
    """A student's explanation of a concept, checked against the material (``apps.learner.teachback``)."""

    class InputMode(models.TextChoices):
        TEXT = "text", "Typed"
        VOICE = "voice", "Spoken"

    class Judge(models.TextChoices):
        LLM = "llm", "Language model"
        LEXICAL = "lexical", "Word matching"
        MIXED = "mixed", "Mixed"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="teachback_attempts")
    concept = models.ForeignKey(Concept, on_delete=models.CASCADE, related_name="teachback_attempts")
    course = models.ForeignKey("courses.Course", on_delete=models.CASCADE, related_name="teachback_attempts")
    text = models.TextField(help_text="The student's explanation.")
    language = models.CharField(max_length=5, default="en", help_text="Language of the explanation and the comment.")
    input_mode = models.CharField(max_length=5, choices=InputMode.choices, default=InputMode.TEXT)
    peeked = models.BooleanField(default=False, help_text="The definition was revealed before the attempt.")
    verdicts = models.JSONField(default=list, blank=True, help_text="One row per sentence of the explanation.")
    key_points = models.JSONField(default=list, blank=True, help_text="Key points of the material, covered or not.")
    missed = models.JSONField(default=list, blank=True, help_text="The key points the explanation missed.")
    score = models.PositiveSmallIntegerField(null=True, blank=True, help_text="0-100; empty when nothing was judged.")
    correctness = models.FloatField(null=True, blank=True)
    coverage = models.FloatField(null=True, blank=True)
    comment = models.TextField(blank=True, help_text="The tutor's short comment.")
    judge = models.CharField(max_length=10, choices=Judge.choices, default=Judge.LEXICAL)
    model_name = models.CharField(max_length=100, blank=True)
    latency_ms = models.PositiveIntegerField(default=0)
    mastery_before = models.FloatField(null=True, blank=True)
    mastery_after = models.FloatField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["user", "concept", "created_at"])]

    def __str__(self) -> str:
        score = "-" if self.score is None else self.score
        return f"{self.user} · {self.concept} · {score}"


class PastPaper(models.Model):
    """A past exam paper of a course, split into questions (``apps.learner.papers``).

    A past paper is not study material: it is never indexed for the tutor and
    does not appear among the course's documents.  Its questions feed the
    exam forecast (``apps.learner.forecast``).
    """

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        PROCESSING = "processing", "Processing"
        READY = "ready", "Ready"
        FAILED = "failed", "Failed"

    class Segmenter(models.TextChoices):
        LLM = "llm", "Language model"
        HEURISTIC = "heuristic", "Numbering patterns"

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="past_papers")
    course = models.ForeignKey("courses.Course", on_delete=models.CASCADE, related_name="past_papers")
    year = models.PositiveSmallIntegerField(help_text="The year the exam was sat.")
    term = models.CharField(max_length=100, blank=True, help_text='Exam or term name, e.g. "Final" or "Midterm".')
    original_filename = models.CharField(max_length=255)
    file = models.FileField(upload_to="past_papers/%Y/%m/")
    file_type = models.CharField(max_length=10)
    file_size = models.PositiveIntegerField(default=0, help_text="Size in bytes.")
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    status_message = models.CharField(max_length=255, blank=True)
    text = models.TextField(blank=True, help_text="The extracted text (kept to split the paper again).")
    segmenter = models.CharField(max_length=10, choices=Segmenter.choices, blank=True)
    model_name = models.CharField(max_length=100, blank=True)
    question_count = models.PositiveIntegerField(default=0)
    total_marks = models.FloatField(default=0.0, help_text="Sum of the questions' marks.")
    full_marks = models.FloatField(null=True, blank=True, help_text='"Full marks" printed on the paper, if any.')
    linked_at = models.DateTimeField(null=True, blank=True, help_text="When its questions were last linked.")
    processed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["course", "-year", "-created_at"]
        indexes = [models.Index(fields=["owner", "course", "year"])]

    def __str__(self) -> str:
        return f"{self.course} · {self.year} {self.term}".strip()

    @property
    def label(self) -> str:
        return f"{self.year} {self.term}".strip()


class PastQuestion(models.Model):
    """One (sub-)question of a past paper with its marks and concepts."""

    paper = models.ForeignKey(PastPaper, on_delete=models.CASCADE, related_name="questions")
    course = models.ForeignKey("courses.Course", on_delete=models.CASCADE, related_name="past_questions")
    number = models.CharField(max_length=30, help_text='As printed, normalised: "2(b)(ii)".')
    order = models.PositiveIntegerField(default=0)
    text = models.TextField()
    context = models.TextField(blank=True, help_text="The stem of the main question it belongs to.")
    marks = models.FloatField(null=True, blank=True, help_text="Empty when the paper does not say.")
    concepts = models.ManyToManyField(Concept, through="PastQuestionConcept", related_name="past_questions",
                                      blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["paper", "order"]
        indexes = [models.Index(fields=["course", "paper"])]

    def __str__(self) -> str:
        return f"{self.paper.label} Q{self.number}"


class PastQuestionConcept(models.Model):
    """``question`` asks about ``concept`` (``confidence`` 0..1)."""

    question = models.ForeignKey(PastQuestion, on_delete=models.CASCADE, related_name="concept_links")
    concept = models.ForeignKey(Concept, on_delete=models.CASCADE, related_name="past_question_links")
    confidence = models.FloatField(default=1.0)
    method = models.CharField(max_length=12, choices=LinkMethod.choices, default=LinkMethod.TERM)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["question", "concept"], name="learner_past_question_concept_unique"),
        ]

    def __str__(self) -> str:
        return f"{self.question_id} ~ {self.concept}"


class WrittenAnswer(models.Model):
    """A written exam answer (typed, or photographed and read) marked out of its question's marks.

    Photos are not kept: ``answer`` is the text the student checked before marking.
    ``result`` is :func:`apps.learner.marking.payload` - the scheme's points with
    marks, awards, the student's quotes and sources, errors, comment, model answer.
    """

    class Source(models.TextChoices):
        TYPED = "typed", "Typed"
        PHOTO = "photo", "Photographed"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="written_answers")
    course = models.ForeignKey("courses.Course", on_delete=models.CASCADE, related_name="written_answers")
    past_question = models.ForeignKey(PastQuestion, on_delete=models.SET_NULL, null=True, blank=True,
                                      related_name="written_answers")
    question = models.TextField()
    marks = models.FloatField(help_text="Marks the question is worth.")
    answer = models.TextField(help_text="As typed, or as read from the photos and checked by the student.")
    source = models.CharField(max_length=6, choices=Source.choices, default=Source.TYPED)
    awarded = models.FloatField(default=0.0)
    result = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["user", "course", "-created_at"])]

    def __str__(self) -> str:
        return f"{self.user} · {self.awarded:g}/{self.marks:g} · {self.question[:40]}"


class VivaSession(models.Model):
    """A rehearsed oral exam on a course (``apps.learner.viva``)."""

    class Status(models.TextChoices):
        ACTIVE = "active", "In progress"
        FINISHED = "finished", "Finished"

    class Planner(models.TextChoices):
        LLM = "llm", "Language model"
        TEMPLATE = "template", "Question templates"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="viva_sessions")
    course = models.ForeignKey("courses.Course", on_delete=models.CASCADE, related_name="viva_sessions")
    topic = models.ForeignKey(
        Concept, on_delete=models.SET_NULL, null=True, blank=True, related_name="viva_sessions",
        help_text="The concept the student chose; empty when the examiner picked the concepts.",
    )
    language = models.CharField(max_length=5, default="en", help_text="Language of the questions and reactions.")
    length = models.PositiveSmallIntegerField(default=5, help_text="Number of main questions planned.")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ACTIVE)
    plan = models.JSONField(default=list, blank=True, help_text="The main questions: concept, question, why chosen.")
    planner = models.CharField(max_length=10, choices=Planner.choices, default=Planner.TEMPLATE)
    model_name = models.CharField(max_length=100, blank=True)
    score = models.PositiveSmallIntegerField(null=True, blank=True, help_text="Overall 0-100 when finished.")
    grade = models.CharField(max_length=3, blank=True, help_text="Letter grade of the overall score.")
    scorecard = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["user", "course", "created_at"])]

    def __str__(self) -> str:
        return f"{self.user} · {self.course} · viva {self.pk}"


class VivaTurn(models.Model):
    """One question of a viva and the student's answer to it."""

    class Kind(models.TextChoices):
        MAIN = "main", "Main question"
        PROBE = "probe", "Probing follow-up"
        RETRY = "retry", "Retry after a hint"

    class Action(models.TextChoices):
        NEXT = "next", "Next question"
        PROBE = "probe", "Probing follow-up"
        HINT = "hint", "Hint and retry"
        FINISH = "finish", "End of the viva"

    class Band(models.TextChoices):
        STRONG = "strong", "Strong"
        PARTIAL = "partial", "Partial"
        WEAK = "weak", "Weak"
        UNJUDGED = "unjudged", "Could not be judged"

    session = models.ForeignKey(VivaSession, on_delete=models.CASCADE, related_name="turns")
    concept = models.ForeignKey(Concept, on_delete=models.SET_NULL, null=True, blank=True, related_name="viva_turns")
    number = models.PositiveSmallIntegerField(help_text="1-based number of the main question it belongs to.")
    position = models.PositiveSmallIntegerField(help_text="Order of the turn within the session.")
    kind = models.CharField(max_length=6, choices=Kind.choices, default=Kind.MAIN)
    question = models.TextField()
    hint = models.TextField(blank=True, help_text="The hint the examiner gave before a retry.")
    focus = models.JSONField(default=dict, blank=True, help_text="The key point a follow-up probes.")
    answer = models.TextField(blank=True)
    input_mode = models.CharField(max_length=5, choices=TeachBackAttempt.InputMode.choices,
                                  default=TeachBackAttempt.InputMode.TEXT)
    verdicts = models.JSONField(default=list, blank=True, help_text="One row per sentence of the answer.")
    expected = models.JSONField(default=list, blank=True, help_text="The key points the question asks for.")
    missed = models.JSONField(default=list, blank=True, help_text="Expected key points the answer missed.")
    rubric = models.JSONField(default=dict, blank=True, help_text="accuracy, completeness, terminology, clarity 0-5.")
    score = models.PositiveSmallIntegerField(null=True, blank=True, help_text="0-100 from the rubric.")
    band = models.CharField(max_length=8, choices=Band.choices, blank=True)
    action = models.CharField(max_length=6, choices=Action.choices, blank=True,
                              help_text="What the examiner did after the answer.")
    reaction = models.TextField(blank=True, help_text="The examiner's reaction to the answer.")
    judge = models.CharField(max_length=10, choices=TeachBackAttempt.Judge.choices, blank=True)
    model_name = models.CharField(max_length=100, blank=True)
    latency_ms = models.PositiveIntegerField(default=0)
    mastery_before = models.FloatField(null=True, blank=True)
    mastery_after = models.FloatField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    answered_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["session", "position"]
        constraints = [models.UniqueConstraint(fields=["session", "position"], name="learner_viva_turn_position")]

    def __str__(self) -> str:
        return f"viva {self.session_id} · Q{self.number} {self.kind}"


class WatchPlan(models.Model):
    """A student's watch plan for one course: a few videos for what most needs fixing.

    See apps/learner/watchplan.py and docs/superpowers/specs/2026-11-20-watch-plan-design.md.
    """

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="watch_plans")
    course = models.ForeignKey("courses.Course", on_delete=models.CASCADE, related_name="watch_plans")
    language = models.CharField(max_length=4, default="auto")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "course"], name="learner_watchplan_unique")]

    def __str__(self) -> str:
        return f"{self.user} · {self.course} watch plan"


class WatchItem(models.Model):
    """One video of a watch plan: the concept, why it is there, and how the student got on."""

    class Status(models.TextChoices):
        TODO = "todo", "To watch"
        WATCHED = "watched", "Watched"

    plan = models.ForeignKey(WatchPlan, on_delete=models.CASCADE, related_name="items")
    concept = models.ForeignKey(Concept, on_delete=models.SET_NULL, null=True, blank=True, related_name="watch_items")
    topic = models.CharField(max_length=150, help_text="The concept's name (kept if the concept goes).")
    position = models.PositiveIntegerField(default=0)
    reason = models.JSONField(default=dict, blank=True, help_text="{kind: missed|exam|weak|start, ...}")
    video = models.JSONField(null=True, blank=True, help_text="The video shown (None: only a search link).")
    alternatives = models.JSONField(default=list, blank=True)
    search_url = models.URLField(max_length=500, blank=True)
    moment = models.JSONField(null=True, blank=True, help_text="{found, start, end, quote} for the video shown.")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.TODO)
    mastery_before = models.FloatField(null=True, blank=True)
    check_quiz = models.ForeignKey("quizzes.Quiz", on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name="watch_items")
    watched_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["plan", "position"]

    def __str__(self) -> str:
        return f"{self.plan} · {self.topic}"
