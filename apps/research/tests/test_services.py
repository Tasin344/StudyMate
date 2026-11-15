"""Assignment, test forms, the student flow and the exposure log."""

from __future__ import annotations

from collections import Counter
from datetime import timedelta

from django.test import TestCase, override_settings
from django.utils import timezone

from apps.learner.models import Concept, QuestionConcept, TeachBackAttempt
from apps.learner.services import create_repair_session
from apps.quizzes.models import Flashcard, FlashcardDeck, Question, Quiz, QuizAttempt
from apps.quizzes.reviews import record_review
from apps.research import assessments, assignment, services
from apps.research.models import Assessment, AssessmentItem, Enrollment, Study, StudyEvent

from .factories import CONCEPTS, answer_all, enrolled, make_course, make_study, make_user


class AssignmentTests(TestCase):
    def test_strata_are_thirds_of_the_score_range(self):
        self.assertEqual(assignment.stratum_for(0), "low")
        self.assertEqual(assignment.stratum_for(33.3), "low")
        self.assertEqual(assignment.stratum_for(33.34), "mid")
        self.assertEqual(assignment.stratum_for(66.6), "mid")
        self.assertEqual(assignment.stratum_for(66.67), "high")
        self.assertEqual(assignment.stratum_for(100), "high")

    def test_every_block_is_balanced_and_reproducible(self):
        keys = ["repair", "control"]
        for seed in (1, 2, 99):
            for stratum in ("low", "mid", "high"):
                sequence = [assignment.arm_at(seed, stratum, i, keys) for i in range(40)]
                for start in range(0, 40, 4):
                    self.assertEqual(Counter(sequence[start:start + 4]), {"repair": 2, "control": 2})
                self.assertEqual(sequence, [assignment.arm_at(seed, stratum, i, keys) for i in range(40)])
        orders = {tuple(assignment.arm_at(seed, "low", i, keys) for i in range(12)) for seed in range(20)}
        self.assertGreater(len(orders), 1, "the seed must change the sequence")

    @override_settings(RESEARCH_BLOCK_SIZE=5)
    def test_block_size_rounds_up_to_a_multiple_of_the_arms(self):
        self.assertEqual(assignment.block_size(2), 6)

    def test_assign_records_stratum_position_and_due_date(self):
        study = make_study(duration_days=7)
        first = enrolled(study, "a")
        second = enrolled(study, "b")
        self.assertEqual((first.stratum, first.assignment_index), ("high", 0))
        self.assertEqual((second.stratum, second.assignment_index), ("high", 1))
        self.assertEqual(first.arm.key, assignment.arm_at(study.seed, "high", 0, ["repair", "control"]))
        self.assertAlmostEqual((first.post_due_at - first.assigned_at).total_seconds(), 7 * 86400, delta=1)
        low = enrolled(study, "c", pre_correct=False)
        self.assertEqual((low.stratum, low.assignment_index), ("low", 0))


class FormTests(TestCase):
    def setUp(self):
        self.study = make_study()
        self.user = make_user()
        make_course(self.user)
        self.enrollment = services.enroll(self.study, self.user, consent=True)

    def test_definitions_drop_their_own_subject(self):
        concept = Concept(name="ATP", description="ATP is the energy currency of the cell.")
        self.assertEqual(assessments.definition(concept), "The energy currency of the cell.")
        concept = Concept(name="Glucose", description="A sugar; glucose fuels cells.")
        self.assertEqual(assessments.definition(concept), "A sugar; _____ fuels cells.")

    def test_mask_blanks_the_concept_name(self):
        self.assertEqual(assessments.mask("ATP is the energy currency; atp moves.", "ATP"),
                         "_____ is the energy currency; _____ moves.")
        self.assertEqual(assessments.mask("Glucose-like sugars", "Glucose"), "_____-like sugars")

    def test_pre_test_follows_the_blueprint(self):
        pre = self.enrollment.assessments.get(kind="pre")
        items = list(pre.items.all())
        self.assertEqual(len(items), 10)
        self.assertEqual(pre.form, self.enrollment.form_order[0])
        per_concept = Counter(item.concept_id for item in items)
        self.assertEqual(len(per_concept), 5)
        self.assertTrue(all(count == 2 for count in per_concept.values()))
        for item in items:
            name = item.concept_name.lower()
            if item.question_type == "mcq":
                self.assertEqual(len(item.options), 4)
                self.assertEqual(len(set(item.options)), 4)
            else:
                self.assertEqual(item.options, ["True", "False"])
            if item.stem == AssessmentItem.Stem.DESCRIBE:
                self.assertTrue(all(name not in option.lower() for option in item.options))
            else:
                self.assertNotIn(name, item.statement.lower())

    def test_post_test_is_a_parallel_form(self):
        pre = self.enrollment.assessments.get(kind="pre")
        services.submit(pre, answer_all(pre))
        self.enrollment.refresh_from_db()
        self.study.post_test_open = True
        self.study.save()
        post = services.post_test(self.enrollment)
        self.assertNotEqual(pre.form, post.form)
        shape = lambda a: Counter((i.concept_id, i.slot, i.question_type) for i in a.items.all())  # noqa: E731
        self.assertEqual(shape(pre), shape(post))
        stems = lambda a, slot: {i.stem for i in a.items.filter(slot=slot)}  # noqa: E731
        self.assertEqual(stems(pre, 1) | stems(post, 1), {"describe", "identify"})
        self.assertEqual(len(stems(pre, 1)), 1)
        truths = {(i.concept_id, a.kind): i.correct_index for a in (pre, post) for i in a.items.filter(slot=2)}
        for concept_id in {key[0] for key in truths}:
            self.assertNotEqual(truths[(concept_id, "pre")], truths[(concept_id, "post")])

    def test_grading_scores_per_concept(self):
        pre = self.enrollment.assessments.get(kind="pre")
        answers = answer_all(pre)
        wrong = pre.items.filter(slot=1).first()
        answers[str(wrong.pk)] = (wrong.correct_index + 1) % 4
        graded = services.submit(pre, answers)
        self.assertEqual(graded.score, 90.0)
        self.assertEqual(graded.per_concept[str(wrong.concept_id)], 0.5)
        self.assertEqual(sum(1 for v in graded.per_concept.values() if v == 1.0), 4)
        wrong.refresh_from_db()
        self.assertIs(wrong.is_correct, False)

    def test_false_statements_are_unused_definitions_that_do_not_name_the_concept(self):
        extra = CONCEPTS + [("NADPH", "A carrier molecule that brings electrons to the second stage."),
                            ("Stroma", "The fluid that surrounds the thylakoids."),
                            ("RuBP", "The five-carbon sugar that accepts carbon dioxide.")]
        user = make_user("pool")
        course = make_course(user, concepts=extra)
        enrollment = services.enroll(make_study(title="Pool", seed=99), user, consent=True)
        pool = assessments.described_concepts(course)
        definitions = {assessments.definition(c) for c in pool}
        items = list(enrollment.assessments.get().items.filter(slot=2))
        self.assertEqual(len({i.statement for i in items}), len(items))
        for item in items:
            self.assertIn(item.statement, definitions)

    def test_one_item_per_concept(self):
        study = make_study(title="Short", items_per_concept=1, concepts_per_test=4)
        other = make_user("short")
        make_course(other)
        enrollment = services.enroll(study, other, consent=True)
        self.assertEqual(enrollment.assessments.get().items.count(), 4)


class FlowTests(TestCase):
    def setUp(self):
        self.study = make_study()
        self.user = make_user()
        self.course = make_course(self.user)

    def test_enrolment_needs_consent_scope_and_a_concept_map(self):
        with self.assertRaises(services.StudyError) as ctx:
            services.enroll(self.study, self.user, consent=False)
        self.assertEqual(ctx.exception.code, "consent_required")
        outsider = make_user("outsider")
        make_course(outsider, code="CHEM 1")
        with self.assertRaises(services.StudyError) as ctx:
            services.enroll(self.study, outsider, consent=True)
        self.assertEqual(ctx.exception.code, "not_eligible")
        thin = make_user("thin")
        make_course(thin, code="bio  101", concepts=[("A", "A first definition here"), ("B", "B second definition")])
        self.assertIsNone(services.eligible_course(self.study, thin))
        enrollment = services.enroll(self.study, self.user, consent=True)
        self.assertEqual(enrollment.course, self.course)
        self.assertEqual(enrollment.consent_version, "1.0")
        self.assertEqual(services.state(enrollment), "pretest")
        with self.assertRaises(services.StudyError) as ctx:
            services.enroll(self.study, self.user, consent=True)
        self.assertEqual(ctx.exception.code, "already_enrolled")

    def test_any_scope_and_the_recruiting_window(self):
        study = make_study(title="Any", scope=Study.Scope.ANY, course_codes=[])
        other = make_user("chem")
        make_course(other, code="CHEM 9")
        self.assertIsNotNone(services.eligible_course(study, other))
        study.ends_on = timezone.localdate() - timedelta(days=1)
        self.assertFalse(services.accepting(study))
        study.ends_on = None
        study.status = Study.Status.DRAFT
        self.assertFalse(services.accepting(study))

    def test_one_live_study_at_a_time(self):
        services.enroll(self.study, self.user, consent=True)
        second = make_study(title="Second")
        with self.assertRaises(services.StudyError) as ctx:
            services.enroll(second, self.user, consent=True)
        self.assertEqual(ctx.exception.code, "other_study")

    def test_full_journey(self):
        enrollment = services.enroll(self.study, self.user, consent=True)
        self.assertIsNone(services.arm_for(self.user))
        pre = enrollment.assessments.get(kind="pre")
        services.submit(pre, answer_all(pre, correct=False))
        enrollment.refresh_from_db()
        self.assertEqual((enrollment.pre_score, enrollment.stratum), (0.0, "low"))
        self.assertEqual(services.state(enrollment), "active")
        self.assertIn(services.arm_for(self.user), ("repair", "control"))
        with self.assertRaises(services.StudyError):
            services.submit(pre, answer_all(pre))
        with self.assertRaises(services.StudyError) as ctx:
            services.post_test(enrollment)
        self.assertEqual(ctx.exception.code, "not_due")
        self.assertEqual(services.state(enrollment, now=enrollment.post_due_at + timedelta(seconds=1)), "posttest")
        Enrollment.objects.filter(pk=enrollment.pk).update(post_due_at=timezone.now() - timedelta(minutes=1))
        enrollment.refresh_from_db()
        post = services.post_test(enrollment)
        self.assertEqual(services.post_test(enrollment), post)
        services.submit(post, answer_all(post))
        enrollment.refresh_from_db()
        self.assertEqual(enrollment.post_score, 100.0)
        self.assertEqual(services.state(enrollment), "completed")
        self.assertIsNone(services.arm_for(self.user), "the normal app returns after the post-test")

    def test_closing_the_study_ends_the_arm(self):
        enrollment = enrolled(self.study, "closer")
        self.assertIsNotNone(services.arm_for(enrollment.user))
        self.study.status = Study.Status.CLOSED
        self.study.save()
        self.assertIsNone(services.arm_for(enrollment.user))
        enrollment.refresh_from_db()
        self.assertEqual(services.state(enrollment), "closed")

    def test_viva_answers_are_logged_and_unknown_kinds_are_not(self):
        from apps.research import analysis, report

        enrollment = enrolled(self.study, "examinee")
        event = services.record_event(enrollment.user_id, "viva", course_id=enrollment.course_id)
        self.assertIsNotNone(event)
        event.full_clean()  # a valid choice, not a free string
        self.assertIn("viva", analysis.EVENT_KINDS)
        self.assertIn("viva", report.EVENT_NAMES)
        with self.assertLogs("studymate.research", level="WARNING"):
            self.assertIsNone(services.record_event(enrollment.user_id, "nonsense", course_id=enrollment.course_id))
        self.assertEqual(enrollment.events.count(), 1)

    def test_withdrawal_deletes_research_data(self):
        enrollment = enrolled(self.study, "leaver")
        services.record_event(enrollment.user_id, "review", course_id=enrollment.course_id)
        self.assertEqual(enrollment.events.count(), 1)
        services.withdraw(enrollment)
        enrollment.refresh_from_db()
        self.assertIsNotNone(enrollment.withdrawn_at)
        self.assertIsNone(enrollment.pre_score)
        self.assertIsNone(enrollment.course)
        self.assertEqual(Assessment.objects.filter(enrollment=enrollment).count(), 0)
        self.assertEqual(StudyEvent.objects.filter(enrollment=enrollment).count(), 0)
        self.assertIsNotNone(enrollment.arm_id, "the arm stays on the withdrawal record")
        self.assertEqual(services.state(enrollment), "withdrawn")
        self.assertIsNone(services.arm_for(enrollment.user))
        with self.assertRaises(services.StudyError):
            services.withdraw(enrollment)

    def test_participant_code_is_a_pseudonym(self):
        enrollment = enrolled(self.study, "pseudo")
        code = services.participant_code(enrollment)
        self.assertRegex(code, r"^P-[0-9a-f]{10}$")
        self.assertNotIn("pseudo", code)
        self.assertEqual(code, services.participant_code(enrollment))


class ExposureLogTests(TestCase):
    def setUp(self):
        self.study = make_study()
        self.enrollment = enrolled(self.study)
        self.user = self.enrollment.user
        self.course = self.enrollment.course

    def kinds(self):
        return sorted(self.enrollment.events.values_list("kind", flat=True))

    def test_repair_session_and_its_quiz(self):
        concept = Concept.objects.get(course=self.course, name="Calvin cycle")
        quiz = Quiz.objects.create(user=self.user, course=self.course, title="Practice")
        for order in range(5):
            question = Question.objects.create(quiz=quiz, text=f"Calvin question {order}?", options=["a", "b"],
                                               correct_index=0, order=order)
            QuestionConcept.objects.create(question=question, concept=concept)
        session = create_repair_session(self.user, concept)
        self.assertTrue(services.is_repair_quiz(session["quiz"]))
        self.assertEqual(self.kinds(), ["repair_started"])
        QuizAttempt.objects.create(quiz=session["quiz"], user=self.user, course=self.course)
        QuizAttempt.objects.create(quiz=quiz, user=self.user, course=self.course)
        self.assertEqual(self.kinds(), ["quiz", "repair_finished", "repair_started"])

    def test_flashcard_review_and_teachback(self):
        deck = FlashcardDeck.objects.create(user=self.user, course=self.course, title="Cards")
        card = Flashcard.objects.create(deck=deck, user=self.user, front="ATP?", back="Energy currency")
        record_review(self.user, card, quality=4)
        concept = Concept.objects.get(course=self.course, name="ATP")
        TeachBackAttempt.objects.create(user=self.user, concept=concept, course=self.course, text="ATP is energy.")
        self.assertEqual(self.kinds(), ["review", "teachback"])

    def test_other_courses_and_other_users_are_not_logged(self):
        other_course = make_course(self.user, code="CHEM 2")
        Quiz.objects.create(user=self.user, course=other_course, title="X")
        QuizAttempt.objects.create(quiz=Quiz.objects.get(course=other_course), user=self.user, course=other_course)
        stranger = make_user("stranger")
        stranger_course = make_course(stranger)
        quiz = Quiz.objects.create(user=stranger, course=stranger_course, title="Y")
        QuizAttempt.objects.create(quiz=quiz, user=stranger, course=stranger_course)
        self.assertEqual(self.kinds(), [])
        self.assertIsNone(services.record_event(None, "quiz", course_id=self.course.pk))
