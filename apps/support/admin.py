from django.contrib import admin

from apps.core.admin_tools import ReadOnlyAdminMixin

from .models import StaffAuditLog, SupportTicket


@admin.register(SupportTicket)
class SupportTicketAdmin(admin.ModelAdmin):
    list_display = ("id", "subject", "user", "category", "status", "replied_by", "created_at", "updated_at")
    list_filter = ("status", "category", "created_at")
    search_fields = ("subject", "message", "user__username", "user__email")
    list_select_related = ("user", "replied_by")
    raw_id_fields = ("user", "replied_by")
    date_hierarchy = "created_at"
    readonly_fields = ("id", "user_agent", "page_url", "replied_at", "created_at", "updated_at")
    list_per_page = 50


@admin.register(StaffAuditLog)
class StaffAuditLogAdmin(ReadOnlyAdminMixin, admin.ModelAdmin):
    list_display = ("created_at", "actor_repr", "action", "target_type", "target_repr", "ip")
    list_filter = ("action", "target_type", "created_at")
    search_fields = ("actor_repr", "action", "target_repr", "target_id")
    list_select_related = ("actor",)
    raw_id_fields = ("actor",)
    date_hierarchy = "created_at"
    readonly_fields = ("id", "created_at")
    list_per_page = 50
