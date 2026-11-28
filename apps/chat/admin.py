from django.contrib import admin

from .models import ChatSession, Citation, Message, MessageFeedback


class MessageInline(admin.TabularInline):
    model = Message
    extra = 0
    fields = ("role", "answer_status", "top_similarity", "latency_ms", "created_at")
    readonly_fields = fields
    can_delete = False
    max_num = 0
    show_change_link = True


class CitationInline(admin.TabularInline):
    model = Citation
    extra = 0
    fields = ("document_title", "page_label", "page_number", "similarity", "order")
    readonly_fields = fields
    can_delete = False
    max_num = 0
    show_change_link = False


@admin.register(ChatSession)
class ChatSessionAdmin(admin.ModelAdmin):
    list_display = ("title", "user", "course", "document", "answer_style", "language", "strict_mode", "created_at")
    list_filter = ("answer_style", "language", "strict_mode", "is_archived", "created_at")
    search_fields = ("title", "user__username", "user__email")
    list_select_related = ("user", "course", "document")
    raw_id_fields = ("user", "course", "document")
    date_hierarchy = "created_at"
    list_per_page = 50
    inlines = [MessageInline]


@admin.register(Message)
class MessageAdmin(admin.ModelAdmin):
    list_display = (
        "__str__",
        "session",
        "role",
        "answer_status",
        "top_similarity",
        "grounding_score",
        "latency_ms",
        "created_at",
    )
    list_filter = ("role", "answer_status", "language", "created_at")
    search_fields = ("content", "session__title", "session__user__username")
    list_select_related = ("session",)
    raw_id_fields = ("session",)
    date_hierarchy = "created_at"
    list_per_page = 50
    inlines = [CitationInline]


@admin.register(Citation)
class CitationAdmin(admin.ModelAdmin):
    list_display = ("document_title", "page_label", "page_number", "message", "similarity")
    list_filter = ("page_label",)
    search_fields = ("document_title", "snippet")
    list_select_related = ("message",)
    raw_id_fields = ("message", "document", "chunk")
    list_per_page = 50


@admin.register(MessageFeedback)
class MessageFeedbackAdmin(admin.ModelAdmin):
    list_display = ("user", "message", "rating", "created_at")
    list_filter = ("rating", "created_at")
    search_fields = ("user__username", "message__content", "comment")
    list_select_related = ("user", "message")
    raw_id_fields = ("message", "user")
    list_per_page = 50
