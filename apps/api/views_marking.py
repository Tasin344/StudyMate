"""Answer marking (apps/learner/marking.py) - the student's own courses only.

- ``GET  /api/learner/answers/questions/?course=`` -> past-paper questions to answer + limits.
- ``POST /api/learner/answers/read/`` (multipart ``course``, ``photos``) -> ``{text}`` read from the photos.
- ``GET  /api/learner/answers/?course=`` -> history; ``POST`` ``{course, past_question | question + marks,
  answer, source}`` -> 201 the marked answer.
- ``GET/DELETE /api/learner/answers/<id>/``.
"""

from __future__ import annotations

from django.conf import settings
from django.core.exceptions import ValidationError
from rest_framework import status
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.ai_engine.ocr import ocr_available
from apps.api.views_ai import quota_exceeded_response
from apps.core.models import UsageEvent
from apps.core.usage import GENERATION, QuotaExceeded, enforce_quota, record_ai_usage, track_ai_usage
from apps.courses.access import course_for
from apps.courses.models import Course
from apps.learner import marking
from apps.learner.models import PastQuestion, WrittenAnswer
from apps.learner.throttles import LearnerRepairThrottle

#: Longest answer marked (about six handwritten pages).
MAX_ANSWER_CHARS = 12000


def _error(code: str, message: str, http_status: int = status.HTTP_400_BAD_REQUEST) -> Response:
    return Response({"error": {"code": code, "message": message}}, status=http_status)


def _own_course(user, raw):
    """An own course, or a shared course the user joined (class mode): read access."""
    return course_for(user, raw)


def _photo_type(head: bytes) -> str | None:
    """The image type from the file's first bytes (the name and the browser's type are not trusted)."""
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    if head[4:8] == b"ftyp" and head[8:12] in (b"heic", b"heix", b"hevc", b"mif1", b"msf1"):
        return "image/heic"
    return None


class MarkingThrottle(LearnerRepairThrottle):
    """Only the requests that call the model count."""

    def allow_request(self, request, view):
        return request.method != "POST" or super().allow_request(request, view)


class AnswerQuestionsView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        if not request.query_params.get("course"):
            return _error("course_required", "Choose a course.", status.HTTP_400_BAD_REQUEST)
        course = _own_course(request.user, request.query_params.get("course"))
        if course is None:
            return _error("not_found", "That course does not exist.", status.HTTP_404_NOT_FOUND)
        rows = []
        for question in (PastQuestion.objects.filter(course=course).select_related("paper")
                         .prefetch_related("concept_links__concept").order_by("-paper__year", "paper__term", "order")):
            rows.append({
                "id": question.pk, "label": marking.question_label(question), "text": question.text,
                "marks": question.marks,
                "concepts": [link.concept.name for link in sorted(question.concept_links.all(), key=lambda l: l.pk)],
            })
        return Response({
            "questions": rows,
            "default_marks": settings.MARKING_DEFAULT_MARKS,
            "photos": {"available": ocr_available(), "max": settings.MARKING_MAX_PHOTOS,
                       "max_mb": settings.MARKING_MAX_PHOTO_MB},
        })


class AnswerReadView(APIView):
    permission_classes = [IsAuthenticated]
    throttle_classes = [MarkingThrottle]
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request):
        course = _own_course(request.user, request.data.get("course"))
        if course is None:
            return _error("not_found", "That course does not exist.", status.HTTP_404_NOT_FOUND)
        files = request.FILES.getlist("photos")
        if not files:
            return _error("missing_photos", "Add a photo of your answer.")
        if len(files) > settings.MARKING_MAX_PHOTOS:
            return _error("too_many_photos", f"Up to {settings.MARKING_MAX_PHOTOS} photos per answer.")
        photos = []
        for upload in files:
            if upload.size > settings.MARKING_MAX_PHOTO_MB * 1024 * 1024:
                return _error("photo_too_large", f"Each photo can be up to {settings.MARKING_MAX_PHOTO_MB} MB.")
            data = upload.read()
            kind = _photo_type(data[:16])
            if kind is None:
                return _error("not_a_photo", "That file is not a photo (JPEG, PNG, WebP or HEIC).")
            photos.append((data, kind))
        try:
            enforce_quota(request.user, GENERATION)
        except QuotaExceeded as exc:
            return quota_exceeded_response(exc)
        try:
            with track_ai_usage() as collector:
                text = marking.read_photos(photos)
        except marking.PhotosUnavailable:
            return _error("photos_unavailable", "Photos cannot be read right now. Type your answer instead.",
                          status.HTTP_503_SERVICE_UNAVAILABLE)
        except marking.PhotosUnreadable:
            return _error("photos_unreadable", "No handwriting could be read. Take the photo in good light, "
                          "straight above the page.", status.HTTP_422_UNPROCESSABLE_ENTITY)
        record_ai_usage(request.user, UsageEvent.EventType.ANSWER_FEEDBACK, collector=collector, course=course,
                        description=f"Read a photographed answer ({len(photos)} page(s))",
                        metadata={"feature": "marking_read", "photos": len(photos)})
        return Response({"text": text})


class AnswerListView(APIView):
    permission_classes = [IsAuthenticated]
    throttle_classes = [MarkingThrottle]
    parser_classes = [JSONParser]

    def get(self, request):
        if not request.query_params.get("course"):
            return _error("course_required", "Choose a course.", status.HTTP_400_BAD_REQUEST)
        course = _own_course(request.user, request.query_params.get("course"))
        if course is None:
            return _error("not_found", "That course does not exist.", status.HTTP_404_NOT_FOUND)
        rows = (WrittenAnswer.objects.filter(user=request.user, course=course)
                .select_related("past_question__paper")[:50])
        return Response({"results": [marking.Summary(row).data() for row in rows]})

    def post(self, request):
        data = request.data or {}
        course = _own_course(request.user, data.get("course"))
        if course is None:
            return _error("not_found", "That course does not exist.", status.HTTP_404_NOT_FOUND)
        past_question = None
        if data.get("past_question") not in (None, ""):
            try:
                past_question = PastQuestion.objects.select_related("paper").get(
                    pk=int(data["past_question"]), course=course)
            except (TypeError, ValueError, PastQuestion.DoesNotExist):
                return _error("not_found", "That question does not exist.", status.HTTP_404_NOT_FOUND)
        question = (past_question.text if past_question else str(data.get("question") or "")).strip()
        if not question:
            return _error("missing_question", "Choose a past-paper question or type the question.")
        raw_marks = data.get("marks")
        if raw_marks in (None, ""):
            raw_marks = (past_question.marks if past_question and past_question.marks
                         else settings.MARKING_DEFAULT_MARKS)
        try:
            marks = float(raw_marks)
        except (TypeError, ValueError):
            marks = 0.0
        if not marking.MIN_MARKS <= marks <= marking.MAX_MARKS:
            return _error("bad_marks", "Marks must be between 0.5 and 100.")
        answer = str(data.get("answer") or "").strip()
        if not answer:
            return _error("missing_answer", "Write or photograph your answer first.")
        if len(answer) > MAX_ANSWER_CHARS:
            return _error("answer_too_long", f"Answers can be up to {MAX_ANSWER_CHARS} characters.")
        source = data.get("source") if data.get("source") in WrittenAnswer.Source.values else WrittenAnswer.Source.TYPED
        try:
            attempt = marking.mark(request.user, course, question=question[:2000], marks=marks, answer=answer,
                                   past_question=past_question, source=source)
        except QuotaExceeded as exc:
            return quota_exceeded_response(exc)
        except marking.MarkingFailed:
            return _error("marking_unavailable", "The answer could not be marked right now. Please try again "
                          "in a minute.", status.HTTP_503_SERVICE_UNAVAILABLE)
        return Response(marking.Summary(attempt).data(full=True), status=status.HTTP_201_CREATED)


class AnswerDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def _get(self, request, pk):
        return WrittenAnswer.objects.filter(pk=pk, user=request.user).select_related("past_question__paper").first()

    def get(self, request, pk: int):
        attempt = self._get(request, pk)
        if attempt is None:
            return _error("not_found", "That answer does not exist.", status.HTTP_404_NOT_FOUND)
        return Response(marking.Summary(attempt).data(full=True))

    def delete(self, request, pk: int):
        attempt = self._get(request, pk)
        if attempt is None:
            return _error("not_found", "That answer does not exist.", status.HTTP_404_NOT_FOUND)
        attempt.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
