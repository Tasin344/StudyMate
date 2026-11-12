"""Shared fixtures for the planner tests."""
from __future__ import annotations

from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from apps.courses.models import Course

User = get_user_model()


def make_user(username: str = "alice"):
    return User.objects.create_user(username=username, email=f"{username}@example.com", password="pw-12345678")


def make_course(user, code: str = "CSE-101", title: str = "Algorithms"):
    return Course.objects.create(owner=user, code=code, title=title)


def client_for(user) -> APIClient:
    client = APIClient()
    client.force_authenticate(user)
    return client
