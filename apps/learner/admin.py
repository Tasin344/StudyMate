from django.contrib import admin

from apps.core.admin_tools import ReadOnlyAdminMixin

from .models import (
    Concept,
    ConceptEdge,
    ConceptMap,
    ConceptMastery,
    DocumentExtraction,
    FlashcardConcept,
    GlossaryEntry,
    MasteryEvent,
    PastPaper,
    PastQuestion,
    PastQuestionConcept,
    QuestionConcept,
    TeachBackAttempt,
    VivaSession,
    VivaTurn,
    WatchItem,
    WatchPlan,
    WrittenAnswer,
)


class PrerequisiteInline(admin.TabularInline):
    model = ConceptEdge
    fk_name = "dependent"
    extra = 0
    fields = ("prerequisite", "weight", "method", "evidence")
    raw_id_fields = ("prerequisite",)
    verbose_name = "prerequisite"
    verbose_name_plural = "prerequisites"


@admin.register(Concept)
class ConceptAdmin(admin.ModelAdmin):
    list_display = ("name", "course", "method", "source_document", "source_page", "importance", "order")
    list_filter = ("method",)
    search_fields = ("name", "key", "description", "course__code", "course__title")
    list_select_related = ("course", "source_document")
    raw_id_fields = ("course", "source_document")
    readonly_fields = ("id", "key", "created_at", "updated_at")
    date_hierarchy = "created_at"
    inlines = [PrerequisiteInline]
    list_per_page = 50


@admin.register(ConceptEdge)
class ConceptEdgeAdmin(admin.ModelAdmin):
    list_display = ("prerequisite", "dependent", "course", "weight", "method")
    list_filter = ("method",)
    search_fields = ("prerequisite__name", "dependent__name", "evidence", "course__code")
    list_select_related = ("prerequisite", "dependent", "course")
    raw_id_fields = ("course", "prerequisite", "dependent")
    readonly_fields = ("id", "created_at")
    date_hierarchy = "created_at"
    list_per_page = 50


@admin.register(QuestionConcept)
class QuestionConceptAdmin(admin.ModelAdmin):
    list_display = ("question", "concept", "weight", "method")
    list_filter = ("method",)
    search_fields = ("question__text", "concept__name")
    list_select_related = ("question", "concept")
    raw_id_fields = ("question", "concept")
    readonly_fields = ("id",)
    list_per_page = 50


@admin.register(FlashcardConcept)
class FlashcardConceptAdmin(admin.ModelAdmin):
    list_display = ("flashcard", "concept", "weight", "method")
    list_filter = ("method",)
    search_fields = ("flashcard__front", "concept__name")
    list_select_related = ("flashcard", "concept")
    raw_id_fields = ("flashcard", "concept")
    readonly_fields = ("id",)
    list_per_page = 50


@admin.register(ConceptMastery)
class ConceptMasteryAdmin(admin.ModelAdmin):
    list_display = ("user", "concept", "course", "probability", "evidence_count", "inferred_weight", "updated_at")
    search_fields = ("user__username", "user__email", "concept__name", "course__code")
    list_select_related = ("user", "concept", "course")
    raw_id_fields = ("user", "concept", "course")
    readonly_fields = ("id", "updated_at")
    date_hierarchy = "updated_at"
    list_per_page = 50


@admin.register(MasteryEvent)
class MasteryEventAdmin(ReadOnlyAdminMixin, admin.ModelAdmin):
    list_display = ("occurred_at", "user", "concept", "source", "score", "weight", "p_before", "p_after", "replayed")
    list_filter = ("source", "replayed")
    search_fields = ("user__username", "concept__name", "course__code")
    list_select_related = ("user", "concept", "course")
    raw_id_fields = ("user", "concept", "course", "question", "flashcard", "attempt")
    readonly_fields = ("id",)
    date_hierarchy = "occurred_at"
    list_per_page = 50


@admin.register(ConceptMap)
class ConceptMapAdmin(admin.ModelAdmin):
    list_display = ("course", "status", "method", "concept_count", "edge_count", "built_at", "fitted_on")
    list_filter = ("status", "method")
    search_fields = ("course__code", "course__title", "message")
    list_select_related = ("course",)
    raw_id_fields = ("course",)
    readonly_fields = ("id", "built_at", "fitted_at", "updated_at")
    date_hierarchy = "updated_at"
    list_per_page = 50


@admin.register(DocumentExtraction)
class DocumentExtractionAdmin(ReadOnlyAdminMixin, admin.ModelAdmin):
    list_display = ("document", "method", "model_name", "extracted_at")
    list_filter = ("method",)
    search_fields = ("document__title", "model_name")
    list_select_related = ("document",)
    raw_id_fields = ("document",)
    readonly_fields = ("id", "extracted_at")
    date_hierarchy = "extracted_at"
    list_per_page = 50


@admin.register(GlossaryEntry)
class GlossaryEntryAdmin(admin.ModelAdmin):
    list_display = ("term_en", "term_bn", "course", "method", "model_name", "updated_at")
    list_filter = ("method",)
    search_fields = ("term_en", "term_bn", "explanation_bn", "course__code", "course__title")
    list_select_related = ("course",)
    raw_id_fields = ("concept", "course")
    readonly_fields = ("id", "source_hash", "created_at", "updated_at")
    date_hierarchy = "updated_at"
    list_per_page = 50


@admin.register(TeachBackAttempt)
class TeachBackAttemptAdmin(ReadOnlyAdminMixin, admin.ModelAdmin):
    list_display = ("created_at", "user", "concept", "course", "score", "judge", "language", "input_mode", "peeked")
    list_filter = ("judge", "language", "input_mode", "peeked")
    search_fields = ("user__username", "concept__name", "course__code", "text")
    list_select_related = ("user", "concept", "course")
    raw_id_fields = ("user", "concept", "course")
    readonly_fields = ("id", "created_at")
    date_hierarchy = "created_at"
    list_per_page = 50


class PastQuestionInline(admin.TabularInline):
    model = PastQuestion
    extra = 0
    fields = ("number", "marks", "text")
    readonly_fields = ("number", "marks", "text")
    can_delete = False
    show_change_link = True


@admin.register(PastPaper)
class PastPaperAdmin(admin.ModelAdmin):
    list_display = ("__str__", "owner", "year", "term", "status", "segmenter", "question_count", "total_marks",
                    "created_at")
    list_filter = ("status", "segmenter", "file_type")
    search_fields = ("owner__username", "course__code", "course__title", "term", "original_filename")
    list_select_related = ("owner", "course")
    raw_id_fields = ("owner", "course")
    readonly_fields = ("id", "file_size", "question_count", "total_marks", "linked_at", "processed_at", "created_at",
                       "updated_at")
    date_hierarchy = "created_at"
    inlines = [PastQuestionInline]
    list_per_page = 50


class PastQuestionConceptInline(admin.TabularInline):
    model = PastQuestionConcept
    extra = 0
    fields = ("concept", "confidence", "method")
    raw_id_fields = ("concept",)


@admin.register(PastQuestion)
class PastQuestionAdmin(admin.ModelAdmin):
    list_display = ("__str__", "course", "number", "marks", "created_at")
    search_fields = ("text", "context", "course__code", "paper__term")
    list_select_related = ("paper", "paper__course", "course")
    raw_id_fields = ("paper", "course")
    readonly_fields = ("id", "created_at")
    date_hierarchy = "created_at"
    inlines = [PastQuestionConceptInline]
    list_per_page = 50


@admin.register(PastQuestionConcept)
class PastQuestionConceptAdmin(admin.ModelAdmin):
    list_display = ("question", "concept", "confidence", "method")
    list_filter = ("method",)
    search_fields = ("concept__name", "question__text")
    list_select_related = ("question", "question__paper", "question__paper__course", "concept")
    raw_id_fields = ("question", "concept")
    readonly_fields = ("id",)
    list_per_page = 50


class VivaTurnInline(admin.TabularInline):
    model = VivaTurn
    extra = 0
    fields = ("position", "number", "kind", "question", "score", "band", "action")
    readonly_fields = fields
    can_delete = False
    show_change_link = True


@admin.register(VivaSession)
class VivaSessionAdmin(ReadOnlyAdminMixin, admin.ModelAdmin):
    list_display = ("created_at", "user", "course", "topic", "status", "length", "score", "grade", "language",
                    "planner")
    list_filter = ("status", "language", "planner", "grade")
    search_fields = ("user__username", "course__code", "course__title", "topic__name")
    list_select_related = ("user", "course", "topic")
    raw_id_fields = ("user", "course", "topic")
    readonly_fields = ("id", "created_at", "updated_at", "finished_at")
    date_hierarchy = "created_at"
    inlines = [VivaTurnInline]
    list_per_page = 50


@admin.register(WrittenAnswer)
class WrittenAnswerAdmin(ReadOnlyAdminMixin, admin.ModelAdmin):
    list_display = ("created_at", "user", "course", "awarded", "marks", "source", "past_question")
    list_filter = ("source",)
    search_fields = ("user__username", "course__code", "question")
    list_select_related = ("user", "course", "past_question__paper")
    raw_id_fields = ("user", "course", "past_question")
    readonly_fields = ("created_at",)
    date_hierarchy = "created_at"
    list_per_page = 50


@admin.register(VivaTurn)
class VivaTurnAdmin(ReadOnlyAdminMixin, admin.ModelAdmin):
    list_display = ("created_at", "session", "number", "kind", "concept", "score", "band", "action", "judge",
                    "input_mode")
    list_filter = ("kind", "band", "action", "judge", "input_mode")
    search_fields = ("session__user__username", "concept__name", "question", "answer")
    list_select_related = ("session__user", "concept")
    raw_id_fields = ("session", "concept")
    readonly_fields = ("id", "created_at", "answered_at")
    date_hierarchy = "created_at"
    list_per_page = 50


@admin.register(WatchPlan)
class WatchPlanAdmin(ReadOnlyAdminMixin, admin.ModelAdmin):
    list_display = ("updated_at", "user", "course", "language")
    list_filter = ("language",)
    search_fields = ("user__username", "course__code", "course__title")
    list_select_related = ("user", "course")
    raw_id_fields = ("user", "course")
    readonly_fields = ("id", "created_at", "updated_at")
    date_hierarchy = "updated_at"
    list_per_page = 50


@admin.register(WatchItem)
class WatchItemAdmin(ReadOnlyAdminMixin, admin.ModelAdmin):
    list_display = ("plan", "position", "topic", "status", "mastery_before", "watched_at")
    list_filter = ("status",)
    search_fields = ("plan__user__username", "topic", "plan__course__code")
    list_select_related = ("plan__user", "plan__course")
    raw_id_fields = ("plan", "concept", "check_quiz")
    readonly_fields = ("id",)
    list_per_page = 50
