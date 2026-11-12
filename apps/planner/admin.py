from django.contrib import admin

from .models import Assignment, Deadline, FeatureFlag, NoteVersion, PomodoroSession, StudyNote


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
