"""API routes for: AI quotas, cost accounting, upload caps, prompt-injection guard, shared search index, tutor modes, voice input.

Included by apps/api/urls.py under /api/ (and /api/v1/).
"""

from django.urls import path

from . import views_ai, views_ai_provider, views_voice

urlpatterns: list = [
    path("ai/quota/", views_ai.quota_view, name="ai-quota"),
    path("ai/limits/", views_ai.limits_view, name="ai-limits"),
    path("ai/provider/", views_ai_provider.provider_view, name="ai-provider"),
    path("ai/transcribe/", views_voice.transcribe_view, name="ai-transcribe"),
]
