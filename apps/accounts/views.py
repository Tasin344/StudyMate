"""Registration, profile, password-reset and email-verification views."""

from __future__ import annotations

from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.urls import reverse_lazy
from django.views.decorators.http import require_http_methods

from .forms import PasswordResetForm, ProfileForm, StudentRegistrationForm
from .services import (
    record_email_verification,
    send_verification_email,
    verify_email_token,
)


@require_http_methods(["GET", "POST"])
def register_view(request):
    """Register a new student account."""
    if request.user.is_authenticated:
        return redirect("dashboard:home")

    if request.method == "POST":
        form = StudentRegistrationForm(request.POST)
        if form.is_valid():
            user = form.save()
            login(request, user)
            messages.success(
                request,
                f"Welcome to StudyMate AI, {user.display_name}. Create your first course to get started.",
            )
            # The address is only worth something once it is proven, so
            # the verification link goes out with the account.
            import logging

            try:
                send_verification_email(user, request)
            except Exception:  # noqa: BLE001
                logging.getLogger("studymate.accounts").exception(
                    "Could not send the verification email to %s", user.email
                )
            return redirect("dashboard:home")
    else:
        form = StudentRegistrationForm()

    return render(request, "accounts/register.html", {"form": form})


@login_required
@require_http_methods(["GET", "POST"])
def profile_view(request):
    """View and update the signed-in user's profile."""
    if request.method == "POST":
        form = ProfileForm(request.POST, instance=request.user)
        if form.is_valid():
            form.save()
            messages.success(request, "Your profile has been updated.")
            return redirect("accounts:profile")
    else:
        form = ProfileForm(instance=request.user)

    return render(request, "accounts/profile.html", {"form": form})


class PasswordResetView(auth_views.PasswordResetView):
    """Send a password-reset link to a username or an email address."""

    form_class = PasswordResetForm
    success_url = reverse_lazy("accounts:password_reset_done")
    template_name = "registration/password_reset_form.html"
    subject_template_name = "registration/password_reset_subject.txt"
    email_template_name = "registration/password_reset_email.html"

    def get_form_kwargs(self):
        """Hand the request to the form, which needs it for the link."""
        kwargs = super().get_form_kwargs()
        kwargs["request"] = self.request
        return kwargs


class PasswordResetDoneView(auth_views.PasswordResetDoneView):
    """Tell the student that the reset link is on its way."""

    template_name = "registration/password_reset_done.html"


class PasswordResetConfirmView(auth_views.PasswordResetConfirmView):
    """Let the holder of a reset link choose a new password."""

    success_url = reverse_lazy("accounts:password_reset_complete")
    template_name = "registration/password_reset_confirm.html"


class PasswordResetCompleteView(auth_views.PasswordResetCompleteView):
    """Confirm that the password has been changed."""

    template_name = "registration/password_reset_complete.html"


@require_http_methods(["GET"])
def verify_email_view(request, token):
    """Verify an email address from the link in the verification mail.

    The token is signed, so it belongs to one account only, and it stops
    working once it is a few days old.  A link that does not check out
    says so, but never says whose it was.
    """
    user = verify_email_token(token)
    if user is None:
        return render(request, "accounts/verify_email.html", {"verified": False})

    record_email_verification(user)
    return render(
        request, "accounts/verify_email.html", {"verified": True, "user": user}
    )
