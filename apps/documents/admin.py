from django.contrib import admin, messages

from .models import Chunk, Document, DocumentHighlight, DocumentPage
from .queue import enqueue_processing


class ChunkInline(admin.TabularInline):
    model = Chunk
    extra = 0
    fields = ("index", "page_number", "char_start", "char_end", "text")
    readonly_fields = ("index", "page_number", "char_start", "char_end", "text")
    can_delete = False
    max_num = 0
    show_change_link = False


@admin.register(Document)
class DocumentAdmin(admin.ModelAdmin):
    list_display = (
        "title",
        "owner",
        "course",
        "file_type",
        "status",
        "page_count",
        "chunk_count",
        "size_kb",
        "created_at",
    )
    list_filter = ("status", "file_type", "created_at", "course")
    search_fields = ("title", "original_filename", "owner__username", "owner__email")
    list_select_related = ("owner", "course")
    raw_id_fields = ("owner", "course")
    actions = ["reprocess_documents"]
    readonly_fields = (
        "id",
        "file_size",
        "checksum",
        "page_count",
        "chunk_count",
        "word_count",
        "embedded",
        "processed_at",
        "created_at",
        "updated_at",
        "status_message",
    )
    date_hierarchy = "created_at"
    list_per_page = 50
    inlines = [ChunkInline]

    @admin.display(description="Size (KB)")
    def size_kb(self, obj):
        return round((obj.file_size or 0) / 1024, 1)

    def has_add_permission(self, request):
        # Documents are created through the student upload flow so that
        # validation and the background pipeline always run.
        return False

    @admin.action(description="Reprocess selected documents")
    def reprocess_documents(self, request, queryset):
        """Reset the selected documents to pending and queue them again."""
        queued = 0
        for document in queryset:
            document.status = Document.Status.PENDING
            document.status_message = "Queued for reprocessing by staff"
            document.save(update_fields=["status", "status_message", "updated_at"])
            try:
                enqueue_processing(document)
                queued += 1
            except Exception as exc:  # noqa: BLE001 - report and continue with the rest
                self.message_user(request, f"{document.title}: {exc}", messages.ERROR)
        self.message_user(request, f"Queued {queued} document(s) for reprocessing.", messages.SUCCESS)


@admin.register(Chunk)
class ChunkAdmin(admin.ModelAdmin):
    list_display = ("document", "index", "page_number", "owner", "course", "token_estimate")
    list_select_related = ("document", "owner", "course")
    list_filter = ("course", "document__file_type")
    search_fields = ("text", "document__title", "owner__username")
    raw_id_fields = ("document", "owner", "course")
    list_per_page = 50


@admin.register(DocumentPage)
class DocumentPageAdmin(admin.ModelAdmin):
    list_display = ("document", "page_number", "char_count")
    list_select_related = ("document",)
    search_fields = ("text", "document__title")
    raw_id_fields = ("document",)
    list_per_page = 50


@admin.register(DocumentHighlight)
class DocumentHighlightAdmin(admin.ModelAdmin):
    list_display = ("document", "user", "page_number", "color", "created_at")
    list_filter = ("color", "created_at")
    search_fields = ("text", "note", "document__title", "user__username")
    list_select_related = ("document", "user")
    raw_id_fields = ("document", "user")
    date_hierarchy = "created_at"
    list_per_page = 50
