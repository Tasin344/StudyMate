from django.contrib import admin

from .models import Flashcard, FlashcardDeck, Question, Quiz, QuizAttempt


class QuestionInline(admin.TabularInline):
    model = Question
    extra = 0
    fields = ("order", "text", "options", "correct_index", "explanation", "topic", "points")
    readonly_fields = ("order", "text", "options", "correct_index", "explanation", "topic", "points")


@admin.register(Quiz)
class QuizAdmin(admin.ModelAdmin):
    list_display = ("title", "user", "course", "difficulty", "source", "question_count", "created_at")
    list_filter = ("difficulty", "source", "is_published", "course", "created_at")
    search_fields = ("title", "user__username", "topic_tags")
    raw_id_fields = ("user", "course")
    date_hierarchy = "created_at"
    list_per_page = 50
    inlines = [QuestionInline]

    @admin.display(description="Questions")
    def question_count(self, obj):
        return obj.questions.count()


@admin.register(Question)
class QuestionAdmin(admin.ModelAdmin):
    list_display = ("__str__", "quiz", "topic", "correct_index", "points", "order")
    list_filter = ("topic", "quiz__course")
    search_fields = ("text", "explanation", "quiz__title")
    raw_id_fields = ("quiz", "source_document")
    list_per_page = 50


@admin.register(QuizAttempt)
class QuizAttemptAdmin(admin.ModelAdmin):
    list_display = ("user", "quiz", "score", "total_points", "percentage", "completed_at")
    list_filter = ("completed_at", "quiz__course")
    search_fields = ("user__username", "quiz__title")
    raw_id_fields = ("quiz", "user", "course")
    date_hierarchy = "completed_at"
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
    raw_id_fields = ("user", "course")
    list_per_page = 50
    inlines = [FlashcardInline]

    @admin.display(description="Cards")
    def card_count(self, obj):
        return obj.cards.count()


@admin.register(Flashcard)
class FlashcardAdmin(admin.ModelAdmin):
    list_display = ("__str__", "deck", "topic", "repetitions", "lapses", "next_review_at")
    list_filter = ("topic",)
    search_fields = ("front", "back", "deck__title")
    raw_id_fields = ("deck", "user", "source_document")
    list_per_page = 50
