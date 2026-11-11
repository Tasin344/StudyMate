"""Course routes."""

from django.urls import path

from . import views

app_name = "courses"

urlpatterns = [
    path("", views.course_list_view, name="list"),
    path("create/", views.course_create_view, name="create"),
    path("<uuid:pk>/", views.course_detail_view, name="detail"),
    path("<uuid:pk>/edit/", views.course_edit_view, name="edit"),
    path("<uuid:pk>/delete/", views.course_delete_view, name="delete"),
]
