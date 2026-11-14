from django.contrib import admin

from apps.core.admin_tools import ReadOnlyAdminMixin

from .models import Arm, Assessment, AssessmentItem, Enrollment, Study, StudyEvent


class ArmInline(admin.TabularInline):
    model = Arm
    extra = 0
    fields = ("key", "label")


@admin.register(Study)
class StudyAdmin(admin.ModelAdmin):
    list_display = ("title", "status", "scope", "duration_days", "test_size", "consent_version", "created_at")
    list_filter = ("status", "scope")
    search_fields = ("title", "description")
    list_select_related = ("created_by",)
    raw_id_fields = ("created_by",)
    date_hierarchy = "created_at"
    readonly_fields = ("seed", "opened_at", "closed_at", "created_at", "updated_at")
    inlines = [ArmInline]


@admin.register(Arm)
class ArmAdmin(admin.ModelAdmin):
    list_display = ("label", "key", "study")
    list_filter = ("key",)
    search_fields = ("label", "study__title")
    list_select_related = ("study",)
    raw_id_fields = ("study",)


@admin.register(Enrollment)
class EnrollmentAdmin(ReadOnlyAdminMixin, admin.ModelAdmin):
    """Read-only: enrolments change only through the study flow (consent, tests, withdrawal)."""

    list_display = ("id", "study", "arm", "stratum", "pre_score", "post_score", "consented_at", "completed_at",
                    "withdrawn_at")
    list_filter = ("study", "arm__key", "stratum")
    search_fields = ("study__title",)
    list_select_related = ("study", "arm")
    raw_id_fields = ("study", "user", "course", "arm")
    date_hierarchy = "consented_at"
    readonly_fields = ("created_at",)


class AssessmentItemInline(admin.TabularInline):
    model = AssessmentItem
    extra = 0
    can_delete = False
    fields = ("order", "concept_name", "stem", "question_type", "answer", "is_correct")
    readonly_fields = fields

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Assessment)
class AssessmentAdmin(ReadOnlyAdminMixin, admin.ModelAdmin):
    list_display = ("id", "enrollment", "kind", "form", "score", "created_at", "submitted_at")
    list_filter = ("kind", "form")
    search_fields = ("enrollment__study__title",)
    list_select_related = ("enrollment", "enrollment__study")
    raw_id_fields = ("enrollment",)
    date_hierarchy = "created_at"
    readonly_fields = ("created_at",)
    inlines = [AssessmentItemInline]


@admin.register(AssessmentItem)
class AssessmentItemAdmin(ReadOnlyAdminMixin, admin.ModelAdmin):
    list_display = ("id", "assessment", "order", "concept_name", "stem", "question_type", "is_correct")
    list_filter = ("stem", "question_type", "is_correct")
    search_fields = ("concept_name",)
    list_select_related = ("assessment",)
    raw_id_fields = ("assessment", "concept")


@admin.register(StudyEvent)
class StudyEventAdmin(ReadOnlyAdminMixin, admin.ModelAdmin):
    list_display = ("id", "enrollment", "kind", "at")
    list_filter = ("kind",)
    search_fields = ("enrollment__study__title",)
    list_select_related = ("enrollment", "enrollment__study")
    raw_id_fields = ("enrollment",)
    date_hierarchy = "at"
