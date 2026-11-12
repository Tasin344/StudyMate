from django.contrib import admin, messages
from django.utils import timezone

from apps.core.admin_tools import ReadOnlyAdminMixin

from .models import ApiToken


@admin.register(ApiToken)
class ApiTokenAdmin(ReadOnlyAdminMixin, admin.ModelAdmin):
    """API tokens are shown by prefix only; the key itself is never stored or displayed."""

    list_display = ("prefix", "user", "created_at", "last_used_at", "expires_at", "revoked_at", "ip_address")
    list_filter = ("created_at", "revoked_at")
    search_fields = ("prefix", "user__username", "user__email", "ip_address")
    list_select_related = ("user",)
    raw_id_fields = ("user",)
    exclude = ("key_hash",)
    date_hierarchy = "created_at"
    actions = ["revoke_tokens"]
    list_per_page = 50

    @admin.action(description="Revoke selected tokens")
    def revoke_tokens(self, request, queryset):
        changed = queryset.filter(revoked_at__isnull=True).update(revoked_at=timezone.now())
        self.message_user(request, f"Revoked {changed} token(s).", messages.SUCCESS)
