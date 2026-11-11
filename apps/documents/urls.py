"""Document routes."""

from django.urls import path

from . import clip_views, views

app_name = "documents"

urlpatterns = [
    path("", views.document_list_view, name="list"),
    path("upload/", views.document_upload_view, name="upload"),
    path("clip/", clip_views.clip_view, name="clip"),
    path("clip/create/", clip_views.clip_create_view, name="clip-create"),
    path("<uuid:pk>/", views.document_detail_view, name="detail"),
    path("<uuid:pk>/delete/", views.document_delete_view, name="delete"),
    path("<uuid:pk>/download/", views.document_download_view, name="download"),
    path("<uuid:pk>/highlight/", views.highlight_create_view, name="highlight-create"),
    path("<uuid:pk>/highlight/<uuid:hid>/delete/", views.highlight_delete_view, name="highlight-delete"),
]
