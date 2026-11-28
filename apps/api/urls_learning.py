"""API routes for: Learning: question types, AI grading, sharing, study groups, PDF reader, offline review.

Included by apps/api/urls.py under /api/ (and /api/v1/).  Use a local
``DefaultRouter`` for viewsets and plain ``path()`` for views.
"""

from django.urls import path

from . import views_glossary, views_groups, views_leaderboard, views_learner, views_learning

urlpatterns: list = [
    path("shares/", views_learning.ShareCreateView.as_view(), name="share-create"),
    path("shares/<str:token>/", views_learning.ShareDetailView.as_view(), name="share-detail"),
    path("shares/<str:token>/import/", views_learning.ShareImportView.as_view(), name="share-import"),
    path("groups/", views_groups.GroupListView.as_view(), name="group-list"),
    path("groups/join/", views_groups.GroupJoinView.as_view(), name="group-join"),
    path("groups/<uuid:pk>/", views_groups.GroupDetailView.as_view(), name="group-detail"),
    path("groups/<uuid:pk>/leave/", views_groups.GroupLeaveView.as_view(), name="group-leave"),
    path("groups/<uuid:pk>/regenerate-code/", views_groups.GroupRegenerateCodeView.as_view(), name="group-regenerate-code"),
    path("groups/<uuid:pk>/members/<uuid:user_id>/", views_groups.GroupMemberView.as_view(), name="group-member"),
    path("groups/<uuid:pk>/shares/", views_groups.GroupSharesView.as_view(), name="group-shares"),
    path("groups/<uuid:pk>/shares/<int:share_id>/", views_groups.GroupShareDetailView.as_view(), name="group-share"),
    path("groups/<uuid:pk>/leaderboard/", views_groups.GroupLeaderboardView.as_view(), name="group-leaderboard"),
    # The global leaderboard: overall and per course (apps/quizzes/leaderboard.py).
    path("leaderboard/", views_leaderboard.LeaderboardView.as_view(), name="leaderboard"),
    path("learner/map/", views_learner.ConceptMapView.as_view(), name="learner-map"),
    path("learner/diagnosis/", views_learner.DiagnosisView.as_view(), name="learner-diagnosis"),
    path("learner/focus/", views_learner.FocusView.as_view(), name="learner-focus"),
    path("learner/concepts/<int:pk>/", views_learner.ConceptDetailView.as_view(), name="learner-concept"),
    path("learner/repair/", views_learner.RepairView.as_view(), name="learner-repair"),
    path("learner/rebuild/", views_learner.RebuildView.as_view(), name="learner-rebuild"),
    path("learner/glossary/", views_glossary.GlossaryView.as_view(), name="learner-glossary"),
]

from . import views_teachback  # noqa: E402 - teach-back routes are appended to the learning area

urlpatterns += [
    path("learner/teachback/", views_teachback.TeachBackView.as_view(), name="learner-teachback"),
]

from . import views_forecast  # noqa: E402 - past-paper forecast routes are appended to the learning area

urlpatterns += [
    path("learner/papers/", views_forecast.PastPaperListView.as_view(), name="learner-papers"),
    path("learner/papers/<int:pk>/", views_forecast.PastPaperDetailView.as_view(), name="learner-paper"),
    path("learner/papers/<int:pk>/reprocess/", views_forecast.PastPaperReprocessView.as_view(),
         name="learner-paper-reprocess"),
    path("learner/forecast/", views_forecast.ForecastView.as_view(), name="learner-forecast"),
    path("learner/forecast/practice/", views_forecast.ForecastPracticeView.as_view(), name="learner-forecast-practice"),
]

from . import views_viva  # noqa: E402 - viva simulator routes are appended to the learning area

urlpatterns += [
    path("learner/viva/", views_viva.VivaListView.as_view(), name="learner-viva"),
    path("learner/viva/<int:pk>/", views_viva.VivaDetailView.as_view(), name="learner-viva-detail"),
    path("learner/viva/<int:pk>/answer/", views_viva.VivaAnswerView.as_view(), name="learner-viva-answer"),
    path("learner/viva/<int:pk>/finish/", views_viva.VivaFinishView.as_view(), name="learner-viva-finish"),
]

from . import views_videos  # noqa: E402 - YouTube video suggestions are appended to the learning area

urlpatterns += [
    path("learner/videos/", views_videos.VideoSuggestionsView.as_view(), name="learner-videos"),
]

from . import views_watchplan  # noqa: E402 - the watch plan (videos for what costs the student marks)

urlpatterns += [
    path("learner/watch-plan/", views_watchplan.WatchPlanView.as_view(), name="learner-watch-plan"),
    path("learner/watch-plan/items/<int:pk>/<slug:action>/", views_watchplan.WatchItemView.as_view(),
         name="learner-watch-item"),
]

from . import views_diagnostic  # noqa: E402 - the starting check of a new course

urlpatterns += [
    path("learner/diagnostic/", views_diagnostic.DiagnosticView.as_view(), name="learner-diagnostic"),
]

from . import views_marking  # noqa: E402 - a written exam answer marked out of its marks

urlpatterns += [
    path("learner/answers/questions/", views_marking.AnswerQuestionsView.as_view(), name="learner-answer-questions"),
    path("learner/answers/read/", views_marking.AnswerReadView.as_view(), name="learner-answer-read"),
    path("learner/answers/", views_marking.AnswerListView.as_view(), name="learner-answers"),
    path("learner/answers/<int:pk>/", views_marking.AnswerDetailView.as_view(), name="learner-answer"),
]
