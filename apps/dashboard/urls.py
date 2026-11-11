"""Dashboard routes."""

from django.urls import path

from . import views

app_name = "dashboard"

urlpatterns = [
    path("", views.dashboard_view, name="home"),
    path("progress/", views.progress_view, name="progress"),
    path("knowledge-map/", views.knowledge_map_view, name="knowledge-map"),
    path("course/<uuid:pk>/", views.course_dashboard_view, name="course"),
    # The switcher in the top bar posts here to change the course the
    # student is working in.
    path("active-course/", views.set_active_course_view, name="set-active-course"),
    # The platform console, for the administrators.
    path("admin-panel/", views.admin_console_view, name="admin-console"),
]
