"""Deadline reminders, review nudges and weekly digests (frozen, tz-aware time)."""

from __future__ import annotations

from datetime import date, time, timedelta
from unittest import mock

from django.core import mail
from django.test import TestCase, override_settings

from apps.core.models import UsageEvent
from apps.courses.models import Course
from apps.notifications import jobs
from apps.notifications.delivery import deliver_deferred
from apps.notifications.models import Notification, NotificationPreference
from apps.planner.models import Assignment, Deadline, PomodoroSession
from apps.quizzes.models import Flashcard, FlashcardDeck, Quiz, QuizAttempt

from .helpers import make_user, personal_task_model, utc

NOW = utc(2026, 11, 12, 6, 0)  # Thursday, 12:00 in Asia/Dhaka


def keys(user):
    return set(Notification.objects.filter(user=user).values_list("dedupe_key", flat=True))


@override_settings(VAPID_PUBLIC_KEY="", VAPID_PRIVATE_KEY="")
class DeadlineReminderTests(TestCase):
    def setUp(self):
        self.user = make_user()
        NotificationPreference.objects.create(user=self.user, timezone="Asia/Dhaka")
        self.course = Course.objects.create(owner=self.user, code="CSE 101", title="Intro")

    def deadline(self, delta, **extra):
        return Deadline.objects.create(
            user=self.user, course=self.course, title=extra.pop("title", "Midterm"),
            kind="exam", due_at=NOW + delta, **extra
        )

    def test_windows(self):
        soon = self.deadline(timedelta(minutes=50), title="Lab report")
        tomorrow = self.deadline(timedelta(hours=23))
        self.deadline(timedelta(hours=25))  # outside the 24h window
        self.deadline(-timedelta(minutes=5))  # already past
        self.deadline(timedelta(hours=2), completed=True)

        result = jobs.run(NOW, jobs=["deadlines"])

        self.assertEqual(result.created, 2)
        self.assertEqual(keys(self.user), {f"deadline:{soon.pk}:1h", f"deadline:{tomorrow.pk}:24h"})
        note = Notification.objects.get(dedupe_key=f"deadline:{soon.pk}:1h")
        self.assertEqual(note.kind, "deadline")
        self.assertEqual(note.url, "#/planner")
        self.assertIn("Lab report", note.title)
        self.assertIn("50 minutes", note.title)
        self.assertIn("CSE 101", note.body)
        # Due 12:50 local time (UTC+6), not 06:50 UTC.
        self.assertIn("12:50", note.body)
        self.assertEqual(note.expires_at, soon.due_at)

    def test_idempotent_and_both_reminders_over_time(self):
        exam = self.deadline(timedelta(hours=20))
        self.assertEqual(jobs.run(NOW, jobs=["deadlines"]).created, 1)
        self.assertEqual(jobs.run(NOW, jobs=["deadlines"]).created, 0)
        self.assertEqual(jobs.run(NOW + timedelta(minutes=10), jobs=["deadlines"]).created, 0)
        later = exam.due_at - timedelta(minutes=55)
        self.assertEqual(jobs.run(later, jobs=["deadlines"]).created, 1)
        self.assertEqual(keys(self.user), {f"deadline:{exam.pk}:24h", f"deadline:{exam.pk}:1h"})
        self.assertEqual(len(mail.outbox), 2)

    def test_assignments_not_submitted_or_graded(self):
        todo = Assignment.objects.create(user=self.user, course=self.course, title="Essay", due_at=NOW + timedelta(hours=5))
        Assignment.objects.create(user=self.user, course=self.course, title="Done", status="submitted", due_at=NOW + timedelta(hours=5))
        Assignment.objects.create(user=self.user, course=self.course, title="Graded", status="graded", due_at=NOW + timedelta(hours=5))
        Assignment.objects.create(user=self.user, course=self.course, title="Undated")
        jobs.run(NOW, jobs=["deadlines"])
        self.assertEqual(keys(self.user), {f"assignment:{todo.pk}:24h"})

    def test_personal_tasks_when_available(self):
        PersonalTask = personal_task_model()
        if PersonalTask is None:
            self.skipTest("apps.planner.models.PersonalTask is not available")
        task = PersonalTask.objects.create(user=self.user, title="Buy notebook", due_at=NOW + timedelta(minutes=30))
        PersonalTask.objects.create(user=self.user, title="Old", status="done", due_at=NOW + timedelta(minutes=30))
        jobs.run(NOW, jobs=["deadlines"])
        self.assertEqual(keys(self.user), {f"task:{task.pk}:1h"})

    def test_email_per_preferences_and_verification(self):
        self.deadline(timedelta(hours=3))
        jobs.run(NOW, jobs=["deadlines"])
        self.assertEqual(len(mail.outbox), 1)
        message = mail.outbox[0]
        self.assertEqual(message.to, [self.user.email])
        self.assertIn("Midterm", message.subject)
        self.assertIn("List-Unsubscribe", message.extra_headers)
        note = Notification.objects.get(user=self.user)
        self.assertEqual(note.email_status, "sent")
        self.assertEqual(note.push_status, "skipped")  # no VAPID keys, no devices

        other = make_user("ben", verified=False)
        Deadline.objects.create(user=other, title="Quiz", due_at=NOW + timedelta(hours=3))
        jobs.run(NOW, jobs=["deadlines"])
        self.assertEqual(Notification.objects.get(user=other).email_status, "skipped")
        self.assertEqual(len(mail.outbox), 1)

    def test_email_preference_off(self):
        NotificationPreference.objects.filter(user=self.user).update(
            email_deadline_reminders=False, push_deadline_reminders=False
        )
        self.deadline(timedelta(hours=3))
        jobs.run(NOW, jobs=["deadlines"])
        note = Notification.objects.get(user=self.user)
        self.assertEqual((note.email_status, note.push_status), ("none", "none"))
        self.assertEqual(mail.outbox, [])

    def test_in_app_off_arrives_read(self):
        NotificationPreference.objects.filter(user=self.user).update(in_app=False)
        self.deadline(timedelta(hours=3))
        jobs.run(NOW, jobs=["deadlines"])
        self.assertIsNotNone(Notification.objects.get(user=self.user).read_at)

    def test_quiet_hours_defer_email_but_not_in_app(self):
        # 22:00-07:00 local; NOW + 13h = 01:00 local on the 13th.
        NotificationPreference.objects.filter(user=self.user).update(
            quiet_hours_start=time(22, 0), quiet_hours_end=time(7, 0)
        )
        night = NOW + timedelta(hours=13)
        exam = self.deadline(timedelta(hours=20))
        jobs.run(night, jobs=["deadlines"])
        note = Notification.objects.get(user=self.user)
        self.assertIsNone(note.read_at)
        self.assertEqual(note.email_status, "pending")
        self.assertEqual(note.deliver_after, utc(2026, 11, 13, 1, 0))  # 07:00 local
        self.assertEqual(mail.outbox, [])

        self.assertEqual(deliver_deferred(utc(2026, 11, 13, 0, 50)), 0)
        self.assertEqual(mail.outbox, [])
        self.assertEqual(deliver_deferred(utc(2026, 11, 13, 1, 0)), 1)
        self.assertEqual(len(mail.outbox), 1)
        note.refresh_from_db()
        self.assertEqual(note.email_status, "sent")
        self.assertEqual(deliver_deferred(utc(2026, 11, 13, 1, 10)), 0)
        self.assertEqual(len(mail.outbox), 1)
        self.assertGreater(exam.due_at, utc(2026, 11, 13, 1, 0))

    def test_deferred_delivery_is_dropped_once_expired(self):
        NotificationPreference.objects.filter(user=self.user).update(
            quiet_hours_start=time(0, 0), quiet_hours_end=time(23, 0)
        )
        self.deadline(timedelta(minutes=30))
        jobs.run(NOW, jobs=["deadlines"])
        deliver_deferred(NOW + timedelta(hours=12))
        note = Notification.objects.get(user=self.user)
        self.assertEqual(note.email_status, "skipped")
        self.assertEqual(mail.outbox, [])

    def test_inactive_users_are_ignored(self):
        self.user.is_active = False
        self.user.save(update_fields=["is_active"])
        self.deadline(timedelta(hours=3))
        self.assertEqual(jobs.run(NOW, jobs=["deadlines"]).created, 0)

    def test_dry_run_writes_nothing(self):
        self.deadline(timedelta(hours=3))
        result = jobs.run(NOW, jobs=["deadlines"], dry_run=True)
        self.assertEqual(len(result.planned), 1)
        self.assertEqual(result.created, 0)
        self.assertFalse(Notification.objects.exists())
        self.assertEqual(mail.outbox, [])


@override_settings(VAPID_PUBLIC_KEY="", VAPID_PRIVATE_KEY="", NOTIFICATIONS_REVIEW_HOUR=8)
class ReviewNudgeTests(TestCase):
    def setUp(self):
        self.user = make_user()
        self.pref = NotificationPreference.objects.create(user=self.user, timezone="Asia/Dhaka")
        course = Course.objects.create(owner=self.user, code="BIO", title="Bio")
        deck = FlashcardDeck.objects.create(user=self.user, course=course, title="Cells")
        for i in range(3):
            Flashcard.objects.create(deck=deck, user=self.user, front=f"f{i}", back="b", next_review_at=utc(2026, 11, 11))
        Flashcard.objects.create(deck=deck, user=self.user, front="later", back="b", next_review_at=utc(2026, 12, 1))

    def test_sent_around_8_local(self):
        self.assertEqual(jobs.run(utc(2026, 11, 12, 1, 30), jobs=["review"]).created, 0)  # 07:30 local
        self.assertEqual(jobs.run(utc(2026, 11, 12, 2, 5), jobs=["review"]).created, 1)  # 08:05 local
        note = Notification.objects.get(user=self.user)
        self.assertEqual(note.dedupe_key, "review:2026-11-12")
        self.assertEqual(note.kind, "review")
        self.assertEqual(note.url, "#/review")
        self.assertIn("3 cards", note.title)
        self.assertEqual(note.email_status, "none")  # a nudge is never emailed
        self.assertEqual(note.expires_at, utc(2026, 11, 12, 18, 0))  # local midnight
        # Once a day.
        self.assertEqual(jobs.run(utc(2026, 11, 12, 3, 5), jobs=["review"]).created, 0)
        self.assertEqual(jobs.run(utc(2026, 11, 13, 2, 5), jobs=["review"]).created, 1)

    def test_not_after_the_window(self):
        self.assertEqual(jobs.run(utc(2026, 11, 12, 9, 0), jobs=["review"]).created, 0)  # 15:00

    def test_nothing_due_or_turned_off(self):
        Flashcard.objects.filter(user=self.user).update(next_review_at=utc(2026, 12, 1))
        self.assertEqual(jobs.run(utc(2026, 11, 12, 2, 5), jobs=["review"]).created, 0)
        Flashcard.objects.filter(user=self.user).update(next_review_at=utc(2026, 11, 1))
        NotificationPreference.objects.filter(pk=self.pref.pk).update(daily_review_nudge=False)
        self.assertEqual(jobs.run(utc(2026, 11, 12, 2, 5), jobs=["review"]).created, 0)


@override_settings(
    VAPID_PUBLIC_KEY="", VAPID_PRIVATE_KEY="", NOTIFICATIONS_WEEKLY_WEEKDAY=6, NOTIFICATIONS_WEEKLY_HOUR=18,
    SITE_URL="https://studymate.example",
)
class WeeklyDigestTests(TestCase):
    SUNDAY_EVENING = utc(2026, 11, 15, 12, 30)  # Sunday 18:30 in Asia/Dhaka

    def setUp(self):
        self.user = make_user(full_name="Ana Silva")
        self.user.streak_days = 4
        self.user.last_active_date = date(2026, 11, 15)
        self.user.save(update_fields=["streak_days", "last_active_date"])
        NotificationPreference.objects.create(user=self.user, timezone="Asia/Dhaka")
        course = Course.objects.create(owner=self.user, code="CSE 101", title="Intro")
        quiz = Quiz.objects.create(user=self.user, course=course, title="Q")
        with mock.patch("django.utils.timezone.now", return_value=utc(2026, 11, 13, 10, 0)):
            QuizAttempt.objects.create(quiz=quiz, user=self.user, course=course, percentage=80, time_taken_seconds=600)
            QuizAttempt.objects.create(quiz=quiz, user=self.user, course=course, percentage=60, time_taken_seconds=1200)
            for _ in range(3):
                UsageEvent.objects.create(user=self.user, event_type=UsageEvent.EventType.FLASHCARD_REVIEWED)
            PomodoroSession.objects.create(user=self.user, duration_minutes=25, completed=True)
        with mock.patch("django.utils.timezone.now", return_value=utc(2026, 10, 1)):
            QuizAttempt.objects.create(quiz=quiz, user=self.user, course=course, percentage=10, time_taken_seconds=60)
        Deadline.objects.create(user=self.user, course=course, title="Final exam", due_at=utc(2026, 11, 17, 4, 0))
        Deadline.objects.create(user=self.user, course=course, title="Far away", due_at=utc(2026, 12, 30))

    def test_digest_content_and_email(self):
        result = jobs.run(self.SUNDAY_EVENING, jobs=["weekly"])
        self.assertEqual(result.created, 1)
        note = Notification.objects.get(user=self.user)
        self.assertEqual(note.dedupe_key, "weekly:2026-W46")
        self.assertEqual(note.kind, "weekly")
        stats = note.data
        self.assertEqual(stats["quizzes_taken"], 2)
        self.assertEqual(stats["average_score"], 70)
        self.assertEqual(stats["study_minutes"], 55)  # 30 min of quizzes + one pomodoro
        self.assertEqual(stats["cards_reviewed"], 3)
        self.assertEqual(stats["streak_days"], 4)
        self.assertEqual([u["title"] for u in stats["upcoming"]], ["Final exam"])
        self.assertIn("Tue 17 Nov, 10:00", stats["upcoming"][0]["due_local"])

        self.assertEqual(len(mail.outbox), 1)
        message = mail.outbox[0]
        html = message.alternatives[0][0]
        for text in (message.body, html):
            self.assertIn("70%", text)
            self.assertIn("55 min", text)
            self.assertIn("Final exam", text)
            self.assertIn("https://studymate.example/#/unsubscribe/", text)
        self.assertIn("Ana", message.body)
        self.assertTrue(message.extra_headers["List-Unsubscribe"].startswith(
            "<https://studymate.example/api/notifications/unsubscribe/?token="
        ))
        self.assertEqual(message.extra_headers["List-Unsubscribe-Post"], "List-Unsubscribe=One-Click")
        self.assertEqual(jobs.run(self.SUNDAY_EVENING + timedelta(hours=1), jobs=["weekly"]).created, 0)

    def test_only_on_sunday_evening(self):
        self.assertEqual(jobs.run(utc(2026, 11, 15, 11, 0), jobs=["weekly"]).created, 0)  # 17:00
        self.assertEqual(jobs.run(utc(2026, 11, 14, 13, 0), jobs=["weekly"]).created, 0)  # Saturday

    def test_opted_out(self):
        NotificationPreference.objects.filter(user=self.user).update(weekly_progress_email=False)
        self.assertEqual(jobs.run(self.SUNDAY_EVENING, jobs=["weekly"]).created, 0)


@override_settings(VAPID_PUBLIC_KEY="", VAPID_PRIVATE_KEY="", NOTIFICATIONS_RETENTION_DAYS=30)
class DeferredAndRetentionTests(TestCase):
    def setUp(self):
        self.user = make_user()
        self.pref = NotificationPreference.objects.create(
            user=self.user, timezone="UTC", quiet_hours_start=time(22, 0), quiet_hours_end=time(7, 0)
        )

    def test_deferred_email_respects_a_later_opt_out(self):
        Deadline.objects.create(user=self.user, title="Exam", due_at=utc(2026, 11, 13, 12, 0))
        jobs.run(utc(2026, 11, 12, 23, 0), jobs=["deadlines"])
        NotificationPreference.objects.filter(pk=self.pref.pk).update(email_deadline_reminders=False)
        self.assertEqual(deliver_deferred(utc(2026, 11, 13, 7, 0)), 1)
        self.assertEqual(Notification.objects.get().email_status, "skipped")
        self.assertEqual(mail.outbox, [])

    def test_deferred_again_when_quiet_hours_moved(self):
        Deadline.objects.create(user=self.user, title="Exam", due_at=utc(2026, 11, 13, 20, 0))
        jobs.run(utc(2026, 11, 12, 23, 0), jobs=["deadlines"])
        NotificationPreference.objects.filter(pk=self.pref.pk).update(quiet_hours_end=time(9, 0))
        deliver_deferred(utc(2026, 11, 13, 7, 0))
        note = Notification.objects.get()
        self.assertEqual((note.email_status, note.deliver_after), ("pending", utc(2026, 11, 13, 9, 0)))
        deliver_deferred(utc(2026, 11, 13, 9, 0))
        self.assertEqual(len(mail.outbox), 1)

    def test_prune_deletes_old_read_notifications_only(self):
        from apps.notifications.delivery import prune

        with mock.patch("django.utils.timezone.now", return_value=utc(2026, 9, 1)):
            Notification.objects.create(user=self.user, title="old read", dedupe_key="a", read_at=utc(2026, 9, 2))
            Notification.objects.create(user=self.user, title="old unread", dedupe_key="b")
        Notification.objects.create(user=self.user, title="new read", dedupe_key="c", read_at=utc(2026, 11, 12))
        self.assertEqual(prune(utc(2026, 11, 12)), 1)
        self.assertEqual(
            set(Notification.objects.values_list("title", flat=True)), {"old unread", "new read"}
        )
