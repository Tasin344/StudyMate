"""Global leaderboard (apps/quizzes/leaderboard.py, GET /api/leaderboard/).

Covers the points rules (first attempt only, shared copies once, the daily
card cap, viva points), the periods, the course board grouped by a
normalised course code (including a class-mode shared course), ties,
privacy (hidden from others, visible to self), who is never ranked, the
course picker, the query count and authentication.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from unittest import mock
from zoneinfo import ZoneInfo

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from apps.core.models import UsageEvent
from apps.courses.models import Course, CourseMembership
from apps.learner.models import VivaSession
from apps.quizzes import leaderboard as lb
from apps.quizzes.models import Quiz, QuizAttempt

User = get_user_model()

DHAKA = ZoneInfo("Asia/Dhaka")
#: A Wednesday: the week started on Monday the 16th, the month on the 1st.
NOW = datetime(2026, 11, 18, 12, 0, tzinfo=DHAKA)
THIS_WEEK = datetime(2026, 11, 17, 10, 0, tzinfo=DHAKA)
THIS_MONTH = datetime(2026, 11, 10, 10, 0, tzinfo=DHAKA)  # before Monday
LAST_MONTH = datetime(2026, 10, 20, 10, 0, tzinfo=DHAKA)

URL = "/api/leaderboard/"


class LeaderboardTestCase(TestCase):
    def setUp(self):
        cache.clear()
        patcher = mock.patch.object(lb, "_now", return_value=NOW)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.client = APIClient()
        self._n = 0

    # -- fixtures ---------------------------------------------------------
    def student(self, name, **extra):
        self._n += 1
        username = f"{name.lower()}{self._n}"
        return User.objects.create(username=username, email=f"{username}@example.com", first_name=name, **extra)

    def course(self, owner, code="CSE 2201", title="Data Structures"):
        return Course.objects.create(owner=owner, code=code, title=title)

    def quiz(self, user, course, source=Quiz.Source.GENERATED, title="Practice quiz"):
        return Quiz.objects.create(user=user, course=course, title=title, source=source)

    def attempt(self, quiz, user, correct, when=THIS_WEEK, course=None):
        attempt = QuizAttempt.objects.create(
            quiz=quiz, user=user, course=course or quiz.course, correct_count=correct, question_count=max(correct, 10)
        )
        QuizAttempt.objects.filter(pk=attempt.pk).update(completed_at=when)
        return attempt

    def cards(self, user, count, when=THIS_WEEK, course=None):
        before = set(UsageEvent.objects.filter(user=user).values_list("pk", flat=True))
        UsageEvent.objects.bulk_create(
            [UsageEvent(user=user, course=course, event_type=UsageEvent.EventType.FLASHCARD_REVIEWED) for _ in range(count)]
        )
        new = UsageEvent.objects.filter(user=user).exclude(pk__in=before)
        UsageEvent.objects.filter(pk__in=list(new.values_list("pk", flat=True))).update(created_at=when)

    def viva(self, user, course, score, when=THIS_WEEK, status=VivaSession.Status.FINISHED):
        return VivaSession.objects.create(user=user, course=course, status=status, score=score, finished_at=when)

    def scored(self, user, points, course=None, when=THIS_WEEK):
        """A student with exactly ``points`` quiz points (points must be a multiple of 10)."""
        course = course or self.course(user, code=f"X{user.pk.hex[:6]}")
        self.attempt(self.quiz(user, course), user, points // 10, when=when)
        return user

    def get(self, viewer, **params):
        self.client.force_authenticate(viewer)
        response = self.client.get(URL, params)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    @staticmethod
    def rows(body):
        return [(e["name"], e["points"]) for e in body["entries"]]


class PointsRulesTests(LeaderboardTestCase):
    def test_only_the_first_attempt_of_a_quiz_counts(self):
        ana = self.student("Ana")
        course = self.course(ana)
        quiz = self.quiz(ana, course)
        self.attempt(quiz, ana, 3, when=THIS_WEEK - timedelta(hours=2))
        self.attempt(quiz, ana, 9, when=THIS_WEEK)  # a retake: nothing
        other = self.quiz(ana, course, title="Another quiz")
        self.attempt(other, ana, 2)
        body = self.get(ana, period="all")
        entry = body["entries"][0]
        self.assertEqual((entry["points"], entry["correct_answers"], entry["quizzes"]), (50, 5, 2))

    def test_a_retake_this_week_of_an_older_quiz_adds_nothing(self):
        ben = self.student("Ben")
        quiz = self.quiz(ben, self.course(ben))
        self.attempt(quiz, ben, 4, when=LAST_MONTH)
        self.attempt(quiz, ben, 10, when=THIS_WEEK)
        self.assertEqual(self.get(ben, period="week")["entries"], [])
        self.assertEqual(self.rows(self.get(ben, period="all")), [("Ben", 40)])

    def test_reimported_copies_of_a_shared_quiz_count_once(self):
        cy = self.student("Cy")
        course = self.course(cy)
        first = self.quiz(cy, course, source=Quiz.Source.SHARED, title="Cells quiz")
        again = self.quiz(cy, course, source=Quiz.Source.SHARED, title="Cells quiz")
        other = self.quiz(cy, course, source=Quiz.Source.SHARED, title="Genetics quiz")
        self.attempt(first, cy, 5, when=THIS_WEEK - timedelta(hours=1))
        self.attempt(again, cy, 6)  # the same share imported again: nothing
        self.attempt(other, cy, 1)
        entry = self.get(cy, period="all")["entries"][0]
        self.assertEqual((entry["points"], entry["quizzes"]), (60, 2))

    def test_card_reviews_are_capped_per_day(self):
        dee = self.student("Dee")
        self.cards(dee, lb.CARD_DAILY_CAP + 30, when=THIS_WEEK)
        self.cards(dee, 7, when=THIS_WEEK - timedelta(days=1))
        entry = self.get(dee, period="all")["entries"][0]
        self.assertEqual((entry["points"], entry["cards"]), (lb.CARD_DAILY_CAP + 7, lb.CARD_DAILY_CAP + 7))

    def test_finished_vivas_score_half_their_percent(self):
        eve = self.student("Eve")
        course = self.course(eve)
        self.viva(eve, course, 90)  # 45
        self.viva(eve, course, 45)  # 23 (half rounded up)
        self.viva(eve, course, 100)  # 50, the maximum
        self.viva(eve, course, None)  # nothing was judged
        self.viva(eve, course, 80, status=VivaSession.Status.ACTIVE)  # not finished
        entry = self.get(eve, period="all")["entries"][0]
        self.assertEqual((entry["points"], entry["vivas"]), (118, 3))
        self.assertEqual([lb.viva_points(s) for s in (0, 1, 45, 99, 100, 250)], [0, 1, 23, 50, 50, 50])

    def test_points_add_up_and_zero_point_students_are_not_listed(self):
        fay = self.student("Fay")
        course = self.course(fay)
        self.attempt(self.quiz(fay, course), fay, 2)
        self.cards(fay, 5, course=course)
        self.viva(fay, course, 60)
        zed = self.student("Zed")
        self.attempt(self.quiz(zed, self.course(zed)), zed, 0)  # took a quiz, all wrong
        body = self.get(fay, period="week")
        self.assertEqual(self.rows(body), [("Fay", 20 + 5 + 30)])
        self.assertEqual(body["participants"], 1)
        self.assertEqual(body["rules"], {"quiz_correct": 10, "card": 1, "card_daily_cap": lb.CARD_DAILY_CAP, "viva_max": 50})


class PeriodTests(LeaderboardTestCase):
    def test_week_month_and_all_time(self):
        gus = self.student("Gus")
        course = self.course(gus)
        self.attempt(self.quiz(gus, course, title="a"), gus, 1, when=THIS_WEEK)
        self.attempt(self.quiz(gus, course, title="b"), gus, 2, when=THIS_MONTH)
        self.attempt(self.quiz(gus, course, title="c"), gus, 4, when=LAST_MONTH)
        self.cards(gus, 3, when=THIS_MONTH)
        points = {p: self.get(gus, period=p)["entries"][0]["points"] for p in ("week", "month", "all")}
        self.assertEqual(points, {"week": 10, "month": 33, "all": 73})
        body = self.get(gus, period="week")
        self.assertEqual(body["period"], "week")
        self.assertTrue(body["since"].startswith("2026-11-16T00:00:00"))
        self.assertIsNone(self.get(gus, period="all")["since"])
        self.assertTrue(lb.period_start("month", NOW).isoformat().startswith("2026-11-01T00:00:00"))

    def test_the_default_period_is_this_week(self):
        hal = self.student("Hal")
        self.assertEqual(self.get(hal)["period"], "week")
        self.assertEqual(self.get(hal)["scope"], "overall")


class CourseBoardTests(LeaderboardTestCase):
    def test_courses_are_grouped_by_their_normalised_code(self):
        ana, ben, cy, dee = (self.student(n) for n in ("Ana", "Ben", "Cy", "Dee"))
        self.scored(ana, 30, course=self.course(ana, "CSE 2201", "DS"))
        self.scored(ben, 20, course=self.course(ben, "cse-2201", "Data Structures"))
        self.scored(cy, 10, course=self.course(cy, "Cse.2201", "Data Structures"))
        self.scored(dee, 40, course=self.course(dee, "CSE 2202", "Algorithms"))
        self.assertEqual(lb.normalise_code(" cse-22.01 "), "CSE2201")
        body = self.get(ana, scope="course", course="CSE2201", period="week")
        self.assertEqual(self.rows(body), [("Ana", 30), ("Ben", 20), ("Cy", 10)])
        self.assertEqual(body["course"], {"key": "CSE2201", "code": "CSE 2201", "title": "Data Structures"})
        self.assertEqual(self.rows(self.get(ana, period="week")), [("Dee", 40), ("Ana", 30), ("Ben", 20), ("Cy", 10)])

    def test_class_mode_members_rank_on_the_shared_course(self):
        owner, member = self.student("Olga"), self.student("Mia")
        shared = self.course(owner, "MAT 101", "Calculus")
        CourseMembership.objects.create(course=shared, user=member)
        quiz = self.quiz(owner, shared)
        self.attempt(quiz, member, 7)  # the member's attempt carries the shared course
        self.attempt(quiz, owner, 2)
        self.cards(member, 4, course=shared)
        body = self.get(member, scope="course", course="MAT101")
        self.assertEqual(self.rows(body), [("Mia", 74), ("Olga", 20)])
        self.assertEqual([c["key"] for c in body["courses"]], ["MAT101"])
        self.assertTrue(body["entries"][0]["is_me"])

    def test_points_from_other_courses_do_not_count_on_a_course_board(self):
        ana = self.student("Ana")
        mine = self.course(ana, "PHY 1", "Physics")
        other = self.course(ana, "CHEM 1", "Chemistry")
        self.attempt(self.quiz(ana, mine), ana, 1)
        self.attempt(self.quiz(ana, other), ana, 5)
        self.cards(ana, 3, course=other)
        self.cards(ana, 2, course=None)  # a review whose course was deleted
        self.assertEqual(self.rows(self.get(ana, scope="course", course="PHY1")), [("Ana", 10)])
        self.assertEqual(self.rows(self.get(ana)), [("Ana", 10 + 50 + 3 + 2)])

    def test_the_course_defaults_to_the_first_one_and_unknown_keys_are_404(self):
        ana, ben = self.student("Ana"), self.student("Ben")
        self.course(ana, "BIO 1", "Biology")
        self.course(ben, "SECRET 9", "Not Ana's")
        body = self.get(ana, scope="course")
        self.assertEqual(body["course"]["key"], "BIO1")
        self.client.force_authenticate(ana)
        response = self.client.get(URL, {"scope": "course", "course": "SECRET9"})
        self.assertEqual(response.status_code, 404)

    def test_a_student_without_courses_gets_an_empty_course_board(self):
        nia = self.student("Nia")
        body = self.get(nia, scope="course")
        self.assertEqual((body["course"], body["entries"], body["courses"], body["me"]["rank"]), (None, [], [], None))

    def test_the_picker_lists_own_courses_and_memberships_deduped_by_key(self):
        ana, ben, cy = self.student("Ana"), self.student("Ben"), self.student("Cy")
        self.course(ana, "CSE 2201", "DS")
        self.course(ana, "cse-2201", "DS again")  # same key: one entry
        self.course(ben, "CSE2201", "Data Structures")
        self.course(cy, "CSE-2201", "Data Structures")
        shared = self.course(ben, "MAT 101", "Calculus")
        CourseMembership.objects.create(course=shared, user=ana)
        self.course(cy, "ART 5", "Art")  # not Ana's
        courses = self.get(ana)["courses"]
        self.assertEqual(courses, [
            {"key": "CSE2201", "code": "CSE 2201", "title": "Data Structures"},
            {"key": "MAT101", "code": "MAT 101", "title": "Calculus"},
        ])

    def test_a_tie_on_titles_keeps_the_viewers_own_title(self):
        ana, ben = self.student("Ana"), self.student("Ben")
        self.course(ana, "EEE 1", "Circuits")
        self.course(ben, "EEE-1", "Electrical circuits")
        self.assertEqual(self.get(ana)["courses"][0]["title"], "Circuits")
        self.assertEqual(self.get(ben)["courses"][0]["title"], "Electrical circuits")


class RankingTests(LeaderboardTestCase):
    def test_ties_share_a_rank(self):
        viewer = self.student("Vic")
        for name, points in (("Ana", 30), ("Ben", 20), ("Cy", 20), ("Dee", 10)):
            self.scored(self.student(name), points)
        body = self.get(viewer)
        self.assertEqual([(e["name"], e["rank"]) for e in body["entries"]], [("Ana", 1), ("Ben", 2), ("Cy", 2), ("Dee", 4)])
        self.assertEqual(body["me"]["rank"], None)
        self.assertEqual(body["me"]["points"], 0)

    def test_only_the_top_50_are_listed_and_the_viewer_gets_their_own_row(self):
        students = [self.scored(self.student(f"S{i:02d}"), 10 * (i + 2)) for i in range(lb.TOP_ENTRIES + 3)]
        last = students[0]  # the fewest points
        body = self.get(last)
        self.assertEqual(len(body["entries"]), lb.TOP_ENTRIES)
        self.assertEqual(body["participants"], lb.TOP_ENTRIES + 3)
        self.assertFalse(any(e["is_me"] for e in body["entries"]))
        self.assertEqual((body["me"]["rank"], body["me"]["points"]), (lb.TOP_ENTRIES + 3, 20))
        top = self.get(students[-1])
        self.assertEqual(top["me"]["rank"], 1)
        self.assertTrue(top["entries"][0]["is_me"])

    def test_entries_carry_no_ids_or_emails_and_show_first_names_only(self):
        self.scored(self.student("Rubina", full_name="Rubina Akter", last_name="Akter"), 10)
        quiet = self.student("", full_name="Karim Hossain")  # no first_name: the first word of full_name
        self.scored(quiet, 20)
        self.scored(self.student("", full_name="Md. Sabbir Rahman"), 30)  # a prefix is not a first name
        self.scored(self.student("Md.", last_name="Nayeem Islam"), 40)
        nameless = self.scored(User.objects.create(username="quiet_owl_77", email="owl@example.com"), 50)  # never its username
        body = self.get(self.student("Vic"))
        self.assertEqual([e["name"] for e in body["entries"]], ["", "Nayeem", "Sabbir", "Karim", "Rubina"])
        text = str(body)
        for secret in ("@example.com", "Akter", "Hossain", "Rahman", "Islam", str(quiet.pk), nameless.username):
            self.assertNotIn(secret, text)
        self.assertEqual(set(body["entries"][0]), {"rank", "name", "points", "correct_answers", "quizzes", "cards", "vivas", "is_me"})


class PrivacyTests(LeaderboardTestCase):
    def test_hidden_students_are_left_out_for_others_but_see_their_own_rank(self):
        ana = self.scored(self.student("Ana"), 30)
        hid = self.scored(self.student("Hidi", show_on_leaderboards=False), 50)
        self.scored(self.student("Ben"), 10)
        others = self.get(ana)
        self.assertEqual(self.rows(others), [("Ana", 30), ("Ben", 10)])
        self.assertEqual(others["participants"], 2)
        own = self.get(hid)
        self.assertEqual(self.rows(own), [("Ana", 30), ("Ben", 10)])
        self.assertEqual((own["me"]["rank"], own["me"]["points"], own["me"]["hidden"]), (1, 50, True))
        self.assertFalse(own["entries"][0]["is_me"])

    def test_opting_out_through_the_profile_applies_at_once(self):
        ana = self.scored(self.student("Ana"), 30)
        ben = self.scored(self.student("Ben"), 10)
        self.assertEqual(self.rows(self.get(ben)), [("Ana", 30), ("Ben", 10)])  # now cached
        self.client.force_authenticate(ana)
        profile = self.client.get("/api/auth/profile/").json()
        self.assertIs(profile["show_on_leaderboards"], True)
        response = self.client.patch("/api/auth/profile/", {"show_on_leaderboards": False}, format="json")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertIs(response.json()["show_on_leaderboards"], False)
        ana.refresh_from_db()
        self.assertFalse(ana.show_on_leaderboards)
        self.assertEqual(self.rows(self.get(ben)), [("Ben", 10)])
        self.client.force_authenticate(ana)
        self.client.patch("/api/auth/profile/", {"show_on_leaderboards": True}, format="json")
        self.assertEqual(self.rows(self.get(ben)), [("Ana", 30), ("Ben", 10)])

    def test_staff_and_inactive_accounts_are_never_ranked(self):
        self.scored(self.student("Stan", is_staff=True), 90)
        self.scored(self.student("Ina", is_active=False), 80)
        self.scored(self.student("Adi", role=User.Role.ADMIN), 70)
        self.scored(self.student("Ana"), 10)
        staff = User.objects.get(first_name="Stan")
        self.assertEqual(self.rows(self.get(staff)), [("Ana", 10)])
        self.assertIsNone(self.get(staff)["me"])


class ApiTests(LeaderboardTestCase):
    def test_authentication_is_required(self):
        self.assertIn(self.client.get(URL).status_code, (401, 403))

    def test_bad_parameters_are_400(self):
        ana = self.student("Ana")
        self.client.force_authenticate(ana)
        for params in ({"scope": "galaxy"}, {"period": "year"}):
            response = self.client.get(URL, params)
            self.assertEqual(response.status_code, 400, params)
            self.assertIn("error", response.json())

    def test_the_query_count_does_not_grow_with_the_number_of_students(self):
        def count(students):
            cache.clear()
            course_code = f"Q{students}"
            for i in range(students):
                user = self.student(f"N{students}x{i}")
                course = self.course(user, course_code, "Q")
                self.scored(user, 10 * (i + 1), course=course)
                self.cards(user, 2, course=course)
                self.viva(user, course, 50)
            viewer = self.student(f"V{students}")
            self.course(viewer, course_code, "Q")
            self.client.force_authenticate(viewer)
            counts = []
            for params in ({}, {"scope": "course", "course": course_code}):
                with CaptureQueriesContext(connection) as queries:
                    self.assertEqual(self.client.get(URL, params).status_code, 200)
                counts.append(len(queries))
            return counts

        self.assertEqual(count(1), count(8))

    def test_boards_are_cached_for_a_minute(self):
        ana = self.scored(self.student("Ana"), 30)
        viewer = self.student("Vic")
        self.assertEqual(self.rows(self.get(viewer)), [("Ana", 30)])
        self.scored(self.student("Ben"), 50)
        self.assertEqual(self.rows(self.get(viewer)), [("Ana", 30)])  # cached
        cache.clear()
        self.assertEqual(self.rows(self.get(viewer)), [("Ben", 50), ("Ana", 30)])
        self.assertTrue(ana)
