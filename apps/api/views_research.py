"""Classmate study API (apps/research, docs/research/protocol.md).

Students (own data only):
    GET  /api/research/me/                         {arm: 'repair'|'control'|null, study, state}
    GET  /api/research/studies/active/             studies they may join or take part in
    GET  /api/research/studies/<id>/               one study, its consent text and their enrolment
    POST /api/research/enroll/                     {study, consent: true} -> enrolment + pre-test
    GET  /api/research/assessments/<id>/           a test's items (never the answer key)
    POST /api/research/assessments/<id>/submit/    {answers: {item_id: option_index}}
    POST /api/research/studies/<id>/post-test/     the post-test once it is due
    POST /api/research/withdraw/                   {study} -> deletes their research data
Staff (IsAdminUser, every change audited):
    GET/POST          /api/research/staff/studies/
    GET/PATCH/DELETE  /api/research/staff/studies/<id>/
    POST /api/research/staff/studies/<id>/status/          {status}
    POST /api/research/staff/studies/<id>/open-post-test/
    GET  /api/research/staff/studies/<id>/enrollments/     pseudonyms, arm, stratum, state (no answers)
    GET  /api/research/staff/studies/<id>/results/         aggregates only
    GET  /api/research/staff/studies/<id>/export.csv       anonymised data set
"""

from __future__ import annotations

from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.permissions import IsAdminUser, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.api.throttling import ScopedRateThrottle
from apps.research import consent, results, services
from apps.research.models import Assessment, Enrollment, Study
from apps.support.services import record_staff_action


def _error(code: str, message: str, http_status: int) -> Response:
    return Response({"error": {"code": code, "message": message}}, status=http_status)


def _study_error(exc: services.StudyError) -> Response:
    return _error(exc.code, exc.message, exc.status)


# ---------------------------------------------------------------------------
# Payloads
# ---------------------------------------------------------------------------
def enrollment_payload(enrollment: Enrollment) -> dict:
    now = timezone.now()
    tests = {a.kind: a for a in enrollment.assessments.all()}
    pre, post = tests.get(Assessment.Kind.PRE), tests.get(Assessment.Kind.POST)
    days_left = None
    if enrollment.post_due_at and enrollment.completed_at is None:
        days_left = max(0, -(-int((enrollment.post_due_at - now).total_seconds()) // 86400))
    return {
        "id": enrollment.pk,
        "state": services.state(enrollment, now),
        "consented_at": enrollment.consented_at,
        "consent_version": enrollment.consent_version,
        "pre_assessment": pre.pk if pre and pre.submitted_at is None else None,
        "post_assessment": post.pk if post and post.submitted_at is None else None,
        "post_due_at": enrollment.post_due_at,
        "days_left": days_left,
        "pre_score": enrollment.pre_score,
        "post_score": enrollment.post_score,
        "completed_at": enrollment.completed_at,
        "withdrawn_at": enrollment.withdrawn_at,
    }


def study_payload(study: Study, user, enrollment: Enrollment | None) -> dict:
    payload = {
        "id": study.pk,
        "title": study.title,
        "description": study.description,
        "status": study.status,
        "duration_days": study.duration_days,
        "test_size": study.test_size,
        "consent_version": study.consent_version,
        "consent_text": {"en": study.consent_text_en, "bn": study.consent_text_bn},
        "accepting": services.accepting(study),
        "enrollment": enrollment_payload(enrollment) if enrollment else None,
    }
    if enrollment is None:
        reason = None
        if services.busy_elsewhere(study, user):
            reason = "other_study"
        elif services.eligible_course(study, user) is None:
            reason = "no_course"
        payload["eligible"] = payload["accepting"] and reason is None
        payload["ineligible_reason"] = reason
    else:
        payload["eligible"] = False
        payload["ineligible_reason"] = "enrolled"
    return payload


def assessment_payload(assessment: Assessment) -> dict:
    payload = {
        "id": assessment.pk,
        "kind": assessment.kind,
        "submitted": assessment.submitted_at is not None,
        "score": assessment.score,
        "items": [],
    }
    if assessment.submitted_at is None:
        payload["items"] = [
            {"id": item.pk, "stem": item.stem, "concept": item.concept_name, "statement": item.statement,
             "question_type": item.question_type, "options": item.options}
            for item in assessment.items.all()
        ]
    return payload


def _enrollment(study, user) -> Enrollment | None:
    return Enrollment.objects.filter(study=study, user=user).select_related("study", "arm").first()


# ---------------------------------------------------------------------------
# Student endpoints
# ---------------------------------------------------------------------------
class MeView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        enrollment = services.running_enrollment(request.user.pk)
        return Response({
            "arm": enrollment.arm.key if enrollment else None,
            "study": enrollment.study_id if enrollment else None,
            "state": services.state(enrollment) if enrollment else None,
            # The menu shows "Studies" only when there is something to see.
            "open": enrollment is not None or _has_studies(request.user),
        })


def _visible_studies(user):
    enrolled_ids = Enrollment.objects.filter(user=user).values_list("study_id", flat=True)
    candidates = Study.objects.exclude(status=Study.Status.DRAFT).filter(
        pk__in=list(enrolled_ids)
    ) | Study.objects.filter(status=Study.Status.RECRUITING)
    return candidates.distinct().order_by("-created_at")


def _has_studies(user) -> bool:
    """A study the student is (or was) in, or one that would take them."""
    return any(_enrollment(study, user) is not None or services.accepting(study) for study in _visible_studies(user))


class ActiveStudiesView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        rows = []
        for study in _visible_studies(request.user):
            enrollment = _enrollment(study, request.user)
            if enrollment is None and not services.accepting(study):
                continue
            rows.append(study_payload(study, request.user, enrollment))
        return Response({"results": rows})


class StudyDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, pk: int):
        study = Study.objects.exclude(status=Study.Status.DRAFT).filter(pk=pk).first()
        enrollment = _enrollment(study, request.user) if study else None
        if study is None or (enrollment is None and not services.accepting(study)):
            return _error("not_found", "That study does not exist or is not taking students.", 404)
        return Response(study_payload(study, request.user, enrollment))


class EnrollSerializer(serializers.Serializer):
    study = serializers.IntegerField(min_value=1)
    consent = serializers.BooleanField()


class StudentWriteView(APIView):
    permission_classes = [IsAuthenticated]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "research"


class EnrollView(StudentWriteView):
    def post(self, request):
        serializer = EnrollSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        study = Study.objects.exclude(status=Study.Status.DRAFT).filter(pk=serializer.validated_data["study"]).first()
        if study is None:
            return _error("not_found", "That study does not exist.", 404)
        try:
            enrollment = services.enroll(study, request.user, consent=serializer.validated_data["consent"])
        except services.StudyError as exc:
            return _study_error(exc)
        pre = enrollment.assessments.get(kind=Assessment.Kind.PRE)
        return Response({"study": study_payload(study, request.user, enrollment),
                         "assessment": assessment_payload(pre)}, status=status.HTTP_201_CREATED)


def _own_assessment(request, pk: int) -> Assessment:
    return get_object_or_404(
        Assessment.objects.select_related("enrollment", "enrollment__study"),
        pk=pk, enrollment__user=request.user, enrollment__withdrawn_at__isnull=True,
    )


class AssessmentView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, pk: int):
        return Response(assessment_payload(_own_assessment(request, pk)))


class SubmitSerializer(serializers.Serializer):
    answers = serializers.DictField(child=serializers.IntegerField(min_value=0, max_value=20), allow_empty=False)


class AssessmentSubmitView(StudentWriteView):
    def post(self, request, pk: int):
        assessment = _own_assessment(request, pk)
        serializer = SubmitSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        answers = serializer.validated_data["answers"]
        missing = [item for item in assessment.items.values_list("pk", flat=True) if str(item) not in answers]
        if missing:
            return _error("incomplete", "Answer every question before you submit.", 400)
        try:
            graded = services.submit(assessment, answers)
        except services.StudyError as exc:
            return _study_error(exc)
        enrollment = Enrollment.objects.select_related("study", "arm").get(pk=assessment.enrollment_id)
        return Response({"score": graded.score, "kind": graded.kind,
                         "study": study_payload(enrollment.study, request.user, enrollment)})


class PostTestView(StudentWriteView):
    def post(self, request, pk: int):
        enrollment = Enrollment.objects.select_related("study", "arm").filter(study_id=pk, user=request.user).first()
        if enrollment is None:
            return _error("not_found", "You have not joined that study.", 404)
        try:
            assessment = services.post_test(enrollment)
        except services.StudyError as exc:
            return _study_error(exc)
        return Response(assessment_payload(assessment), status=status.HTTP_201_CREATED)


class WithdrawSerializer(serializers.Serializer):
    study = serializers.IntegerField(min_value=1)


class WithdrawView(StudentWriteView):
    def post(self, request):
        serializer = WithdrawSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        enrollment = _enrollment(serializer.validated_data["study"], request.user)
        if enrollment is None:
            return _error("not_found", "You have not joined that study.", 404)
        try:
            services.withdraw(enrollment)
        except services.StudyError as exc:
            return _study_error(exc)
        return Response(study_payload(enrollment.study, request.user, enrollment))


# ---------------------------------------------------------------------------
# Staff endpoints
# ---------------------------------------------------------------------------
#: Fields that define the study's design: fixed once students can join.
DESIGN_FIELDS = ("scope", "course_codes", "concepts_per_test", "items_per_concept", "duration_days")

TRANSITIONS = {
    Study.Status.DRAFT: {Study.Status.RECRUITING},
    Study.Status.RECRUITING: {Study.Status.RUNNING, Study.Status.CLOSED},
    Study.Status.RUNNING: {Study.Status.RECRUITING, Study.Status.CLOSED},
    Study.Status.CLOSED: set(),
}


class StaffStudySerializer(serializers.ModelSerializer):
    course_codes = serializers.ListField(child=serializers.CharField(max_length=32), required=False, max_length=20)
    duration_days = serializers.IntegerField(min_value=1, max_value=90, required=False)
    concepts_per_test = serializers.IntegerField(min_value=2, max_value=15, required=False)
    items_per_concept = serializers.IntegerField(min_value=1, max_value=2, required=False)
    arms = serializers.SerializerMethodField()
    enrolled = serializers.SerializerMethodField()

    class Meta:
        model = Study
        fields = ["id", "title", "description", "scope", "course_codes", "status", "starts_on", "ends_on",
                  "duration_days", "post_test_open", "concepts_per_test", "items_per_concept", "consent_version",
                  "consent_text_en", "consent_text_bn", "seed", "arms", "enrolled", "opened_at", "closed_at",
                  "created_at", "updated_at"]
        read_only_fields = ["status", "post_test_open", "seed", "opened_at", "closed_at", "created_at", "updated_at"]

    def get_arms(self, study):
        return [{"key": arm.key, "label": arm.label} for arm in study.arms.all()]

    def get_enrolled(self, study):
        return study.enrollments.count()

    def validate_course_codes(self, codes):
        return list(dict.fromkeys(services.normalise_code(c) for c in codes if c.strip()))

    def validate(self, attrs):
        study = self.instance
        if study is not None:
            if study.status == Study.Status.CLOSED:
                raise serializers.ValidationError("A closed study cannot be changed.")
            if study.status != Study.Status.DRAFT:
                locked = [f for f in DESIGN_FIELDS if f in attrs and attrs[f] != getattr(study, f)]
                if locked:
                    raise serializers.ValidationError(
                        {f: "The design is fixed once students can join." for f in locked})
        scope = attrs.get("scope", study.scope if study else Study.Scope.CODES)
        codes = attrs.get("course_codes", study.course_codes if study else [])
        if scope == Study.Scope.CODES and not codes:
            raise serializers.ValidationError({"course_codes": "List at least one course code (or choose any course)."})
        starts = attrs.get("starts_on", study.starts_on if study else None)
        ends = attrs.get("ends_on", study.ends_on if study else None)
        if starts and ends and ends < starts:
            raise serializers.ValidationError({"ends_on": "The last day to join is before the first."})
        return attrs

    def create(self, validated):
        defaults = consent.default_consent()
        validated.setdefault("consent_version", defaults["version"])
        if not validated.get("consent_text_en"):
            validated["consent_text_en"] = defaults["en"]
        if not validated.get("consent_text_bn"):
            validated["consent_text_bn"] = defaults["bn"]
        with transaction.atomic():
            study = super().create(validated)
            services.create_arms(study)
        return study


class StaffStudyListView(APIView):
    permission_classes = [IsAdminUser]

    def get(self, request):
        studies = Study.objects.prefetch_related("arms").order_by("-created_at")
        return Response({"results": StaffStudySerializer(studies, many=True).data,
                         "consent_defaults": consent.default_consent()})

    def post(self, request):
        serializer = StaffStudySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        study = serializer.save(created_by=request.user)
        record_staff_action(request, "research.study_create", study, {"title": study.title})
        return Response(StaffStudySerializer(study).data, status=status.HTTP_201_CREATED)


def _staff_study(pk: int) -> Study:
    return get_object_or_404(Study.objects.prefetch_related("arms"), pk=pk)


class StaffStudyDetailView(APIView):
    permission_classes = [IsAdminUser]

    def get(self, request, pk: int):
        return Response(StaffStudySerializer(_staff_study(pk)).data)

    def patch(self, request, pk: int):
        study = _staff_study(pk)
        serializer = StaffStudySerializer(study, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        study = serializer.save()
        record_staff_action(request, "research.study_update", study, {"fields": sorted(serializer.validated_data)})
        return Response(StaffStudySerializer(study).data)

    def delete(self, request, pk: int):
        study = _staff_study(pk)
        if study.enrollments.exists():
            return _error("has_participants", "Students have joined this study: close it instead.", 409)
        record_staff_action(request, "research.study_delete", study, {"title": study.title})
        study.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class StatusSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=Study.Status.choices)


class StaffStudyStatusView(APIView):
    permission_classes = [IsAdminUser]

    def post(self, request, pk: int):
        serializer = StatusSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        target = serializer.validated_data["status"]
        with transaction.atomic():
            study = get_object_or_404(Study.objects.select_for_update(), pk=pk)
            if target not in TRANSITIONS[study.status]:
                return _error("bad_transition", f"A {study.status} study cannot become {target}.", 409)
            before = study.status
            study.status = target
            now = timezone.now()
            if target == Study.Status.RECRUITING and study.opened_at is None:
                study.opened_at = now
            if target == Study.Status.CLOSED:
                study.closed_at = now
            study.save(update_fields=["status", "opened_at", "closed_at", "updated_at"])
        record_staff_action(request, "research.study_status", study, {"from": before, "to": target})
        return Response(StaffStudySerializer(_staff_study(pk)).data)


class StaffOpenPostTestView(APIView):
    permission_classes = [IsAdminUser]

    def post(self, request, pk: int):
        study = _staff_study(pk)
        if study.status not in services.LIVE:
            return _error("not_live", "Only a recruiting or running study can open its post-test.", 409)
        if not study.post_test_open:
            study.post_test_open = True
            study.save(update_fields=["post_test_open", "updated_at"])
            record_staff_action(request, "research.post_test_open", study, {})
        return Response(StaffStudySerializer(study).data)


class StaffEnrollmentsView(APIView):
    permission_classes = [IsAdminUser]

    def get(self, request, pk: int):
        rows = results.rows_for(_staff_study(pk))
        return Response({"results": [
            {"participant": r["participant"], "arm": r["arm"], "stratum": r["stratum"], "status": r["status"],
             "consent_version": r["consent_version"], "pre_done": r["pre"] is not None,
             "post_done": r["post"] is not None, "events": sum(r["events"].values())}
            for r in rows
        ]})


class StaffResultsView(APIView):
    permission_classes = [IsAdminUser]

    def get(self, request, pk: int):
        return Response(results.summary(_staff_study(pk)))


class StaffExportView(APIView):
    permission_classes = [IsAdminUser]

    def get(self, request, pk: int):
        study = _staff_study(pk)
        record_staff_action(request, "research.export", study, {})
        response = HttpResponse(results.export_csv(study), content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = f'attachment; filename="study-{study.pk}-anonymised.csv"'
        response["Cache-Control"] = "no-store"
        return response
