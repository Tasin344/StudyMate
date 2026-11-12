"""DRF serializers for the planner: personal tasks and exam-prep study plans."""
from __future__ import annotations

from django.utils import timezone
from rest_framework import serializers

from apps.core.timezones import user_timezone
from apps.courses.models import Course

from .models import Deadline, PersonalTask, StudyPlan, StudySession

#: Upper bounds that keep a single request cheap.
MAX_REORDER_ITEMS = 500
MAX_BULK_TASKS = 200


class OwnedCourseField(serializers.PrimaryKeyRelatedField):
    """A course id that must belong to the requesting user.

    Someone else's course is reported exactly like a missing one, so the
    response does not reveal which course ids exist.
    """

    def get_queryset(self):
        request = self.context.get("request")
        if request is None or not request.user.is_authenticated:
            return Course.objects.none()
        return Course.objects.filter(owner=request.user)


def clean_title(value: str) -> str:
    value = " ".join((value or "").split())
    if not value:
        raise serializers.ValidationError("Title cannot be blank.")
    return value


class PersonalTaskSerializer(serializers.ModelSerializer):
    course = OwnedCourseField(required=False, allow_null=True)
    course_code = serializers.CharField(source="course.code", read_only=True, default=None)

    class Meta:
        model = PersonalTask
        fields = [
            "id", "title", "status", "position", "course", "course_code", "due_at",
            "completed_at", "created_at", "updated_at",
        ]
        read_only_fields = ["id", "position", "completed_at", "created_at", "updated_at"]

    def validate_title(self, value):
        return clean_title(value)


class ReorderItemSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    status = serializers.ChoiceField(choices=PersonalTask.Status.choices)
    position = serializers.IntegerField(min_value=0, max_value=1_000_000)


class ReorderSerializer(serializers.Serializer):
    items = ReorderItemSerializer(many=True, allow_empty=False, max_length=MAX_REORDER_ITEMS)

    def validate_items(self, items):
        ids = [item["id"] for item in items]
        if len(ids) != len(set(ids)):
            raise serializers.ValidationError("Each task may appear only once.")
        return items


class BulkTaskSerializer(serializers.Serializer):
    title = serializers.CharField(max_length=200)
    status = serializers.ChoiceField(choices=PersonalTask.Status.choices, default=PersonalTask.Status.TODO)
    client_ref = serializers.CharField(max_length=64, required=False, allow_blank=True)

    def validate_title(self, value):
        return clean_title(value)


class BulkImportSerializer(serializers.Serializer):
    tasks = BulkTaskSerializer(many=True, allow_empty=False, max_length=MAX_BULK_TASKS)


class OwnedDeadlineField(serializers.PrimaryKeyRelatedField):
    def get_queryset(self):
        request = self.context.get("request")
        if request is None or not request.user.is_authenticated:
            return Deadline.objects.none()
        return Deadline.objects.filter(user=request.user).select_related("course")


SESSION_LINKS = {
    StudySession.Kind.READ: ("#/courses/{course}", "#/documents"),
    StudySession.Kind.QUIZ: ("#/courses/{course}", "#/quizzes"),
    StudySession.Kind.REVIEW: ("#/review", "#/review"),
    StudySession.Kind.PRACTICE: ("#/chat", "#/chat"),
}


def session_link(session) -> str:
    with_course, without = SESSION_LINKS.get(session.kind, ("#/", "#/"))
    return with_course.format(course=session.course_id) if session.course_id else without


class StudySessionSerializer(serializers.ModelSerializer):
    """Only ``done`` can be changed; everything else comes from the generator."""

    link = serializers.SerializerMethodField()
    kind_label = serializers.CharField(source="get_kind_display", read_only=True)

    class Meta:
        model = StudySession
        fields = [
            "id", "plan", "date", "order", "kind", "kind_label", "topic", "duration_minutes",
            "course", "done", "done_at", "link",
        ]
        read_only_fields = [f for f in fields if f != "done"]

    def get_link(self, obj) -> str:
        return session_link(obj)


class TodaySessionSerializer(StudySessionSerializer):
    plan_title = serializers.CharField(source="plan.title", read_only=True)
    course_code = serializers.CharField(source="course.code", read_only=True, default=None)

    class Meta(StudySessionSerializer.Meta):
        fields = StudySessionSerializer.Meta.fields + ["plan_title", "course_code"]
        read_only_fields = fields


class StudyPlanSerializer(serializers.ModelSerializer):
    course = OwnedCourseField(required=False, allow_null=True)
    exam = OwnedDeadlineField(required=False, allow_null=True)
    title = serializers.CharField(max_length=200, required=False)
    exam_date = serializers.DateField(required=False)
    start_date = serializers.DateField(required=False)
    daily_minutes = serializers.IntegerField(
        required=False, min_value=StudyPlan.MIN_DAILY_MINUTES, max_value=StudyPlan.MAX_DAILY_MINUTES
    )
    course_code = serializers.CharField(source="course.code", read_only=True, default=None)
    days_left = serializers.SerializerMethodField()
    progress = serializers.SerializerMethodField()

    class Meta:
        model = StudyPlan
        fields = [
            "id", "title", "course", "course_code", "exam", "exam_date", "start_date", "daily_minutes",
            "days_left", "progress", "created_at", "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]

    def _user(self):
        return getattr(self.context.get("request"), "user", None)

    def _today(self):
        from . import study_plan

        return study_plan.local_today(self._user())

    def get_days_left(self, obj) -> int:
        return max(0, (obj.exam_date - self._today()).days)

    def get_progress(self, obj) -> dict:
        sessions = list(obj.sessions.all())
        total = len(sessions)
        done = sum(1 for s in sessions if s.done)
        return {
            "total": total,
            "done": done,
            "minutes_total": sum(s.duration_minutes for s in sessions),
            "minutes_done": sum(s.duration_minutes for s in sessions if s.done),
            "percent": round(100 * done / total) if total else 0,
        }

    def validate_title(self, value):
        return clean_title(value)

    def validate(self, attrs):
        today = self._today()
        instance = self.instance
        exam = attrs.get("exam", getattr(instance, "exam", None))
        if exam is not None and (instance is None or "exam" in attrs):
            attrs.setdefault("title", exam.title[:200])
            attrs.setdefault("exam_date", timezone.localtime(exam.due_at, user_timezone(self._user())).date())
            if "course" not in attrs and exam.course_id:
                attrs["course"] = exam.course
        title = attrs.get("title", getattr(instance, "title", ""))
        exam_date = attrs.get("exam_date", getattr(instance, "exam_date", None))
        errors = {}
        if not title:
            errors["title"] = "Name the exam or pick an exam deadline."
        if exam_date is None:
            errors["exam_date"] = "Set the exam date or pick an exam deadline."
        elif "exam_date" in attrs or instance is None:
            if exam_date < today:
                errors["exam_date"] = "The exam date has already passed."
            elif (exam_date - today).days > 365:
                errors["exam_date"] = "Plans can cover at most a year."
        start = attrs.get("start_date", getattr(instance, "start_date", None))
        if instance is None and (start is None or start < today):
            attrs["start_date"] = start = today
        if start and exam_date and start > exam_date:
            errors["start_date"] = "The plan must start before the exam."
        if errors:
            raise serializers.ValidationError(errors)
        return attrs


class StudyPlanDetailSerializer(StudyPlanSerializer):
    sessions = StudySessionSerializer(many=True, read_only=True)

    class Meta(StudyPlanSerializer.Meta):
        fields = StudyPlanSerializer.Meta.fields + ["sessions"]
