from django.contrib import admin

from .models import GeneratedArtifact, Note


@admin.register(GeneratedArtifact)
class GeneratedArtifactAdmin(admin.ModelAdmin):
    list_display = ("title", "kind", "user", "course", "detail_level", "created_at")
    list_filter = ("kind", "detail_level", "language", "created_at", "course")
    search_fields = ("title", "user__username", "text")
    list_select_related = ("user", "course")
    raw_id_fields = ("user", "course")
    filter_horizontal = ("source_documents",)
    date_hierarchy = "created_at"
    list_per_page = 50


@admin.register(Note)
class NoteAdmin(admin.ModelAdmin):
    list_display = ("title", "user", "course", "kind", "created_at")
    list_filter = ("kind", "course", "created_at")
    search_fields = ("title", "body", "user__username")
    list_select_related = ("user", "course")
    raw_id_fields = ("user", "course", "source_message", "source_artifact")
    date_hierarchy = "created_at"
    list_per_page = 50
