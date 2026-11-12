"""API routes for: Infrastructure: API docs, monitoring, backups, logging.

Included by apps/api/urls.py under /api/ (and /api/v1/).
"""

from django.urls import path

from . import views_infra

urlpatterns = [
    path("schema/", views_infra.SchemaView.as_view(), name="schema"),
    path("docs/", views_infra.SwaggerView.as_view(), name="docs"),
    path("redoc/", views_infra.RedocView.as_view(), name="redoc"),
    path("config/", views_infra.ClientConfigView.as_view(), name="client-config"),
]
