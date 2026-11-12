from django.contrib import admin
from django.db.models import Count

from .models import Flashcard, FlashcardDeck, Question, QuestionResponse, Quiz, QuizAttempt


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
