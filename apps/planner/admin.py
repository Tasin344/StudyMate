from django.contrib import admin

from .models import (
    Assignment,
    CalendarFeed,
    Deadline,
    FeatureFlag,
    NoteVersion,
    PersonalTask,
    PomodoroSession,
    StudyNote,
    StudyPlan,
    StudySession,
)


@admin.register(Deadline)
class DeadlineAdmin(admin.ModelAdmin):
    list_display = ("title", "user", "course", "kind", "due_at", "completed")
    list_filter = ("kind", "completed", "due_at")
    search_fields = ("title", "notes", "user__username", "user__email")
    list_select_related = ("user", "course")
    raw_id_fields = ("user", "course")
    readonly_fields = ("id", "created_at", "updated_at", "completed_at")
    date_hierarchy = "due_at"
    list_per_page = 50


@admin.register(Assignment)
class AssignmentAdmin(admin.ModelAdmin):
    list_display = ("title", "user", "course", "status", "due_at", "grade", "max_grade")
    list_filter = ("status", "due_at")
    search_fields = ("title", "description", "user__username", "user__email")
    list_select_related = ("user", "course")
    raw_id_fields = ("user", "course")
    readonly_fields = ("id", "created_at", "updated_at")
    date_hierarchy = "due_at"
    list_per_page = 50


@admin.register(PomodoroSession)
class PomodoroSessionAdmin(admin.ModelAdmin):
    list_display = ("user", "course", "started_at", "duration_minutes", "completed")
    list_filter = ("completed", "started_at")
    search_fields = ("user__username", "notes")
    list_select_related = ("user", "course")
    raw_id_fields = ("user", "course")
    readonly_fields = ("id", "started_at")
    date_hierarchy = "started_at"
    list_per_page = 50


class NoteVersionInline(admin.TabularInline):
    model = NoteVersion
    extra = 0
    fields = ("title", "created_at")
    readonly_fields = fields
    can_delete = False
    max_num = 0


@admin.register(StudyNote)
class StudyNoteAdmin(admin.ModelAdmin):
    list_display = ("title", "user", "course", "pinned", "updated_at")
    list_filter = ("pinned", "updated_at")
    search_fields = ("title", "body", "user__username")
    list_select_related = ("user", "course")
    raw_id_fields = ("user", "course")
    readonly_fields = ("id", "created_at", "updated_at")
    date_hierarchy = "updated_at"
    list_per_page = 50
    inlines = [NoteVersionInline]


@admin.register(NoteVersion)
class NoteVersionAdmin(admin.ModelAdmin):
    list_display = ("title", "note", "created_at")
    search_fields = ("title", "body", "note__title")
    list_select_related = ("note",)
    raw_id_fields = ("note",)
    readonly_fields = ("id", "created_at")
    list_per_page = 50


@admin.register(FeatureFlag)
class FeatureFlagAdmin(admin.ModelAdmin):
    list_display = ("key", "enabled", "rollout_pct", "updated_at")
    list_editable = ("enabled", "rollout_pct")
    list_filter = ("enabled",)
    search_fields = ("key", "description")
    readonly_fields = ("updated_at",)


@admin.register(PersonalTask)
class PersonalTaskAdmin(admin.ModelAdmin):
    list_display = ("title", "user", "course", "status", "position", "due_at", "completed_at")
    list_filter = ("status", "due_at")
    search_fields = ("title", "user__username", "user__email")
    list_select_related = ("user", "course")
    raw_id_fields = ("user", "course")
    readonly_fields = ("id", "client_ref", "completed_at", "created_at", "updated_at")
    date_hierarchy = "created_at"
    list_per_page = 50


@admin.register(CalendarFeed)
class CalendarFeedAdmin(admin.ModelAdmin):
    """The token is a credential: only a short prefix is ever shown."""

    list_display = ("user", "token_hint", "created_at", "last_accessed_at")
    search_fields = ("user__username", "user__email")
    list_select_related = ("user",)
    raw_id_fields = ("user",)
    fields = ("user", "token_hint", "created_at", "last_accessed_at")
    readonly_fields = ("token_hint", "created_at", "last_accessed_at")
    date_hierarchy = "created_at"
    actions = ["regenerate_tokens"]

    @admin.display(description="Token")
    def token_hint(self, obj):
        return f"{obj.token[:4]}…" if obj and obj.token else "-"

    @admin.action(description="Regenerate token (old feed links stop working)")
    def regenerate_tokens(self, request, queryset):
        for feed in queryset:
            feed.regenerate()
        self.message_user(request, f"Regenerated {queryset.count()} calendar feed token(s).")


class StudySessionInline(admin.TabularInline):
    model = StudySession
    extra = 0
    fields = ("date", "order", "kind", "topic", "duration_minutes", "done", "done_at")
    readonly_fields = ("done_at",)
    ordering = ("date", "order")
    show_change_link = True


@admin.register(StudyPlan)
class StudyPlanAdmin(admin.ModelAdmin):
    list_display = ("title", "user", "course", "exam_date", "daily_minutes", "created_at")
    list_filter = ("exam_date", "created_at")
    search_fields = ("title", "user__username", "user__email")
    list_select_related = ("user", "course")
    raw_id_fields = ("user", "course", "exam")
    readonly_fields = ("id", "created_at", "updated_at")
    date_hierarchy = "exam_date"
    list_per_page = 50
    inlines = [StudySessionInline]


@admin.register(StudySession)
class StudySessionAdmin(admin.ModelAdmin):
    list_display = ("topic", "kind", "date", "duration_minutes", "done", "plan")
    list_filter = ("kind", "done", "date")
    search_fields = ("topic", "plan__title", "plan__user__username")
    list_select_related = ("plan",)
    raw_id_fields = ("plan", "course")
    readonly_fields = ("id", "done_at")
    date_hierarchy = "date"
    list_per_page = 50
