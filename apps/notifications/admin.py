from django.contrib import admin

from apps.core.admin_tools import ReadOnlyAdminMixin

from .models import Announcement, Notification, NotificationPreference, PushSubscription


@admin.register(NotificationPreference)
class NotificationPreferenceAdmin(admin.ModelAdmin):
    list_display = (
        "user",
        "timezone",
        "in_app",
        "email_deadline_reminders",
        "push_deadline_reminders",
        "daily_review_nudge",
        "weekly_progress_email",
        "quiet_hours_start",
        "quiet_hours_end",
        "updated_at",
    )
    list_filter = (
        "in_app",
        "email_deadline_reminders",
        "push_deadline_reminders",
        "daily_review_nudge",
        "weekly_progress_email",
        "timezone_auto",
    )
    search_fields = ("user__username", "user__email", "timezone")
    list_select_related = ("user",)
    raw_id_fields = ("user",)
    date_hierarchy = "updated_at"
    readonly_fields = ("updated_at",)
    list_per_page = 50


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = (
        "title",
        "user",
        "kind",
        "is_read",
        "email_status",
        "push_status",
        "deliver_after",
        "created_at",
    )
    list_filter = ("kind", "email_status", "push_status", ("read_at", admin.EmptyFieldListFilter), "created_at")
    search_fields = ("title", "body", "dedupe_key", "user__username", "user__email")
    list_select_related = ("user",)
    raw_id_fields = ("user",)
    date_hierarchy = "created_at"
    readonly_fields = ("id", "dedupe_key", "data", "email_status", "push_status", "created_at")
    list_per_page = 50

    @admin.display(boolean=True, description="Read", ordering="read_at")
    def is_read(self, obj):
        return obj.read_at is not None


@admin.register(PushSubscription)
class PushSubscriptionAdmin(ReadOnlyAdminMixin, admin.ModelAdmin):
    """Devices are registered by browsers; staff may only inspect or revoke."""

    list_display = ("user", "push_service", "user_agent", "failure_count", "last_success_at", "created_at")
    list_filter = ("created_at", "last_success_at")
    search_fields = ("user__username", "user__email", "user_agent")
    list_select_related = ("user",)
    raw_id_fields = ("user",)
    date_hierarchy = "created_at"
    # The endpoint URL and the keys are delivery capabilities: never shown.
    fields = ("user", "push_service", "user_agent", "failure_count", "last_success_at", "created_at")
    readonly_fields = fields
    list_per_page = 50

    @admin.display(description="Push service")
    def push_service(self, obj):
        return obj.short_endpoint


@admin.register(Announcement)
class AnnouncementAdmin(ReadOnlyAdminMixin, admin.ModelAdmin):
    """Sent from the staff console (#/admin/announcements); a sent message cannot be edited."""

    list_display = ("title", "audience", "recipients", "created_by_repr", "created_at")
    list_filter = ("audience", "created_at")
    search_fields = ("title", "body", "created_by_repr")
    date_hierarchy = "created_at"

