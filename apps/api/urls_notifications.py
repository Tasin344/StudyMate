"""API routes for: Notifications: reminders, email digests, web push.

Included by apps/api/urls.py under /api/ (and /api/v1/).  A ``SimpleRouter``
is used so no second API-root view is registered at ``/api/``.
"""

from django.urls import path
from rest_framework.routers import SimpleRouter

from apps.notifications import views

router = SimpleRouter()
router.register("notifications", views.NotificationViewSet, basename="notification")

urlpatterns = [
    path("notifications/preferences/", views.PreferencesView.as_view(), name="notification-preferences"),
    path("notifications/test/", views.TestNotificationView.as_view(), name="notification-test"),
    path("notifications/push/public-key/", views.PushPublicKeyView.as_view(), name="notification-push-key"),
    path("notifications/push/subscribe/", views.PushSubscribeView.as_view(), name="notification-push-subscribe"),
    path(
        "notifications/push/unsubscribe/",
        views.PushUnsubscribeView.as_view(),
        name="notification-push-unsubscribe",
    ),
    path("notifications/unsubscribe/", views.UnsubscribeView.as_view(), name="notification-unsubscribe"),
    *router.urls,
]
