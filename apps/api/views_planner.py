"""Planner endpoints for the React SPA: deadlines, assignments, personal tasks."""
from __future__ import annotations

import logging

from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone
from rest_framework import mixins, permissions, serializers, status, viewsets
from rest_framework.decorators import action, api_view, permission_classes, throttle_classes
from rest_framework.response import Response

from apps.courses.access import can_read
from apps.planner import study_plan
from apps.planner.calendar_views import site_base
from apps.planner.models import Assignment, CalendarFeed, Deadline, PersonalTask, StudyPlan, StudySession
from apps.planner.serializers import (
    BulkImportSerializer,
    PersonalTaskSerializer,
    ReorderSerializer,
    StudyPlanDetailSerializer,
    StudyPlanSerializer,
    StudySessionSerializer,
    TodaySessionSerializer,
)
from apps.planner.throttling import PlannerRateThrottle, StudyPlanGenerateThrottle

logger = logging.getLogger(__name__)


def imported_refs(user, refs) -> set[str]:
    """The ``client_ref`` values among ``refs`` that ``user`` already imported."""
    return set(PersonalTask.objects.filter(user=user, client_ref__in=refs).values_list("client_ref", flat=True))


class DeadlineModelSerializer(serializers.ModelSerializer):
    class Meta:
        model = Deadline
        fields = ["id", "title", "kind", "due_at", "notes", "completed", "course", "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]

    def validate_course(self, value):
        if value is None:
            return value
        request = self.context.get("request")
        if request is None:
            return value
        if not can_read(request.user, value):  # own deadline in an own or joined course
            raise serializers.ValidationError("That course does not exist.")  # same as a missing one: no existence leak
        return value


class AssignmentModelSerializer(serializers.ModelSerializer):
    class Meta:
        model = Assignment
        fields = ["id", "title", "description", "status", "due_at", "grade", "max_grade", "course", "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at", "grade", "max_grade"]

    def validate_course(self, value):
        if value is None:
            raise serializers.ValidationError("This field is required.")
        request = self.context.get("request")
        if request is None:
            return value
        if not can_read(request.user, value):  # own deadline in an own or joined course
            raise serializers.ValidationError("That course does not exist.")  # same as a missing one: no existence leak
        return value

    def validate(self, attrs):
        instance = getattr(self, "instance", None)
        grade = attrs.get("grade", getattr(instance, "grade", None))
        max_grade = attrs.get("max_grade", getattr(instance, "max_grade", None))
        if grade is not None and max_grade is not None and grade > max_grade:
            raise serializers.ValidationError({"grade": "Grade cannot exceed max_grade."})
        return attrs


class DeadlineViewSet(viewsets.ModelViewSet):
    serializer_class = DeadlineModelSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        return Deadline.objects.filter(user=self.request.user).select_related("course")

    def perform_create(self, serializer):
        serializer.save(user=self.request.user)


class AssignmentViewSet(viewsets.ModelViewSet):
    serializer_class = AssignmentModelSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        return Assignment.objects.filter(user=self.request.user).select_related("course")

    def perform_create(self, serializer):
        serializer.save(user=self.request.user)


class PersonalTaskViewSet(viewsets.ModelViewSet):
    """The signed-in user's personal board tasks.

    Lists are ordered by status, then position.  Creating a task or moving
    it to another column puts it at the end of that column; ``reorder``
    rewrites several positions at once.
    """

    serializer_class = PersonalTaskSerializer
    permission_classes = [permissions.IsAuthenticated]
    throttle_classes = [PlannerRateThrottle]
    filterset_fields = ["status", "course"]
    ordering_fields = ["position", "due_at", "created_at", "updated_at"]
    ordering = ["status", "position", "created_at"]

    def get_queryset(self):
        return PersonalTask.objects.filter(user=self.request.user).select_related("course")

    def perform_create(self, serializer):
        status_ = serializer.validated_data.get("status", PersonalTask.Status.TODO)
        serializer.save(user=self.request.user, position=PersonalTask.next_position(self.request.user, status_))

    def perform_update(self, serializer):
        new_status = serializer.validated_data.get("status")
        extra = {}
        if new_status and new_status != serializer.instance.status:
            extra["position"] = PersonalTask.next_position(self.request.user, new_status)
        serializer.save(**extra)

    def _ordered_list(self):
        tasks = self.get_queryset().order_by("status", "position", "created_at")
        return {"results": PersonalTaskSerializer(tasks, many=True, context=self.get_serializer_context()).data}

    @action(detail=False, methods=["post"])
    def reorder(self, request):
        """Set ``status`` and ``position`` of several tasks atomically.

        Body: ``{"items": [{"id", "status", "position"}, ...]}``.  Every id
        must be one of the user's tasks, otherwise nothing is changed.
        """
        payload = ReorderSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        items = payload.validated_data["items"]
        with transaction.atomic():
            tasks = {
                t.id: t
                for t in PersonalTask.objects.select_for_update().filter(
                    user=request.user, id__in=[item["id"] for item in items]
                )
            }
            if len(tasks) != len(items):
                raise serializers.ValidationError({"items": "Unknown task in the list."})
            for item in items:
                task = tasks[item["id"]]
                if (task.status, task.position) == (item["status"], item["position"]):
                    continue
                task.status = item["status"]
                task.position = item["position"]
                task.save(update_fields=["status", "position", "updated_at"])
        return Response(self._ordered_list())

    @action(detail=False, methods=["post"])
    def bulk(self, request):
        """Import tasks kept in the browser before tasks moved server-side.

        Body: ``{"tasks": [{"title", "status", "client_ref"}, ...]}``.  Tasks
        whose ``client_ref`` was imported before are skipped, so an import
        that was interrupted can simply be sent again.
        """
        payload = BulkImportSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        user = request.user
        tasks = payload.validated_data["tasks"]
        created = skipped = 0
        try:
            with transaction.atomic():
                known = imported_refs(user, {t["client_ref"] for t in tasks if t.get("client_ref")})
                next_pos = {}
                for item in tasks:
                    ref = item.get("client_ref") or None
                    if ref and ref in known:
                        skipped += 1
                        continue
                    st = item["status"]
                    if st not in next_pos:
                        next_pos[st] = PersonalTask.next_position(user, st)
                    PersonalTask.objects.create(
                        user=user, title=item["title"], status=st, position=next_pos[st], client_ref=ref
                    )
                    next_pos[st] += 1
                    created += 1
                    if ref:
                        known.add(ref)
        except IntegrityError:
            # Another request imported the same tasks concurrently; this one
            # was rolled back as a whole and can simply be retried.
            return Response(
                {"detail": "These tasks are being imported by another request. Try again."},
                status=status.HTTP_409_CONFLICT,
            )
        if created:
            logger.info("Imported %d personal tasks for user %s", created, user.pk)
        return Response({"created": created, "skipped": skipped, **self._ordered_list()}, status=status.HTTP_201_CREATED)


# ─── Calendar subscription ──────────────────────────────────────────────────


def calendar_feed_payload(request, feed: CalendarFeed) -> dict:
    url = site_base(request) + reverse("api:calendar-feed-ics", kwargs={"token": feed.token})
    return {
        "url": url,
        "webcal_url": "webcal://" + url.split("://", 1)[-1],
        "created_at": feed.created_at,
        "last_accessed_at": feed.last_accessed_at,
    }


@api_view(["GET"])
@permission_classes([permissions.IsAuthenticated])
@throttle_classes([PlannerRateThrottle])
def calendar_feed_view(request):
    """The user's subscription URL; the secret token is created on first use."""
    feed, _ = CalendarFeed.objects.get_or_create(user=request.user)
    return Response(calendar_feed_payload(request, feed))


@api_view(["POST"])
@permission_classes([permissions.IsAuthenticated])
@throttle_classes([PlannerRateThrottle])
def calendar_feed_regenerate_view(request):
    """Replace the token: every previously shared feed URL stops working."""
    with transaction.atomic():
        feed, created = CalendarFeed.objects.select_for_update().get_or_create(user=request.user)
        if not created:
            feed.regenerate()
    logger.info("Calendar feed token regenerated for user %s", request.user.pk)
    return Response(calendar_feed_payload(request, feed))


# ─── Exam prep ──────────────────────────────────────────────────────────────

#: Changing any of these rebuilds the open part of the schedule.
SCHEDULE_FIELDS = ("exam", "exam_date", "start_date", "daily_minutes", "course")


def _regenerate(plan: StudyPlan) -> None:
    try:
        study_plan.regenerate_plan(plan, today=study_plan.local_today(plan.user))
    except study_plan.PlanExpired as exc:
        raise serializers.ValidationError({"exam_date": str(exc)}) from exc


class StudyPlanViewSet(viewsets.ModelViewSet):
    """Exam-prep plans of the signed-in user.

    Creating a plan generates its sessions; ``regenerate`` rebuilds the open
    sessions from today on (finished ones are kept); ``today`` lists the
    sessions scheduled for today across all running plans.
    """

    permission_classes = [permissions.IsAuthenticated]
    throttle_classes = [PlannerRateThrottle]

    def get_queryset(self):
        return (
            StudyPlan.objects.filter(user=self.request.user)
            .select_related("course", "exam")
            .prefetch_related("sessions")
        )

    def get_serializer_class(self):
        return StudyPlanSerializer if self.action == "list" else StudyPlanDetailSerializer

    def get_throttles(self):
        throttles = super().get_throttles()
        if self.action in ("create", "regenerate"):
            throttles.append(StudyPlanGenerateThrottle())
        return throttles

    def perform_create(self, serializer):
        with transaction.atomic():
            plan = serializer.save(user=self.request.user)
            _regenerate(plan)

    def perform_update(self, serializer):
        plan = serializer.instance
        changed = any(
            field in serializer.validated_data and serializer.validated_data[field] != getattr(plan, field)
            for field in SCHEDULE_FIELDS
        )
        with transaction.atomic():
            plan = serializer.save()
            if changed:
                _regenerate(plan)

    @action(detail=True, methods=["post"])
    def regenerate(self, request, pk=None):
        plan = self.get_object()
        _regenerate(plan)
        fresh = self.get_queryset().get(pk=plan.pk)
        return Response(StudyPlanDetailSerializer(fresh, context=self.get_serializer_context()).data)

    @action(detail=False, methods=["get"])
    def today(self, request):
        today = study_plan.local_today(request.user)
        sessions = (
            StudySession.objects.filter(plan__user=request.user, date=today, plan__exam_date__gte=today)
            .select_related("plan", "course")
            .order_by("plan__exam_date", "plan__created_at", "order")
        )
        return Response({
            "date": today,
            "sessions": TodaySessionSerializer(sessions, many=True, context=self.get_serializer_context()).data,
        })


class StudySessionViewSet(mixins.RetrieveModelMixin, mixins.UpdateModelMixin, viewsets.GenericViewSet):
    """Check study sessions off (``PATCH {"done": true}``)."""

    serializer_class = StudySessionSerializer
    permission_classes = [permissions.IsAuthenticated]
    throttle_classes = [PlannerRateThrottle]
    http_method_names = ["get", "patch", "head", "options"]

    def get_queryset(self):
        return StudySession.objects.filter(plan__user=self.request.user)

    def perform_update(self, serializer):
        session = serializer.instance
        done = serializer.validated_data.get("done", session.done)
        if done != session.done:
            serializer.save(done_at=timezone.now() if done else None)
        else:
            serializer.save()
