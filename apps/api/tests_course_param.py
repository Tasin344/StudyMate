"""Learner endpoints called without ``?course=`` say "Choose a course." (400), like their siblings.

Found in the SQA permission sweep: /api/learner/forecast/, /api/learner/answers/ and
/api/learner/answers/questions/ answered a missing course with 404 "That course does not exist.",
while /api/learner/map/ and /api/learner/diagnosis/ answer 400 course_required.
"""

from rest_framework.test import APITestCase

from apps.learner.tests.factories import make_course, make_user


class MissingCourseTests(APITestCase):
    def setUp(self):
        self.user = make_user("sqa_param")
        self.client.force_authenticate(self.user)

    def test_no_course_is_a_bad_request(self):
        for path in ("/api/learner/forecast/", "/api/learner/answers/", "/api/learner/answers/questions/",
                     "/api/learner/map/", "/api/learner/diagnosis/"):
            response = self.client.get(path)
            self.assertEqual(response.status_code, 400, path)
            self.assertEqual(response.data["error"]["code"], "course_required", path)

    def test_an_unknown_course_is_still_not_found(self):
        for path in ("/api/learner/forecast/", "/api/learner/answers/", "/api/learner/answers/questions/"):
            response = self.client.get(path, {"course": "00000000-0000-0000-0000-000000000000"})
            self.assertEqual(response.status_code, 404, path)

    def test_with_a_course_they_answer(self):
        course = make_course(self.user, code="SQA 1", title="QA")
        for path in ("/api/learner/forecast/", "/api/learner/answers/", "/api/learner/answers/questions/"):
            self.assertEqual(self.client.get(path, {"course": str(course.id)}).status_code, 200, path)
