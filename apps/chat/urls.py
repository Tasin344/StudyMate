"""Chat routes."""

from django.urls import path

from . import views

app_name = "chat"

urlpatterns = [
    path("", views.session_list_view, name="list"),
    path("new/", views.session_create_view, name="create"),
    path("<uuid:pk>/", views.session_detail_view, name="detail"),
    path("<uuid:pk>/delete/", views.session_delete_view, name="delete"),
]
