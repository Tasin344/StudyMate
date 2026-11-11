from django.contrib import admin

from .models import Course


@admin.register(Course)
class CourseAdmin(admin.ModelAdmin):
    list_display = ("code", "title", "owner", "semester", "instructor", "is_archived", "created_at")
    list_filter = ("is_archived", "semester", "color", "created_at")
    search_fields = ("code", "title", "owner__username", "owner__email", "instructor")
    raw_id_fields = ("owner",)
    list_per_page = 50
