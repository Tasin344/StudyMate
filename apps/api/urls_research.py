"""API routes for: the classmate study (apps/research).

Included by apps/api/urls.py under /api/ (and /api/v1/).
"""

from django.urls import path

from . import views_research as v

urlpatterns: list = [
    path("research/me/", v.MeView.as_view(), name="research-me"),
    path("research/studies/active/", v.ActiveStudiesView.as_view(), name="research-active"),
    path("research/studies/<int:pk>/", v.StudyDetailView.as_view(), name="research-study"),
    path("research/studies/<int:pk>/post-test/", v.PostTestView.as_view(), name="research-post-test"),
    path("research/enroll/", v.EnrollView.as_view(), name="research-enroll"),
    path("research/withdraw/", v.WithdrawView.as_view(), name="research-withdraw"),
    path("research/assessments/<int:pk>/", v.AssessmentView.as_view(), name="research-assessment"),
    path("research/assessments/<int:pk>/submit/", v.AssessmentSubmitView.as_view(), name="research-submit"),
    path("research/staff/studies/", v.StaffStudyListView.as_view(), name="research-staff-studies"),
    path("research/staff/studies/<int:pk>/", v.StaffStudyDetailView.as_view(), name="research-staff-study"),
    path("research/staff/studies/<int:pk>/status/", v.StaffStudyStatusView.as_view(), name="research-staff-status"),
    path("research/staff/studies/<int:pk>/open-post-test/", v.StaffOpenPostTestView.as_view(),
         name="research-staff-open-post-test"),
    path("research/staff/studies/<int:pk>/enrollments/", v.StaffEnrollmentsView.as_view(),
         name="research-staff-enrollments"),
    path("research/staff/studies/<int:pk>/results/", v.StaffResultsView.as_view(), name="research-staff-results"),
    path("research/staff/studies/<int:pk>/export.csv", v.StaffExportView.as_view(), name="research-staff-export"),
]
