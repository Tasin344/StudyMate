"""Forms for registration, profile editing and password resets."""

from __future__ import annotations

from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import PasswordResetForm as BasePasswordResetForm
from django.contrib.auth.forms import UserCreationForm
from django.urls import reverse
from django.utils import timezone

User = get_user_model()


class StudentRegistrationForm(UserCreationForm):
    """Sign-up form for a new student account."""

    full_name = forms.CharField(
        max_length=150,
        required=False,
        widget=forms.TextInput(
            attrs={"placeholder": "Your full name", "class": "form-control"}
        ),
    )
    institution = forms.CharField(
        max_length=150,
        required=False,
        widget=forms.TextInput(
            attrs={"placeholder": "e.g. BUBT", "class": "form-control"}
        ),
    )
    preferred_language = forms.ChoiceField(
        choices=[("en", "English"), ("bn", "Bangla")],
        initial="en",
        required=False,
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    accept_terms = forms.BooleanField(
        required=True,
        label="I accept the Terms of Service and the Privacy Policy",
        error_messages={
            "required": "Accept the Terms of Service and the Privacy Policy to create an account."
        },
        widget=forms.CheckboxInput(attrs={"class": "form-check-input"}),
    )

    class Meta:
        model = User
        fields = (
            "username",
            "email",
            "full_name",
            "institution",
            "preferred_language",
        )
        widgets = {
            "username": forms.TextInput(
                attrs={"placeholder": "Choose a username", "class": "form-control"}
            ),
            "email": forms.EmailInput(
                attrs={"placeholder": "you@example.com", "class": "form-control"}
            ),
        }

    def clean_email(self):
        email = (self.cleaned_data.get("email") or "").strip().lower()
        if not email:
            raise forms.ValidationError("An email address is required.")
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("An account with this email already exists.")
        return email

    def save(self, commit=True):
        user = super().save(commit=False)
        user.email = self.cleaned_data.get("email", "")
        user.full_name = self.cleaned_data.get("full_name", "")
        user.institution = self.cleaned_data.get("institution", "")
        user.preferred_language = self.cleaned_data.get("preferred_language", "en")
        user.role = User.Role.STUDENT
        user.terms_accepted_at = timezone.now()
        if commit:
            user.save()
        return user


class ProfileForm(forms.ModelForm):
    """Edit the parts of the profile a student controls."""

    class Meta:
        model = User
        fields = ("full_name", "email", "institution", "preferred_language")
        widgets = {
            "full_name": forms.TextInput(attrs={"class": "form-control"}),
            "email": forms.EmailInput(attrs={"class": "form-control"}),
            "institution": forms.TextInput(attrs={"class": "form-control"}),
            "preferred_language": forms.Select(attrs={"class": "form-select"}),
        }


class PasswordResetForm(BasePasswordResetForm):
    """Ask for a username or an email address to start a password reset.

    The sign-in accepts either, so the reset does too.  The field keeps
    the name Django's reset machinery reads the address from, but it takes
    a plain string, because a username is not an email address.

    The form never says whether an account exists: an address that matches
    nobody is a form without an error, and the view answers with the same
    page either way.
    """

    email = forms.CharField(
        label="Username or email address",
        max_length=254,
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": "you@example.com or your username",
                "autocomplete": "username",
                "autofocus": True,
            }
        ),
    )

    def __init__(self, *args, **kwargs):
        """Remember the request, which the mail needs for an absolute link."""
        self.request = kwargs.pop("request", None)
        self.password_reset_url = ""
        super().__init__(*args, **kwargs)

    def get_users(self, email):
        """Return the active users a username or email address matches.

        A username wins over an email address, which is the order the
        sign-in uses as well.  Accounts without a usable password are left
        out, because there is nothing to reset for them.
        """
        value = (email or "").strip()

        users = list(
            User._default_manager.filter(username__iexact=value, is_active=True)
        )
        if not users:
            users = list(
                User._default_manager.filter(email__iexact=value, is_active=True)
            )

        return [user for user in users if user.has_usable_password()]

    def send_mail(
        self,
        subject_template_name,
        email_template_name,
        context,
        from_email,
        to_email,
        html_email_template_name=None,
    ):
        """Send the reset mail, with an absolute link in the body."""
        url = self.build_reset_url(context)
        self.password_reset_url = url
        super().send_mail(
            subject_template_name,
            email_template_name,
            {**context, "password_reset_url": url},
            from_email,
            to_email,
            html_email_template_name=html_email_template_name,
        )

    def build_reset_url(self, context) -> str:
        """Return the absolute URL of the reset link of one user.

        The link is built from the request, so the scheme and the host are
        the ones the student actually reached the site with.
        """
        path = reverse(
            "accounts:password_reset_confirm",
            kwargs={
                "uidb64": context.get("uid", ""),
                "token": context.get("token", ""),
            },
        )
        if self.request is None:
            return path
        return self.request.build_absolute_uri(path)


class SpaPasswordResetForm(PasswordResetForm):
    """The reset form of the single-page app.

    The mail links to the app's ``#/reset/<uidb64>/<token>`` route instead
    of the server-rendered confirmation page.
    """

    def build_reset_url(self, context) -> str:
        from .services import spa_url

        return spa_url(
            self.request, f"reset/{context.get('uid', '')}/{context.get('token', '')}"
        )
