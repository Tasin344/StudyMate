from django.urls import path

from . import calendar_views, views

app_name = "planner"

urlpatterns = [
    path("", views.planner_home, name="home"),
    path("calendar.ics", calendar_views.calendar_export_view, name="calendar-export"),
    path("deadlines/create/", views.deadline_create, name="deadline-create"),
    path("deadlines/<uuid:pk>/toggle/", views.deadline_toggle, name="deadline-toggle"),
    path("assignments/create/", views.assignment_create, name="assignment-create"),
    path("assignments/<uuid:pk>/status/", views.assignment_status, name="assignment-status"),
    path("pomodoro/", views.pomodoro_view, name="pomodoro"),
    path("pomodoro/start/", views.pomodoro_start, name="pomodoro-start"),
    path("pomodoro/<uuid:pk>/finish/", views.pomodoro_finish, name="pomodoro-finish"),
    path("notes/", views.notes_list, name="notes"),
    path("notes/new/", views.note_create, name="note-create"),
    path("notes/<uuid:pk>/", views.note_detail, name="note-detail"),
    path("notes/<uuid:pk>/edit/", views.note_edit, name="note-edit"),
]