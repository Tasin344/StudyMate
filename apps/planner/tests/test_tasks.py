"""Personal tasks API: CRUD, ownership, reorder and the localStorage import."""
from __future__ import annotations

from unittest import mock

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.planner.models import PersonalTask

from .helpers import client_for, make_course, make_user


class PersonalTaskCrudTests(TestCase):
    def setUp(self):
        self.user = make_user("alice")
        self.other = make_user("bob")
        self.client = client_for(self.user)

    def test_requires_authentication(self):
        res = APIClient().get("/api/tasks/")
        self.assertIn(res.status_code, (401, 403))

    def test_create_appends_to_the_end_of_its_column(self):
        first = self.client.post("/api/tasks/", {"title": "Read chapter 1"}).json()
        second = self.client.post("/api/tasks/", {"title": "Read chapter 2"}).json()
        doing = self.client.post("/api/tasks/", {"title": "Lab", "status": "in_progress"}).json()
        self.assertEqual(first["status"], "todo")
        self.assertLess(first["position"], second["position"])
        self.assertEqual(doing["position"], 0)
        self.assertEqual(PersonalTask.objects.get(id=first["id"]).user, self.user)

    def test_list_is_own_tasks_ordered_by_status_then_position(self):
        PersonalTask.objects.create(user=self.user, title="b", status="todo", position=2)
        PersonalTask.objects.create(user=self.user, title="a", status="todo", position=1)
        PersonalTask.objects.create(user=self.user, title="c", status="done", position=0)
        PersonalTask.objects.create(user=self.other, title="not mine", status="todo", position=0)
        res = self.client.get("/api/tasks/")
        self.assertEqual(res.status_code, 200)
        titles = [t["title"] for t in res.json()["results"]]
        self.assertEqual(titles, ["c", "a", "b"])

    def test_other_users_tasks_are_404(self):
        theirs = PersonalTask.objects.create(user=self.other, title="secret")
        url = f"/api/tasks/{theirs.id}/"
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.patch(url, {"title": "pwned"}).status_code, 404)
        self.assertEqual(self.client.delete(url).status_code, 404)
        theirs.refresh_from_db()
        self.assertEqual(theirs.title, "secret")

    def test_course_must_belong_to_the_user(self):
        mine = make_course(self.user, "MINE-1")
        theirs = make_course(self.other, "THEIRS-1")
        ok = self.client.post("/api/tasks/", {"title": "x", "course": str(mine.id)})
        self.assertEqual(ok.status_code, 201)
        self.assertEqual(ok.json()["course_code"], "MINE-1")
        bad = self.client.post("/api/tasks/", {"title": "x", "course": str(theirs.id)})
        self.assertEqual(bad.status_code, 400)

    def test_title_is_validated(self):
        self.assertEqual(self.client.post("/api/tasks/", {"title": "   "}).status_code, 400)
        self.assertEqual(self.client.post("/api/tasks/", {"title": "x" * 201}).status_code, 400)
        self.assertEqual(self.client.post("/api/tasks/", {"title": "x", "status": "graded"}).status_code, 400)

    def test_done_sets_completed_at_and_reopening_clears_it(self):
        task = PersonalTask.objects.create(user=self.user, title="t")
        res = self.client.patch(f"/api/tasks/{task.id}/", {"status": "done"})
        self.assertEqual(res.status_code, 200)
        self.assertIsNotNone(res.json()["completed_at"])
        res = self.client.patch(f"/api/tasks/{task.id}/", {"status": "todo"})
        self.assertIsNone(res.json()["completed_at"])

    def test_moving_to_another_column_appends_to_its_end(self):
        PersonalTask.objects.create(user=self.user, title="d1", status="done", position=0)
        PersonalTask.objects.create(user=self.user, title="d2", status="done", position=1)
        task = PersonalTask.objects.create(user=self.user, title="t", status="todo", position=0)
        res = self.client.patch(f"/api/tasks/{task.id}/", {"status": "done"})
        self.assertEqual(res.json()["position"], 2)

    def test_due_date_round_trips_and_can_be_cleared(self):
        task = PersonalTask.objects.create(user=self.user, title="t")
        res = self.client.patch(f"/api/tasks/{task.id}/", {"due_at": "2026-12-01T10:00:00Z"})
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.json()["due_at"].startswith("2026-12-01"))
        res = self.client.patch(f"/api/tasks/{task.id}/", {"due_at": None}, format="json")
        self.assertIsNone(res.json()["due_at"])

    def test_delete(self):
        task = PersonalTask.objects.create(user=self.user, title="t")
        self.assertEqual(self.client.delete(f"/api/tasks/{task.id}/").status_code, 204)
        self.assertFalse(PersonalTask.objects.filter(id=task.id).exists())


class PersonalTaskReorderTests(TestCase):
    def setUp(self):
        self.user = make_user("alice")
        self.other = make_user("bob")
        self.client = client_for(self.user)
        self.a = PersonalTask.objects.create(user=self.user, title="a", status="todo", position=0)
        self.b = PersonalTask.objects.create(user=self.user, title="b", status="todo", position=1)
        self.c = PersonalTask.objects.create(user=self.user, title="c", status="todo", position=2)

    def test_reorder_updates_positions_and_statuses(self):
        res = self.client.post("/api/tasks/reorder/", {"items": [
            {"id": str(self.c.id), "status": "todo", "position": 0},
            {"id": str(self.a.id), "status": "todo", "position": 1},
            {"id": str(self.b.id), "status": "done", "position": 0},
        ]}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        self.c.refresh_from_db(); self.a.refresh_from_db(); self.b.refresh_from_db()
        self.assertEqual((self.c.position, self.a.position), (0, 1))
        self.assertEqual((self.b.status, self.b.position), ("done", 0))
        self.assertIsNotNone(self.b.completed_at)
        self.assertEqual([t["title"] for t in res.json()["results"]], ["b", "c", "a"])

    def test_reorder_with_a_foreign_task_changes_nothing(self):
        theirs = PersonalTask.objects.create(user=self.other, title="x", status="todo", position=5)
        res = self.client.post("/api/tasks/reorder/", {"items": [
            {"id": str(self.a.id), "status": "todo", "position": 9},
            {"id": str(theirs.id), "status": "done", "position": 0},
        ]}, format="json")
        self.assertEqual(res.status_code, 400)
        self.a.refresh_from_db(); theirs.refresh_from_db()
        self.assertEqual(self.a.position, 0)
        self.assertEqual((theirs.status, theirs.position), ("todo", 5))

    def test_reorder_rejects_duplicates_and_bad_values(self):
        dup = self.client.post("/api/tasks/reorder/", {"items": [
            {"id": str(self.a.id), "status": "todo", "position": 0},
            {"id": str(self.a.id), "status": "todo", "position": 1},
        ]}, format="json")
        self.assertEqual(dup.status_code, 400)
        bad = self.client.post("/api/tasks/reorder/", {"items": [{"id": str(self.a.id), "status": "nope", "position": 0}]}, format="json")
        self.assertEqual(bad.status_code, 400)
        neg = self.client.post("/api/tasks/reorder/", {"items": [{"id": str(self.a.id), "status": "todo", "position": -1}]}, format="json")
        self.assertEqual(neg.status_code, 400)
        empty = self.client.post("/api/tasks/reorder/", {"items": []}, format="json")
        self.assertEqual(empty.status_code, 400)

    def test_reorder_is_one_transaction(self):
        """A failure half-way through leaves every row untouched."""
        calls = {"n": 0}
        original = PersonalTask.save

        def flaky_save(task, *args, **kwargs):
            calls["n"] += 1
            if calls["n"] == 2:
                raise RuntimeError("database went away")
            return original(task, *args, **kwargs)

        client = client_for(self.user)
        client.raise_request_exception = False
        with mock.patch.object(PersonalTask, "save", flaky_save):
            res = client.post("/api/tasks/reorder/", {"items": [
                {"id": str(self.a.id), "status": "done", "position": 3},
                {"id": str(self.b.id), "status": "done", "position": 4},
            ]}, format="json")
        self.assertEqual(res.status_code, 500)
        self.a.refresh_from_db()
        self.assertEqual((self.a.status, self.a.position), ("todo", 0))


class PersonalTaskBulkImportTests(TestCase):
    def setUp(self):
        self.user = make_user("alice")
        self.client = client_for(self.user)

    def payload(self):
        return {"tasks": [
            {"title": "Buy notebook", "status": "todo", "client_ref": "1700000000001"},
            {"title": "Revise ch. 3", "status": "in_progress", "client_ref": "1700000000002"},
            {"title": "Old thing", "status": "done", "client_ref": "1700000000003"},
        ]}

    def test_bulk_creates_tasks_in_order(self):
        res = self.client.post("/api/tasks/bulk/", self.payload(), format="json")
        self.assertEqual(res.status_code, 201, res.content)
        self.assertEqual(res.json()["created"], 3)
        tasks = list(PersonalTask.objects.filter(user=self.user).order_by("status", "position"))
        self.assertEqual([t.title for t in tasks], ["Old thing", "Revise ch. 3", "Buy notebook"])
        self.assertIsNotNone(tasks[0].completed_at)

    def test_bulk_is_idempotent_when_retried(self):
        self.client.post("/api/tasks/bulk/", self.payload(), format="json")
        res = self.client.post("/api/tasks/bulk/", self.payload(), format="json")
        self.assertEqual(res.status_code, 201)
        self.assertEqual(res.json()["created"], 0)
        self.assertEqual(res.json()["skipped"], 3)
        self.assertEqual(PersonalTask.objects.filter(user=self.user).count(), 3)

    def test_concurrent_duplicate_import_is_a_conflict_not_a_500(self):
        """Two tabs importing at once: the loser gets 409 and nothing half-done."""
        self.client.post("/api/tasks/bulk/", self.payload(), format="json")
        payload = self.payload()
        payload["tasks"].insert(0, {"title": "new one", "status": "todo", "client_ref": "fresh"})
        # Simulate the race: the duplicate check sees nothing (the other
        # request has not committed yet) but the insert then collides.
        with mock.patch("apps.api.views_planner.imported_refs", return_value=set()):
            res = self.client.post("/api/tasks/bulk/", payload, format="json")
        self.assertEqual(res.status_code, 409)
        self.assertFalse(PersonalTask.objects.filter(client_ref="fresh").exists())

    def test_client_refs_are_per_user(self):
        other = make_user("bob")
        client_for(other).post("/api/tasks/bulk/", self.payload(), format="json")
        res = self.client.post("/api/tasks/bulk/", self.payload(), format="json")
        self.assertEqual(res.json()["created"], 3)

    def test_bulk_validates_the_batch(self):
        too_many = {"tasks": [{"title": f"t{i}", "status": "todo"} for i in range(201)]}
        self.assertEqual(self.client.post("/api/tasks/bulk/", too_many, format="json").status_code, 400)
        bad = {"tasks": [{"title": "", "status": "todo"}]}
        self.assertEqual(self.client.post("/api/tasks/bulk/", bad, format="json").status_code, 400)
        self.assertEqual(PersonalTask.objects.count(), 0)


class PersonalTaskModelTests(TestCase):
    def test_completed_at_follows_status(self):
        user = make_user()
        task = PersonalTask.objects.create(user=user, title="t", status="done")
        self.assertIsNotNone(task.completed_at)
        stamp = task.completed_at
        task.title = "renamed"
        task.save()
        self.assertEqual(task.completed_at, stamp)
        task.status = "todo"
        task.save()
        self.assertIsNone(task.completed_at)
        self.assertLessEqual(stamp, timezone.now())
