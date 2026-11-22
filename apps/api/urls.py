"""API URL routing.

All endpoints live under ``/api/`` and require authentication except
registration and login.
"""

from django.urls import include, path
from rest_framework.routers import DefaultRouter

from . import (
    views_auth,
    views_chat,
    views_courses,
    views_dashboard,
    views_documents,
    views_generation,
    views_notes,
    views_planner,
    views_public,
    views_quizzes,
)

app_name = "api"

router = DefaultRouter()
router.register("courses", views_courses.CourseViewSet, basename="course")
router.register("documents", views_documents.DocumentViewSet, basename="document")
router.register("chats", views_chat.ChatSessionViewSet, basename="chat")
router.register("quizzes", views_quizzes.QuizViewSet, basename="quiz")
router.register("attempts", views_quizzes.QuizAttemptViewSet, basename="attempt")
router.register("decks", views_quizzes.FlashcardDeckViewSet, basename="deck")
router.register("notes", views_notes.NoteViewSet, basename="note")
router.register("deadlines", views_planner.DeadlineViewSet, basename="deadline")
router.register("assignments", views_planner.AssignmentViewSet, basename="assignment")
router.register("artifacts", views_notes.ArtifactViewSet, basename="artifact")
router.register("generate", views_generation.GenerationViewSet, basename="generate")
router.register("dashboard", views_dashboard.DashboardViewSet, basename="dashboard")
router.register("search", views_dashboard.SearchViewSet, basename="search")

urlpatterns = [
    # Class mode: join a shared course with its code
    path("classes/join/", views_courses.ClassJoinView.as_view(), name="class-join"),
    path("public/landing-example/", views_public.LandingExampleView.as_view(), name="landing-example"),
    # Authentication
    path("auth/register/", views_auth.register_view, name="register"),
    path("auth/login/", views_auth.login_view, name="login"),
    path("auth/logout/", views_auth.logout_view, name="logout"),
    path("auth/profile/", views_auth.profile_view, name="profile"),
    path("auth/avatar/<uuid:user_id>/", views_auth.avatar_view, name="avatar"),
    path(
        "auth/change-password/",
        views_auth.change_password_view,
        name="change-password",
    ),
    path("auth/tokens/", views_auth.token_list_view, name="token-list"),
    path(
        "auth/tokens/revoke/",
        views_auth.revoke_tokens_view,
        name="token-revoke",
    ),
    # Feature areas (each owns its own URL module)
    path("", include("apps.api.urls_accounts")),
    path("", include("apps.api.urls_staff")),
    path("", include("apps.api.urls_ai")),
    path("", include("apps.api.urls_planner")),
    path("", include("apps.api.urls_notifications")),
    path("", include("apps.api.urls_learning")),
    path("", include("apps.api.urls_infra")),
    path("", include("apps.api.urls_research")),
    # Router-generated endpoints
    path("", include(router.urls)),
]
