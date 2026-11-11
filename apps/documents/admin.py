from django.contrib import admin

from .models import Chunk, Document, DocumentPage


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
    raw_id_fields = ("owner", "course")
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


@admin.register(Chunk)
class ChunkAdmin(admin.ModelAdmin):
    list_display = ("document", "index", "page_number", "owner", "course", "token_estimate")
    list_filter = ("course", "document__file_type")
    search_fields = ("text", "document__title", "owner__username")
    raw_id_fields = ("document", "owner", "course")
    list_per_page = 50


@admin.register(DocumentPage)
class DocumentPageAdmin(admin.ModelAdmin):
    list_display = ("document", "page_number", "char_count")
    search_fields = ("text", "document__title")
    raw_id_fields = ("document",)
    list_per_page = 50
