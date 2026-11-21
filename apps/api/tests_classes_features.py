"""Class mode across the features: a member uses the shared material, never changes it,
and never sees the owner's own study data (and the owner never sees the member's).
A stranger who knows the course id gets 404 everywhere."""

from __future__ import annotations

from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from rest_framework.test import APIClient

from apps.chat.models import ChatSession
from apps.courses import access
from apps.learner.models import Concept, PastPaper, PastQuestion, WrittenAnswer
from apps.learner.tests.factories import make_course, make_document, make_user
from apps.quizzes.models import Quiz


def client_for(user):
    client = APIClient()
    client.force_authenticate(user)
    return client


class SharedCourseFeatureTests(TestCase):
    def setUp(self):
        cache.clear()
        self.owner, self.member, self.stranger = make_user("owner"), make_user("member"), make_user("stranger")
        self.course = make_course(self.owner, code="BIO 101", title="Photosynthesis")
        self.private = make_course(self.owner, code="BIO 102", title="Private")
        self.document = make_document(self.course)
        self.private_document = make_document(self.private, title="Private notes")
        self.concepts = [Concept.objects.create(course=self.course, name=n, key=n.lower(), order=i)
                         for i, n in enumerate(["Calvin cycle", "Light reactions", "Chlorophyll"])]
        self.paper = PastPaper.objects.create(owner=self.owner, course=self.course, year=2023, term="Final",
                                              original_filename="2023.pdf", file="past_papers/x.pdf", file_type="pdf",
                                              status=PastPaper.Status.READY)
        PastQuestion.objects.create(paper=self.paper, course=self.course, number="1", order=1, marks=8,
                                    text="Describe the Calvin cycle.")
        access.join(self.member, access.share(self.course))
        self.api = {u.username: client_for(u) for u in (self.owner, self.member, self.stranger)}
        self.cid = str(self.course.pk)

    # -- the material: read, never change ------------------------------------------
    def test_documents(self):
        member = self.api["member"]
        listed = member.get("/api/documents/", {"course": self.cid}).data
        rows = listed["results"] if isinstance(listed, dict) else listed
        self.assertEqual([r["id"] for r in rows], [str(self.document.pk)])
        self.assertFalse(rows[0]["is_mine"])
        self.assertEqual(member.get(f"/api/documents/{self.document.pk}/").status_code, 200)
        self.assertEqual(member.get(f"/api/documents/{self.document.pk}/pages/").status_code, 200)
        self.assertEqual(self.api["stranger"].get(f"/api/documents/{self.document.pk}/pages/").status_code, 404)
        # Never the owner's other courses; never delete; never upload into the class.
        self.assertEqual(member.get(f"/api/documents/{self.private_document.pk}/").status_code, 404)
        self.assertEqual(member.delete(f"/api/documents/{self.document.pk}/remove/").status_code, 404)
        upload = member.post("/api/documents/upload/", {
            "course": self.cid, "title": "Mine", "file": SimpleUploadedFile("n.txt", b"Some notes " * 20, "text/plain"),
        }, format="multipart")
        self.assertIn(upload.status_code, (400, 404))
        self.assertEqual(self.course.documents.count(), 1)
        self.assertEqual(self.api["stranger"].get(f"/api/documents/{self.document.pk}/").status_code, 404)

    def test_concept_map_forecast_and_papers(self):
        member, stranger = self.api["member"], self.api["stranger"]
        self.assertEqual(member.get("/api/learner/map/", {"course": self.cid}).status_code, 200)
        self.assertEqual(member.get(f"/api/learner/concepts/{self.concepts[0].pk}/").status_code, 200)
        self.assertEqual(member.post("/api/learner/rebuild/", {"course": self.cid}, format="json").status_code, 404)
        self.assertEqual(member.get("/api/learner/forecast/", {"course": self.cid}).status_code, 200)
        papers = member.get("/api/learner/papers/", {"course": self.cid}).data["results"]
        self.assertEqual([p["id"] for p in papers], [self.paper.pk])
        self.assertEqual(member.delete(f"/api/learner/papers/{self.paper.pk}/").status_code, 404)
        self.assertTrue(PastPaper.objects.filter(pk=self.paper.pk).exists())
        upload = member.post("/api/learner/papers/", {
            "course": self.cid, "year": 2024, "term": "Final",
            "file": SimpleUploadedFile("p.txt", b"1. Explain photolysis. [8 marks]\n" * 3, "text/plain"),
        }, format="multipart")
        self.assertEqual(upload.status_code, 404)
        for path in ("/api/learner/map/", "/api/learner/forecast/", "/api/learner/papers/",
                     "/api/learner/diagnostic/", "/api/learner/watch-plan/", "/api/learner/answers/questions/"):
            response = stranger.get(path, {"course": self.cid})
            self.assertEqual(response.status_code, 404, path)
            if path != "/api/learner/papers/":
                self.assertEqual(member.get(path, {"course": self.cid}).status_code, 200, path)
        self.assertEqual(stranger.get(f"/api/learner/concepts/{self.concepts[0].pk}/").status_code, 404)

    # -- own data: each side sees only its own --------------------------------------------
    def test_chats_quizzes_and_notes_stay_private_both_ways(self):
        owner, member = self.api["owner"], self.api["member"]
        made = member.post("/api/chats/", {"course": self.cid, "title": "My questions"}, format="json")
        self.assertEqual(made.status_code, 201, made.data)
        ChatSession.objects.create(user=self.owner, course=self.course, title="Owner's chat")
        Quiz.objects.create(user=self.owner, course=self.course, title="Owner's quiz")
        Quiz.objects.create(user=self.member, course=self.course, title="Member's quiz")

        def titles(api, path):
            data = api.get(path, {"course": self.cid, "page_size": 100}).data
            return sorted(r["title"] for r in (data["results"] if isinstance(data, dict) else data))

        self.assertEqual(titles(member, "/api/chats/"), ["My questions"])
        self.assertEqual(titles(owner, "/api/chats/"), ["Owner's chat"])
        self.assertEqual(titles(member, "/api/quizzes/"), ["Member's quiz"])
        self.assertEqual(titles(owner, "/api/quizzes/"), ["Owner's quiz"])
        note = member.post("/api/notes/", {"course": self.cid, "title": "Member note", "body": "x"}, format="json")
        self.assertEqual(note.status_code, 201, note.data)
        self.assertEqual(titles(owner, "/api/notes/"), [])

    def test_mastery_and_marked_answers_stay_private(self):
        from apps.learner import services

        services.record(self.owner, self.course, [services.Evidence(self.concepts[0].pk, 1.0, 1.0, services.Source.QUIZ)])
        WrittenAnswer.objects.create(user=self.owner, course=self.course, question="Q", marks=8, answer="A", awarded=7)
        member = self.api["member"]
        nodes = member.get("/api/learner/map/", {"course": self.cid}).data["nodes"]
        self.assertTrue(all(n["evidence"] == 0 for n in nodes))       # the owner's answers are not hers
        self.assertEqual(member.get("/api/learner/answers/", {"course": self.cid}).data["results"], [])
        self.assertEqual(member.get("/api/learner/diagnostic/", {"course": self.cid}).data["state"], "ready")
        owner_nodes = self.api["owner"].get("/api/learner/map/", {"course": self.cid}).data["nodes"]
        self.assertTrue(any(n["evidence"] > 0 for n in owner_nodes))

    def test_after_leaving_everything_is_404(self):
        access.leave(self.member, self.course)
        member = self.api["member"]
        self.assertEqual(member.get(f"/api/documents/{self.document.pk}/").status_code, 404)
        self.assertEqual(member.get("/api/learner/map/", {"course": self.cid}).status_code, 404)
        self.assertEqual(member.post("/api/chats/", {"course": self.cid, "title": "x"}, format="json").status_code, 400)


class SharedCourseRequestTests(TestCase):
    """Generation requests and the old course page in a shared course."""

    def setUp(self):
        self.owner, self.member, self.stranger = make_user("owner2"), make_user("member2"), make_user("stranger2")
        self.course = make_course(self.owner, code="CHEM 101", title="Reactions")
        self.document = make_document(self.course)
        access.join(self.member, access.share(self.course))

    def _validate(self, user, document_ids):
        from rest_framework.test import APIRequestFactory

        from apps.api.serializers import QuizRequestSerializer

        request = APIRequestFactory().post("/api/generate/quiz/")
        request.user = user
        serializer = QuizRequestSerializer(data={"course": str(self.course.pk), "document_ids": document_ids},
                                           context={"request": request})
        return serializer

    def test_a_member_may_pick_documents_of_the_shared_course(self):
        serializer = self._validate(self.member, [str(self.document.pk)])
        self.assertTrue(serializer.is_valid(), serializer.errors)
        self.assertEqual([str(d) for d in serializer.validated_data["document_ids"]], [str(self.document.pk)])

    def test_a_stranger_learns_nothing_about_the_course(self):
        serializer = self._validate(self.stranger, [str(self.document.pk)])
        self.assertFalse(serializer.is_valid())
        self.assertEqual(serializer.errors["course"], ["That course does not exist."])

    def test_the_old_course_page_warns_that_classmates_lose_access_on_delete(self):
        from django.urls import reverse

        self.client.force_login(self.owner)
        page = self.client.get(reverse("courses:detail", args=[self.course.pk])).content.decode()
        self.assertIn("1 classmate loses access, and their quizzes, chats and progress on it are deleted too.", page)
        access.stop_sharing(self.course)
        page = self.client.get(reverse("courses:detail", args=[self.course.pk])).content.decode()
        self.assertNotIn("classmate", page)
