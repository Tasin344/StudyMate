"""API routes for: Admin: Django admin, staff console API, support inbox.

Included by apps/api/urls.py under /api/ (and /api/v1/).  Use a local
``DefaultRouter`` for viewsets and plain ``path()`` for views.
"""

from django.urls import path

from apps.support.api import SupportTicketListCreateView

from . import views_staff as v

urlpatterns: list = [
    path("support/tickets/", SupportTicketListCreateView.as_view(), name="support-tickets"),
    path("staff/overview/", v.StaffOverviewView.as_view(), name="staff-overview"),
    path("staff/usage/", v.StaffUsageView.as_view(), name="staff-usage"),
    path("staff/users/", v.StaffUserListView.as_view(), name="staff-users"),
    path("staff/users/<uuid:pk>/", v.StaffUserDetailView.as_view(), name="staff-user-detail"),
    path("staff/users/<uuid:pk>/action/", v.StaffUserActionView.as_view(), name="staff-user-action"),
    path("staff/documents/", v.StaffDocumentListView.as_view(), name="staff-documents"),
    path(
        "staff/documents/<uuid:pk>/reprocess/",
        v.StaffDocumentReprocessView.as_view(),
        name="staff-document-reprocess",
    ),
    path("staff/tickets/", v.StaffTicketListView.as_view(), name="staff-tickets"),
    path("staff/tickets/<int:pk>/", v.StaffTicketDetailView.as_view(), name="staff-ticket-detail"),
    path("staff/audit/", v.StaffAuditListView.as_view(), name="staff-audit"),
    path("staff/announcements/", v.StaffAnnouncementView.as_view(), name="staff-announcements"),
]
