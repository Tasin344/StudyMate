"""Forms for course management."""

from __future__ import annotations

from django import forms

from .models import Course


class CourseForm(forms.ModelForm):
    """Create or edit a course."""

    class Meta:
        model = Course
        fields = (
            "code",
            "title",
            "description",
            "semester",
            "instructor",
            "color",
        )
        widgets = {
            "code": forms.TextInput(
                attrs={
                    "placeholder": "e.g. CSE-401",
                    "class": "form-control",
                    "maxlength": 32,
                }
            ),
            "title": forms.TextInput(
                attrs={"placeholder": "e.g. Software Development IV", "class": "form-control"}
            ),
            "description": forms.Textarea(
                attrs={
                    "placeholder": "What is this course about?",
                    "class": "form-control",
                    "rows": 3,
                }
            ),
            "semester": forms.TextInput(
                attrs={"placeholder": "e.g. 8th", "class": "form-control"}
            ),
            "instructor": forms.TextInput(
                attrs={"placeholder": "Instructor's name", "class": "form-control"}
            ),
            "color": forms.Select(attrs={"class": "form-select"}),
        }

    def clean_code(self):
        code = (self.cleaned_data.get("code") or "").strip().upper()
        if not code:
            raise forms.ValidationError("A course code is required.")
        return code
