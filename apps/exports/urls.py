"""Export routes."""

from django.urls import path

from . import views

app_name = "exports"

urlpatterns = [
    # The material workspace.  Everything the AI has generated, relative
    # to one course.
    path("material/", views.material_view, name="material"),
    # The old names, kept so that existing links keep working.  They
    # render the same page.
    path("generated/", views.artifact_list_view, name="artifact-list"),
    path("notes/", views.note_list_view, name="note-list"),
    path("artifact/<uuid:pk>/<str:fmt>/", views.export_artifact, name="artifact"),
    path("quiz/<uuid:pk>/<str:fmt>/", views.export_quiz, name="quiz"),
    path("notes/<str:fmt>/", views.export_notes, name="notes"),
]
