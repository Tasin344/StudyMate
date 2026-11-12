from django.contrib import admin

from .admin_tools import ReadOnlyAdminMixin, export_as_csv
from .models import UsageEvent

admin.site.site_header = "StudyMate admin"
admin.site.site_title = "StudyMate admin"
admin.site.index_title = "Operations"
# Every changelist gets "Export selected as CSV".
admin.site.add_action(export_as_csv, "export_as_csv")


@admin.register(UsageEvent)
class UsageEventAdmin(ReadOnlyAdminMixin, admin.ModelAdmin):
    list_display = ("created_at", "user", "event_type", "course", "ai_model", "tokens_in", "tokens_out", "cost_usd")
    list_filter = ("event_type", "ai_model", "created_at")
    search_fields = ("user__username", "user__email", "description")
    list_select_related = ("user", "course")
    raw_id_fields = ("user", "course")
    date_hierarchy = "created_at"
    list_per_page = 50
