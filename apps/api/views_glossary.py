"""Bilingual course glossary API.

    GET /api/learner/glossary/?course=<id>   every concept of the course with its
                                             English term, Bangla term and one-line
                                             Bangla explanation (the English
                                             definition alone until the cards are
                                             written)

Students only ever see their own courses.
"""

from __future__ import annotations

from rest_framework.response import Response
from rest_framework.views import APIView

from apps.learner.glossary import course_glossary
from apps.learner.models import ConceptMap

from .views_learner import CourseQueryMixin


class GlossaryView(CourseQueryMixin, APIView):
    def get(self, request):
        course, error = self.course_or_error(request)
        if error:
            return error
        terms = course_glossary(course)
        written = sum(1 for term in terms if term["term_bn"] or term["explanation_bn"])
        state = ConceptMap.objects.filter(course=course).values_list("status", flat=True).first()
        return Response({
            "course": str(course.pk),
            "map_status": state or ConceptMap.Status.EMPTY,
            # complete | partial | english (no Bangla cards yet) | empty (no concepts)
            "status": "empty" if not terms else "complete" if written == len(terms) else "partial" if written else "english",
            "terms": terms,
        })
