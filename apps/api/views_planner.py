"""Planner (deadlines + assignments) endpoints for the React SPA."""
from __future__ import annotations

from rest_framework import viewsets, permissions
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.planner.models import Deadline, Assignment


class DeadlineSerializer:
    pass


from rest_framework import serializers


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
        if value.owner_id != request.user.id:
            raise serializers.ValidationError("You do not own this course.")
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
        if value.owner_id != request.user.id:
            raise serializers.ValidationError("You do not own this course.")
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
