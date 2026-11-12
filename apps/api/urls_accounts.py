"""API routes for: Account lifecycle, privacy, data export, onboarding.

Included by apps/api/urls.py under /api/ (and /api/v1/).  Use a local
``DefaultRouter`` for viewsets and plain ``path()`` for views.
"""

from django.urls import path

from . import views_account, views_auth

urlpatterns = [
    # Password reset (signed out)
    path("auth/password-reset/", views_auth.password_reset_view, name="password-reset"),
    path(
        "auth/password-reset/validate/",
        views_auth.password_reset_validate_view,
        name="password-reset-validate",
    ),
    path(
        "auth/password-reset/confirm/",
        views_auth.password_reset_confirm_view,
        name="password-reset-confirm",
    ),
    # Email verification
    path("auth/verify-email/", views_auth.verify_email_view, name="verify-email"),
    path(
        "auth/verify-email/resend/",
        views_auth.resend_verification_view,
        name="verify-email-resend",
    ),
    # Account lifecycle
    path("account/sign-out-all/", views_account.sign_out_all_view, name="account-sign-out-all"),
    path("account/export/", views_account.export_view, name="account-export"),
    path("account/delete/", views_account.delete_account_view, name="account-delete"),
    path("account/onboarding/", views_account.onboarding_view, name="account-onboarding"),
    path("account/sample-course/", views_account.sample_course_view, name="account-sample-course"),
    path("account/policy/", views_account.policy_view, name="account-policy"),
]
