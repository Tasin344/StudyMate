"""Notes and generated-artifact endpoints."""

from __future__ import annotations

from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.ai_engine.models import GeneratedArtifact, Note

from .permissions import IsOwnerOrAdmin
from .serializers import GeneratedArtifactSerializer, NoteSerializer


def _clean_note_title(value, fallback):
    title = value if value not in (None, "") else fallback
    if not isinstance(title, str):
        title = str(title)
    title = title.strip()
    if not title:
        title = fallback if isinstance(fallback, str) else str(fallback)
    return title[:255]


def _clean_note_tags(value):
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, (list, tuple, set)):
        return [str(item) for item in value]
    return [str(value)]


class NoteViewSet(viewsets.ModelViewSet):
    """The user's saved notes and bookmarks."""

    serializer_class = NoteSerializer
    permission_classes = [IsAuthenticated, IsOwnerOrAdmin]

    def get_queryset(self):
        queryset = Note.objects.filter(user=self.request.user).select_related("course")
        course_id = self.request.query_params.get("course")
        if course_id:
            queryset = queryset.filter(course_id=course_id)
        return queryset

    def perform_create(self, serializer):
        serializer.save(user=self.request.user)

    @action(detail=False, methods=["post"], url_path="from-message")
    def from_message(self, request):
        """Bookmark an answer into the notes page."""
        from apps.chat.models import Message

        message_id = request.data.get("message")
        try:
            # ``select_related`` is a queryset method, so it has to be
            # applied before the query runs, not to the instance it returns.
            message = Message.objects.select_related("session").get(
                pk=message_id, session__user=request.user
            )
        except (Message.DoesNotExist, ValueError, TypeError):
            return Response(
                {
                    "error": {
                        "code": "not_found",
                        "message": "That message does not exist.",
                    }
                },
                status=status.HTTP_404_NOT_FOUND,
            )

        note = Note.objects.create(
            user=request.user,
            course=message.session.course,
            title=_clean_note_title(request.data.get("title"), message.content[:80] or "Saved answer"),
            body=message.content,
            kind="answer",
            source_message=message,
            tags=_clean_note_tags(request.data.get("tags")),
        )
        return Response(NoteSerializer(note).data, status=status.HTTP_201_CREATED)

    @action(detail=False, methods=["post"], url_path="from-artifact")
    def from_artifact(self, request):
        """Bookmark a generated artefact into the notes page."""
        artifact_id = request.data.get("artifact")
        try:
            artifact = GeneratedArtifact.objects.get(
                pk=artifact_id, user=request.user
            )
        except (GeneratedArtifact.DoesNotExist, ValueError, TypeError):
            return Response(
                {
                    "error": {
                        "code": "not_found",
                        "message": "That item does not exist.",
                    }
                },
                status=status.HTTP_404_NOT_FOUND,
            )

        note = Note.objects.create(
            user=request.user,
            course=artifact.course,
            title=_clean_note_title(request.data.get("title"), artifact.title),
            body=artifact.text,
            kind=artifact.kind,
            source_artifact=artifact,
            tags=_clean_note_tags(request.data.get("tags")),
        )
        return Response(NoteSerializer(note).data, status=status.HTTP_201_CREATED)


class ArtifactViewSet(viewsets.ReadOnlyModelViewSet):
    """The generated artefacts (summaries, glossaries, viva sets)."""

    serializer_class = GeneratedArtifactSerializer
    permission_classes = [IsAuthenticated, IsOwnerOrAdmin]

    def get_queryset(self):
        queryset = GeneratedArtifact.objects.filter(
            user=self.request.user
        ).select_related("course")

        course_id = self.request.query_params.get("course")
        if course_id:
            queryset = queryset.filter(course_id=course_id)

        kind = self.request.query_params.get("kind")
        if kind:
            queryset = queryset.filter(kind=kind)

        return queryset
