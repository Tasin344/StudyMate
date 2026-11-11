from django.contrib import admin

from .models import UsageEvent


@admin.register(UsageEvent)
class UsageEventAdmin(admin.ModelAdmin):
    list_display = ("user", "event_type", "course", "created_at")
    list_filter = ("event_type", "created_at")
    search_fields = ("user__username", "description")
    raw_id_fields = ("user", "course")
    date_hierarchy = "created_at"
    list_per_page = 50
