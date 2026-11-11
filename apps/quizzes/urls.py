"""Quiz and flashcard routes."""

from django.urls import path

from . import views

app_name = "quizzes"

urlpatterns = [
    path("", views.quiz_list_view, name="list"),
    path("<uuid:pk>/", views.quiz_detail_view, name="detail"),
    path("<uuid:pk>/take/", views.quiz_take_view, name="take"),
    path("<uuid:pk>/delete/", views.quiz_delete_view, name="delete"),
    path("decks/", views.deck_list_view, name="decks"),
    path("decks/<uuid:pk>/review/", views.deck_review_view, name="deck_review"),
    path("daily/", views.daily_review_view, name="daily_review"),
]
