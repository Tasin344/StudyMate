"""Past-paper exam forecast API.

    GET    /api/learner/papers/?course=<id>          the student's past papers (of one course, or all)
    POST   /api/learner/papers/                      multipart {course, year, term?, file} -> 201, processing queued
    GET    /api/learner/papers/<id>/                 one paper with its questions and their concepts
    DELETE /api/learner/papers/<id>/                 -> 204
    POST   /api/learner/papers/<id>/reprocess/       split and link the paper again -> 202
    GET    /api/learner/forecast/?course=<id>        the forecast: concepts ranked by "likely to cost you marks"
    POST   /api/learner/forecast/practice/           {course, concepts?: [id], count?} -> 201 a practice quiz

Students only ever see their own papers and courses (404 otherwise).  A past
paper is not study material: it never appears among the documents and is not
indexed for the tutor.  Uploads (``past_paper_upload``) and practice sets
(``forecast_practice``) are rate limited per user; a generated practice set
counts as one generation of the daily AI quota (over quota, the past
questions themselves are used).
"""

from __future__ import annotations

import datetime as dt
import logging

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files.storage import default_storage
from django.db import transaction
from rest_framework import serializers, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.courses.models import Course
from apps.documents.validators import UploadValidationError, validate_upload
from apps.learner import forecast, papers
from apps.learner.models import PastPaper, PastQuestion
from apps.learner.throttles import ForecastPracticeThrottle, PastPaperUploadThrottle

logger = logging.getLogger("studymate.learner")

PAPER_TYPES = ("pdf", "docx", "txt")


def _error(code: str, message: str, http_status: int) -> Response:
    return Response({"error": {"code": code, "message": message}}, status=http_status)


def _own_course(user, value, *, edit: bool = False) -> Course | None:
    """An own course, or (read) a shared course the user joined - class mode; ``edit``: own only."""
    from apps.courses.access import course_for

    return course_for(user, value, edit=edit)


def _own_paper(user, pk, *, edit: bool = False) -> PastPaper | None:
    """A paper of an own course, or (read) of a joined one; ``edit``: own only."""
    from apps.courses.access import readable

    papers = PastPaper.objects.select_related("course")
    if edit:
        return papers.filter(pk=pk, owner=user).first()
    return papers.filter(pk=pk, course__in=readable(user)).first()


def paper_payload(paper: PastPaper) -> dict:
    return {
        "id": paper.pk,
        "course": str(paper.course_id),
        "year": paper.year,
        "term": paper.term,
        "label": paper.label,
        "filename": paper.original_filename,
        "file_type": paper.file_type,
        "file_size": paper.file_size,
        "status": paper.status,
        "status_message": paper.status_message,
        "segmenter": paper.segmenter,
        "question_count": paper.question_count,
        "total_marks": paper.total_marks,
        "full_marks": paper.full_marks,
        "processed_at": paper.processed_at,
        "created_at": paper.created_at,
    }


def question_payload(question: PastQuestion) -> dict:
    return {
        "id": question.pk,
        "number": question.number,
        "text": question.text,
        "context": question.context,
        "marks": question.marks,
        "concepts": [
            {"id": link.concept_id, "name": link.concept.name, "confidence": link.confidence, "method": link.method}
            for link in sorted(question.concept_links.all(), key=lambda link: -link.confidence)
        ],
    }


class PastPaperUploadSerializer(serializers.Serializer):
    course = serializers.CharField()
    year = serializers.IntegerField(min_value=1950)
    term = serializers.CharField(max_length=100, required=False, allow_blank=True, default="")
    file = serializers.FileField()

    def validate_year(self, value: int) -> int:
        if value > dt.date.today().year + 1:
            raise serializers.ValidationError("That year is in the future.", code="invalid_year")
        return value


class PastPaperListView(APIView):
    permission_classes = [IsAuthenticated]

    def get_throttles(self):
        throttles = super().get_throttles()
        if self.request.method == "POST":
            throttles.append(PastPaperUploadThrottle())
        return throttles

    def get(self, request):
        from apps.courses.access import readable

        # The papers of own and joined courses (a shared course's papers are its material).
        queryset = PastPaper.objects.filter(course__in=readable(request.user))
        if "course" in request.query_params:
            course = _own_course(request.user, request.query_params.get("course"))
            if course is None:
                return _error("not_found", "That course does not exist.", status.HTTP_404_NOT_FOUND)
            queryset = queryset.filter(course=course)
        return Response({"results": [paper_payload(p) for p in queryset.order_by("-year", "-created_at")[:200]]})

    def post(self, request):
        serializer = PastPaperUploadSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        course = _own_course(request.user, data["course"], edit=True)  # only the owner adds material
        if course is None:
            return _error("not_found", "That course does not exist.", status.HTTP_404_NOT_FOUND)
        uploaded = data["file"]
        try:
            validated = validate_upload(uploaded, uploaded.name, uploaded.size)
        except UploadValidationError as exc:
            return _error("invalid_upload", str(exc), status.HTTP_400_BAD_REQUEST)
        if validated.file_type not in PAPER_TYPES:
            return _error("invalid_upload", "Upload the paper as a PDF, Word (.docx) or text file.",
                          status.HTTP_400_BAD_REQUEST)
        cap = int(settings.FORECAST_MAX_PAPERS_PER_COURSE)
        if PastPaper.objects.filter(course=course).count() >= cap:
            return _error("paper_limit", f"A course can have at most {cap} past papers. Delete one first.",
                          status.HTTP_400_BAD_REQUEST)
        uploaded.seek(0)
        name = default_storage.save(f"past_papers/{request.user.pk}/{validated.safe_name}", uploaded)
        try:
            with transaction.atomic():
                paper = PastPaper.objects.create(
                    owner=request.user, course=course, year=data["year"], term=data["term"].strip(),
                    original_filename=validated.safe_name, file=name, file_type=validated.file_type,
                    file_size=uploaded.size,
                )
        except Exception:
            default_storage.delete(name)
            raise
        logger.info("Past paper %s uploaded user=%s course=%s", paper.pk, request.user.pk, course.pk)
        papers.queue_paper(paper)
        paper.refresh_from_db()
        return Response(paper_payload(paper), status=status.HTTP_201_CREATED)


class PastPaperDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, pk: int):
        paper = _own_paper(request.user, pk)
        if paper is None:
            return _error("not_found", "That paper does not exist.", status.HTTP_404_NOT_FOUND)
        questions = paper.questions.order_by("order").prefetch_related("concept_links__concept")
        return Response({**paper_payload(paper), "questions": [question_payload(q) for q in questions]})

    def delete(self, request, pk: int):
        paper = _own_paper(request.user, pk, edit=True)
        if paper is None:
            return _error("not_found", "That paper does not exist.", status.HTTP_404_NOT_FOUND)
        paper.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class PastPaperReprocessView(APIView):
    permission_classes = [IsAuthenticated]

    def get_throttles(self):
        return [*super().get_throttles(), PastPaperUploadThrottle()]

    def post(self, request, pk: int):
        paper = _own_paper(request.user, pk, edit=True)
        if paper is None:
            return _error("not_found", "That paper does not exist.", status.HTTP_404_NOT_FOUND)
        if paper.status == PastPaper.Status.PROCESSING:
            return _error("busy", "This paper is being processed.", status.HTTP_409_CONFLICT)
        PastPaper.objects.filter(pk=paper.pk).update(status=PastPaper.Status.PENDING, status_message="")
        paper.refresh_from_db()
        papers.queue_paper(paper)
        paper.refresh_from_db()
        return Response(paper_payload(paper), status=status.HTTP_202_ACCEPTED)


class ForecastView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        if not request.query_params.get("course"):
            return _error("course_required", "Choose a course.", status.HTTP_400_BAD_REQUEST)
        course = _own_course(request.user, request.query_params.get("course"))
        if course is None:
            return _error("not_found", "That course does not exist.", status.HTTP_404_NOT_FOUND)
        return Response(forecast.build_forecast(request.user, course))


class PracticeRequestSerializer(serializers.Serializer):
    course = serializers.CharField()
    concepts = serializers.ListField(child=serializers.IntegerField(min_value=1), required=False, max_length=20)
    count = serializers.IntegerField(min_value=1, max_value=15, required=False)


class ForecastPracticeView(APIView):
    permission_classes = [IsAuthenticated]

    def get_throttles(self):
        return [*super().get_throttles(), ForecastPracticeThrottle()]

    def post(self, request):
        serializer = PracticeRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        course = _own_course(request.user, data["course"])
        if course is None:
            return _error("not_found", "That course does not exist.", status.HTTP_404_NOT_FOUND)
        try:
            result = forecast.build_practice_set(request.user, course, concept_ids=data.get("concepts"),
                                                 count=data.get("count"))
        except forecast.NothingToPractise:
            return _error("nothing_to_practise", "None of these concepts has a past question yet.",
                          status.HTTP_409_CONFLICT)
        quiz = result["quiz"]
        logger.info("Past-paper practice user=%s course=%s quiz=%s method=%s", request.user.pk, course.pk, quiz.pk,
                    result["method"])
        return Response({
            "quiz": {"id": str(quiz.pk), "title": quiz.title, "question_count": quiz.questions.count()},
            "method": result["method"],
            "concepts": result["concepts"],
        }, status=status.HTTP_201_CREATED)
