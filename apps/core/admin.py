from django.contrib import admin

from .admin_tools import ReadOnlyAdminMixin, export_as_csv
from .models import AIQuotaOverride, AISpendAlert, UsageEvent
from .usage import reset_quota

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


@admin.register(AIQuotaOverride)
class AIQuotaOverrideAdmin(admin.ModelAdmin):
    list_display = (
        "user", "daily_question_limit", "daily_generation_limit", "daily_cost_limit_usd",
        "reset_at", "updated_by", "updated_at",
    )
    list_filter = ("updated_at", "reset_at")
    search_fields = ("user__username", "user__email", "reason")
    list_select_related = ("user", "updated_by")
    raw_id_fields = ("user", "updated_by")
    readonly_fields = ("updated_by", "created_at", "updated_at")
    date_hierarchy = "updated_at"
    actions = ("reset_today",)

    def save_model(self, request, obj, form, change):
        obj.updated_by = request.user
        super().save_model(request, obj, form, change)

    @admin.action(description="Reset today's AI quota (usage so far stops counting)")
    def reset_today(self, request, queryset):
        for override in queryset.select_related("user"):
            reset_quota(override.user, by=request.user)
        self.message_user(request, f"Reset today's AI quota for {queryset.count()} user(s).")


@admin.register(AISpendAlert)
class AISpendAlertAdmin(ReadOnlyAdminMixin, admin.ModelAdmin):
    list_display = ("date", "cost_usd", "budget_usd", "recipients", "created_at")
    list_filter = ("date",)
    search_fields = ("date",)
    readonly_fields = ("date", "cost_usd", "budget_usd", "recipients", "created_at")
    date_hierarchy = "date"
