from django.contrib import admin
from django.db.models import Count
from django.utils import timezone

from apps.core.admin_tools import ReadOnlyAdminMixin

from .models import (
    Flashcard,
    FlashcardDeck,
    GroupShare,
    Question,
    QuestionResponse,
    Quiz,
    QuizAttempt,
    ReviewReceipt,
    ShareLink,
    StudyGroup,
    StudyGroupMembership,
)


class QuestionInline(admin.TabularInline):
    model = Question
    extra = 0
    fields = ("order", "question_type", "text", "options", "correct_index", "answer_text", "topic", "points")
    readonly_fields = fields


@admin.register(Quiz)
class QuizAdmin(admin.ModelAdmin):
    list_display = ("title", "user", "course", "difficulty", "source", "question_count", "created_at")
    list_filter = ("difficulty", "source", "is_published", "course", "created_at")
    search_fields = ("title", "user__username", "topic_tags")
    list_select_related = ("user", "course")
    raw_id_fields = ("user", "course")
    date_hierarchy = "created_at"
    list_per_page = 50
    inlines = [QuestionInline]

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(_questions=Count("questions", distinct=True))

    @admin.display(description="Questions", ordering="_questions")
    def question_count(self, obj):
        return obj._questions


@admin.register(Question)
class QuestionAdmin(admin.ModelAdmin):
    list_display = ("__str__", "quiz", "question_type", "topic", "correct_index", "points", "order")
    list_filter = ("question_type", "topic", "quiz__course")
    search_fields = ("text", "explanation", "answer_text", "quiz__title")
    list_select_related = ("quiz",)
    raw_id_fields = ("quiz", "source_document")
    list_per_page = 50


@admin.register(QuizAttempt)
class QuizAttemptAdmin(admin.ModelAdmin):
    list_display = ("user", "quiz", "score", "total_points", "percentage", "completed_at")
    list_filter = ("completed_at", "quiz__course")
    search_fields = ("user__username", "quiz__title")
    list_select_related = ("user", "quiz")
    raw_id_fields = ("quiz", "user", "course")
    date_hierarchy = "completed_at"
    list_per_page = 50


@admin.register(QuestionResponse)
class QuestionResponseAdmin(admin.ModelAdmin):
    list_display = ("user", "question", "question_type", "score", "is_correct", "graded_by", "created_at")
    list_filter = ("question_type", "is_correct", "graded_by", "created_at")
    search_fields = ("user__username", "question__text", "feedback")
    list_select_related = ("user", "question")
    raw_id_fields = ("attempt", "question", "user", "course")
    readonly_fields = ("id", "created_at")
    date_hierarchy = "created_at"
    list_per_page = 50


class FlashcardInline(admin.TabularInline):
    model = Flashcard
    extra = 0
    fields = ("front", "back", "topic", "repetitions", "interval_days", "next_review_at")
    readonly_fields = ("repetitions", "interval_days", "next_review_at")


@admin.register(FlashcardDeck)
class FlashcardDeckAdmin(admin.ModelAdmin):
    list_display = ("title", "user", "course", "card_count", "created_at")
    list_filter = ("course", "created_at")
    search_fields = ("title", "user__username")
    list_select_related = ("user", "course")
    raw_id_fields = ("user", "course")
    date_hierarchy = "created_at"
    list_per_page = 50
    inlines = [FlashcardInline]

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(_cards=Count("cards", distinct=True))

    @admin.display(description="Cards", ordering="_cards")
    def card_count(self, obj):
        return obj._cards


@admin.register(Flashcard)
class FlashcardAdmin(admin.ModelAdmin):
    list_display = ("__str__", "deck", "topic", "repetitions", "lapses", "next_review_at")
    list_filter = ("topic",)
    search_fields = ("front", "back", "deck__title")
    list_select_related = ("deck",)
    raw_id_fields = ("deck", "user", "source_document")
    list_per_page = 50


@admin.register(ReviewReceipt)
class ReviewReceiptAdmin(ReadOnlyAdminMixin, admin.ModelAdmin):
    """Client review ids already applied (offline review de-duplication)."""

    list_display = ("client_review_id", "user", "card", "quality", "reviewed_at", "created_at")
    list_filter = ("quality", "created_at")
    search_fields = ("client_review_id", "user__username")
    list_select_related = ("user", "card")
    raw_id_fields = ("user", "card")
    date_hierarchy = "created_at"
    list_per_page = 50


@admin.register(ShareLink)
class ShareLinkAdmin(admin.ModelAdmin):
    """Share links; the token is a bearer secret, so only its first characters are shown."""

    list_display = ("short_token", "kind", "owner", "object_id", "import_count", "created_at", "expires_at", "revoked_at")
    list_filter = ("kind", "created_at", "revoked_at")
    search_fields = ("owner__username", "object_id")
    list_select_related = ("owner",)
    raw_id_fields = ("owner",)
    date_hierarchy = "created_at"
    readonly_fields = ("id", "short_token", "owner", "kind", "object_id", "import_count", "created_at")
    exclude = ("token",)
    list_per_page = 50
    actions = ["revoke"]

    @admin.display(description="Token")
    def short_token(self, obj):
        return f"{obj.token[:6]}…"

    @admin.action(description="Revoke selected share links")
    def revoke(self, request, queryset):
        count = queryset.filter(revoked_at__isnull=True).update(revoked_at=timezone.now())
        self.message_user(request, f"Revoked {count} share link(s).")


class StudyGroupMembershipInline(admin.TabularInline):
    model = StudyGroupMembership
    extra = 0
    raw_id_fields = ("user",)
    readonly_fields = ("joined_at",)


@admin.register(StudyGroup)
class StudyGroupAdmin(admin.ModelAdmin):
    list_display = ("name", "owner", "member_count", "created_at")
    search_fields = ("name", "owner__username")
    list_select_related = ("owner",)
    raw_id_fields = ("owner",)
    date_hierarchy = "created_at"
    readonly_fields = ("id", "created_at")
    exclude = ("invite_code",)
    inlines = [StudyGroupMembershipInline]
    list_per_page = 50

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(_members=Count("memberships", distinct=True))

    @admin.display(description="Members", ordering="_members")
    def member_count(self, obj):
        return obj._members


@admin.register(StudyGroupMembership)
class StudyGroupMembershipAdmin(admin.ModelAdmin):
    list_display = ("user", "group", "role", "joined_at")
    list_filter = ("role", "joined_at")
    search_fields = ("user__username", "group__name")
    list_select_related = ("user", "group")
    raw_id_fields = ("user", "group")
    date_hierarchy = "joined_at"
    readonly_fields = ("joined_at",)
    list_per_page = 50


@admin.register(GroupShare)
class GroupShareAdmin(admin.ModelAdmin):
    list_display = ("group", "share", "shared_by", "created_at")
    list_filter = ("share__kind", "created_at")
    search_fields = ("group__name", "shared_by__username")
    list_select_related = ("group", "share", "share__owner", "shared_by")
    raw_id_fields = ("group", "share", "shared_by")
    date_hierarchy = "created_at"
    readonly_fields = ("created_at",)
    list_per_page = 50
