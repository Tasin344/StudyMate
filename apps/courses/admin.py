from django.contrib import admin
from django.db.models import Count

from apps.documents.models import Document

from .models import Course, CourseMembership


class DocumentInline(admin.TabularInline):
    model = Document
    extra = 0
    fields = ("title", "file_type", "status", "page_count", "created_at")
    readonly_fields = fields
    can_delete = False
    max_num = 0
    show_change_link = True


@admin.register(Course)
class CourseAdmin(admin.ModelAdmin):
    list_display = ("code", "title", "owner", "semester", "document_total", "is_archived", "created_at")
    list_filter = ("is_archived", "semester", "color", "created_at")
    search_fields = ("code", "title", "owner__username", "owner__email", "instructor")
    list_select_related = ("owner",)
    raw_id_fields = ("owner",)
    readonly_fields = ("id", "created_at", "updated_at")
    date_hierarchy = "created_at"
    list_per_page = 50
    inlines = [DocumentInline]

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(_documents=Count("documents", distinct=True))

    @admin.display(description="Documents", ordering="_documents")
    def document_total(self, obj):
        return obj._documents


@admin.register(CourseMembership)
class CourseMembershipAdmin(admin.ModelAdmin):
    """Who joined which shared course (class mode)."""

    list_display = ("course", "user", "joined_at")
    search_fields = ("course__code", "course__title", "user__username", "user__email")
    list_select_related = ("course", "user")
    raw_id_fields = ("course", "user")
    readonly_fields = ("joined_at",)
    date_hierarchy = "joined_at"
    list_per_page = 50
