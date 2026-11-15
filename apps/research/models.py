"""The classmate study: does the root-cause repair make students learn more?

A two-arm randomised study run inside StudyMate (docs/research/protocol.md):

* ``Study``: what staff set up (course scope, duration, test size, consent
  text and its version, the randomisation seed).
* ``Arm``: *repair* (root-cause card and repair sessions, as built) or
  *control* (the same app with a plain "review your weakest topic" hint).
* ``Enrollment``: one student in one study - consent, the pre-test stratum,
  the arm they were randomised to, scores, withdrawal.  Research data points
  at the enrolment, never at the user's name; exports use a keyed hash.
* ``Assessment`` / ``AssessmentItem``: the pre- and post-test, two parallel
  forms built from the same blueprint per concept.
* ``StudyEvent``: the exposure log (repair sessions, reviews, quizzes,
  teach-backs) between randomisation and the post-test.
"""

from __future__ import annotations

import secrets

from django.conf import settings
from django.db import models
from django.utils import timezone


def _new_seed() -> int:
    return secrets.randbelow(2**31 - 1) + 1


class Study(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        RECRUITING = "recruiting", "Recruiting"
        RUNNING = "running", "Running (closed to new students)"
        CLOSED = "closed", "Closed"

    class Scope(models.TextChoices):
        CODES = "codes", "Courses with these codes"
        ANY = "any", "Any course with a concept map"

    title = models.CharField(max_length=200)
    description = models.TextField(blank=True, help_text="One or two plain-language sentences shown to students.")
    scope = models.CharField(max_length=10, choices=Scope.choices, default=Scope.CODES)
    course_codes = models.JSONField(default=list, blank=True, help_text="Course codes in scope (scope = codes).")
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.DRAFT, db_index=True)
    starts_on = models.DateField(null=True, blank=True, help_text="First day students may join (optional).")
    ends_on = models.DateField(null=True, blank=True, help_text="Last day students may join (optional).")
    duration_days = models.PositiveSmallIntegerField(default=7, help_text="Days between the pre-test and the post-test.")
    post_test_open = models.BooleanField(default=False, help_text="Staff opened the post-test before it was due.")
    concepts_per_test = models.PositiveSmallIntegerField(default=5)
    items_per_concept = models.PositiveSmallIntegerField(default=2, help_text="1 or 2 items per concept and test.")
    consent_version = models.CharField(max_length=20, default="1.0")
    consent_text_en = models.TextField(blank=True)
    consent_text_bn = models.TextField(blank=True)
    seed = models.PositiveBigIntegerField(default=_new_seed, help_text="Seed of the randomisation sequence.")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="studies_created"
    )
    opened_at = models.DateTimeField(null=True, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name_plural = "studies"

    def __str__(self) -> str:
        return self.title

    @property
    def test_size(self) -> int:
        return self.concepts_per_test * self.items_per_concept


class Arm(models.Model):
    class Key(models.TextChoices):
        REPAIR = "repair", "Root-cause repair"
        CONTROL = "control", "Plain review (control)"

    study = models.ForeignKey(Study, on_delete=models.CASCADE, related_name="arms")
    key = models.CharField(max_length=10, choices=Key.choices)
    label = models.CharField(max_length=100)

    class Meta:
        ordering = ["study", "key"]
        constraints = [models.UniqueConstraint(fields=["study", "key"], name="research_arm_unique_key")]

    def __str__(self) -> str:
        return f"{self.study} · {self.label}"


class Enrollment(models.Model):
    class Stratum(models.TextChoices):
        LOW = "low", "Pre-test below 1/3"
        MID = "mid", "Pre-test 1/3 to 2/3"
        HIGH = "high", "Pre-test above 2/3"

    study = models.ForeignKey(Study, on_delete=models.CASCADE, related_name="enrollments")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="study_enrollments")
    course = models.ForeignKey(
        "courses.Course", null=True, blank=True, on_delete=models.SET_NULL, related_name="study_enrollments",
        help_text="The student's course the tests are built from.",
    )
    arm = models.ForeignKey(Arm, null=True, blank=True, on_delete=models.PROTECT, related_name="enrollments")
    consented_at = models.DateTimeField(default=timezone.now)
    consent_version = models.CharField(max_length=20)
    form_order = models.CharField(max_length=2, default="AB", help_text="Test form of the pre-test, then the post-test.")
    stratum = models.CharField(max_length=4, choices=Stratum.choices, blank=True)
    assignment_index = models.PositiveIntegerField(null=True, blank=True, help_text="Position in the stratum's sequence.")
    assigned_at = models.DateTimeField(null=True, blank=True)
    post_due_at = models.DateTimeField(null=True, blank=True)
    pre_score = models.FloatField(null=True, blank=True)
    post_score = models.FloatField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    withdrawn_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["study", "created_at"]
        constraints = [models.UniqueConstraint(fields=["study", "user"], name="research_enrollment_once")]
        indexes = [models.Index(fields=["user", "withdrawn_at", "completed_at"])]

    def __str__(self) -> str:
        return f"Enrolment #{self.pk} in {self.study}"


class Assessment(models.Model):
    class Kind(models.TextChoices):
        PRE = "pre", "Pre-test"
        POST = "post", "Post-test"

    enrollment = models.ForeignKey(Enrollment, on_delete=models.CASCADE, related_name="assessments")
    kind = models.CharField(max_length=4, choices=Kind.choices)
    form = models.CharField(max_length=1, help_text="Parallel form A or B.")
    created_at = models.DateTimeField(auto_now_add=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    score = models.FloatField(null=True, blank=True, help_text="Percent correct, 0..100.")
    per_concept = models.JSONField(default=dict, blank=True, help_text="Concept id -> share correct (0..1).")

    class Meta:
        ordering = ["enrollment", "kind"]
        constraints = [models.UniqueConstraint(fields=["enrollment", "kind"], name="research_assessment_once")]

    def __str__(self) -> str:
        return f"{self.get_kind_display()} (form {self.form}) of enrolment #{self.enrollment_id}"


class AssessmentItem(models.Model):
    class QuestionType(models.TextChoices):
        MCQ = "mcq", "Multiple choice"
        TRUE_FALSE = "true_false", "True / false"

    class Stem(models.TextChoices):
        DESCRIBE = "describe", "Which statement describes the concept?"
        IDENTIFY = "identify", "Which concept does the statement describe?"
        STATEMENT = "statement", "True or false: the statement describes the concept"

    assessment = models.ForeignKey(Assessment, on_delete=models.CASCADE, related_name="items")
    order = models.PositiveSmallIntegerField(default=0)
    concept = models.ForeignKey(
        "learner.Concept", null=True, blank=True, on_delete=models.SET_NULL, related_name="study_items"
    )
    concept_name = models.CharField(max_length=150)
    slot = models.PositiveSmallIntegerField(default=1, help_text="Blueprint slot of the concept (1 or 2).")
    stem = models.CharField(max_length=10, choices=Stem.choices)
    statement = models.TextField(blank=True, help_text="The quoted statement of identify / true-false items.")
    question_type = models.CharField(max_length=10, choices=QuestionType.choices)
    options = models.JSONField(default=list, blank=True)
    correct_index = models.PositiveSmallIntegerField(default=0)
    answer = models.SmallIntegerField(null=True, blank=True, help_text="Chosen option index.")
    is_correct = models.BooleanField(null=True, blank=True)

    class Meta:
        ordering = ["assessment", "order"]

    def __str__(self) -> str:
        return f"Item {self.order + 1} ({self.stem}) on {self.concept_name}"


class StudyEvent(models.Model):
    class Kind(models.TextChoices):
        REPAIR_STARTED = "repair_started", "Repair session started"
        REPAIR_FINISHED = "repair_finished", "Repair quiz finished"
        REVIEW = "review", "Flashcard reviewed"
        QUIZ = "quiz", "Quiz finished"
        TEACHBACK = "teachback", "Teach-back explanation"
        VIVA = "viva", "Viva answer"

    enrollment = models.ForeignKey(Enrollment, on_delete=models.CASCADE, related_name="events")
    kind = models.CharField(max_length=16, choices=Kind.choices)
    at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["enrollment", "at"]
        indexes = [models.Index(fields=["enrollment", "kind"])]

    def __str__(self) -> str:
        return f"{self.get_kind_display()} · enrolment #{self.enrollment_id}"
