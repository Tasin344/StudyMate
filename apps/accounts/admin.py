from django.contrib import admin, messages
from django.contrib.auth.admin import UserAdmin as DjangoUserAdmin

from .models import User


@admin.register(User)
class UserAdmin(DjangoUserAdmin):
    list_display = ("username", "email", "full_name", "role", "is_active", "is_staff", "last_login", "date_joined")
    list_filter = ("role", "is_active", "is_staff", "date_joined")
    search_fields = ("username", "email", "full_name", "institution")
    ordering = ("-date_joined",)
    readonly_fields = ("id", "created_at", "updated_at", "last_active_date", "last_login", "date_joined",
                       "failed_login_attempts", "locked_until", "email_verified", "terms_accepted_at",
                       "onboarding_dismissed_at", "session_epoch", "inactivity_warning_sent_at")
    actions = ["deactivate_users", "reactivate_users"]
    date_hierarchy = "date_joined"
    list_per_page = 50

    fieldsets = (
        (None, {"fields": ("id", "username", "email", "password")}),
        ("Profile", {"fields": ("full_name", "institution", "preferred_language", "role", "avatar", "email_verified")}),
        (
            "Permissions",
            {"fields": ("is_active", "is_staff", "is_superuser", "groups", "user_permissions")},
        ),
        ("Activity", {"fields": ("streak_days", "last_active_date", "last_login", "date_joined", "created_at", "updated_at")}),
        ("Security", {"fields": ("failed_login_attempts", "locked_until", "session_epoch")}),
        ("Privacy & lifecycle", {"fields": ("show_on_leaderboards", "terms_accepted_at", "onboarding_dismissed_at",
                                            "inactivity_warning_sent_at")}),
    )

    add_fieldsets = (
        (
            None,
            {
                "classes": ("wide",),
                "fields": (
                    "username",
                    "email",
                    "full_name",
                    "password1",
                    "password2",
                    "role",
                    "preferred_language",
                ),
            },
        ),
    )

    @admin.display(boolean=True, description="Email verified")
    def email_verified(self, obj):
        from .services import is_email_verified

        return is_email_verified(obj)

    def _protected(self, request, queryset):
        """Superusers and the acting admin are never deactivated in bulk."""
        return queryset.exclude(is_superuser=True).exclude(pk=request.user.pk)

    @admin.action(description="Deactivate selected users")
    def deactivate_users(self, request, queryset):
        changed = self._protected(request, queryset).filter(is_active=True).update(is_active=False)
        self.message_user(request, f"Deactivated {changed} user(s). Superusers and you are never deactivated.",
                          messages.SUCCESS)

    @admin.action(description="Reactivate selected users")
    def reactivate_users(self, request, queryset):
        changed = queryset.filter(is_active=False).update(is_active=True)
        self.message_user(request, f"Reactivated {changed} user(s).", messages.SUCCESS)
