"""Class mode: who may open a course (apps/courses/access.py) - the security contract."""

from __future__ import annotations

from django.test import TestCase, override_settings

from apps.courses import access
from apps.courses.models import Course, CourseMembership
from apps.learner.tests.factories import make_course, make_user


class _Base(TestCase):
    def setUp(self):
        self.owner = make_user("owner")
        self.member = make_user("member")
        self.stranger = make_user("stranger")
        self.course = make_course(self.owner, code="CSE 401", title="Software engineering")
        self.private = make_course(self.owner, code="CSE 402", title="Not shared")
        self.code = access.share(self.course)
        access.join(self.member, self.code)


class ReadableTests(_Base):
    def test_owner_member_stranger(self):
        self.assertEqual(set(access.readable(self.owner)), {self.course, self.private})
        self.assertEqual(list(access.readable(self.member)), [self.course])
        self.assertEqual(list(access.readable(self.stranger)), [])

    def test_course_for(self):
        pk = str(self.course.pk)
        self.assertEqual(access.course_for(self.member, pk), self.course)
        self.assertIsNone(access.course_for(self.member, pk, edit=True))  # members never edit
        self.assertEqual(access.course_for(self.owner, pk, edit=True), self.course)
        self.assertIsNone(access.course_for(self.stranger, pk))
        self.assertIsNone(access.course_for(self.member, str(self.private.pk)))
        for bad in ("", None, "not-a-uuid", "1"):
            self.assertIsNone(access.course_for(self.member, bad))

    def test_roles(self):
        self.assertEqual(access.role(self.owner, self.course), "owner")
        self.assertEqual(access.role(self.member, self.course), "member")
        self.assertIsNone(access.role(self.stranger, self.course))


class MaterialOwnerTests(_Base):
    def test_only_a_verified_member_reads_the_owners_material(self):
        owner, member, stranger = (str(u.pk) for u in (self.owner, self.member, self.stranger))
        course = str(self.course.pk)
        self.assertEqual(access.material_owner_id(owner, course), owner)
        self.assertEqual(access.material_owner_id(member, course), owner)
        self.assertEqual(access.material_owner_id(stranger, course), stranger)          # no widening
        self.assertEqual(access.material_owner_id(member, str(self.private.pk)), member)  # not shared
        self.assertEqual(access.material_owner_id(member, None), member)                 # all own courses
        self.assertEqual(access.material_owner_id(member, "nonsense"), member)


class SharingTests(_Base):
    def test_codes(self):
        self.assertEqual(len(self.code), access.CODE_LENGTH)
        self.assertTrue(set(self.code) <= set(access.CODE_ALPHABET))
        # Typed loosely: lower case, spaces, a dash.
        other = make_user("other")
        joined = access.join(other, f" {self.code[:4].lower()}-{self.code[4:]} ")
        self.assertEqual(joined, self.course)

    def test_a_new_code_retires_the_old_one_and_keeps_members(self):
        old = self.code
        new = access.share(self.course)
        self.assertNotEqual(old, new)
        with self.assertRaises(access.ClassError) as caught:
            access.join(make_user("late"), old)
        self.assertEqual(caught.exception.code, "not_found")
        self.assertEqual(access.course_for(self.member, str(self.course.pk)), self.course)

    def test_stop_sharing_removes_every_member(self):
        self.assertEqual(access.stop_sharing(self.course), 1)
        self.course.refresh_from_db()
        self.assertIsNone(self.course.join_code)
        self.assertIsNone(access.course_for(self.member, str(self.course.pk)))
        self.assertFalse(CourseMembership.objects.exists())

    def test_a_membership_without_sharing_gives_nothing(self):
        # Defence in depth: even if a membership row survived, no code = no access.
        Course.objects.filter(pk=self.course.pk).update(join_code=None)
        self.assertIsNone(access.course_for(self.member, str(self.course.pk)))
        self.assertEqual(access.material_owner_id(str(self.member.pk), str(self.course.pk)), str(self.member.pk))

    def test_leave_and_remove(self):
        self.assertTrue(access.leave(self.member, self.course))
        self.assertIsNone(access.course_for(self.member, str(self.course.pk)))
        access.join(self.member, self.course.join_code)
        self.assertTrue(access.remove_member(self.course, self.member.pk))
        self.assertIsNone(access.course_for(self.member, str(self.course.pk)))

    def test_join_errors(self):
        for bad in ("", "ABC", "ZZZZZZZZ"):
            with self.assertRaises(access.ClassError) as caught:
                access.join(self.stranger, bad)
            self.assertEqual(caught.exception.status, 404)
        with self.assertRaises(access.ClassError) as caught:
            access.join(self.owner, self.code)
        self.assertEqual(caught.exception.code, "own_course")
        self.assertEqual(access.join(self.member, self.code), self.course)  # twice: fine, one row
        self.assertEqual(CourseMembership.objects.filter(user=self.member).count(), 1)

    @override_settings(CLASS_MAX_MEMBERS=1)
    def test_full(self):
        with self.assertRaises(access.ClassError) as caught:
            access.join(self.stranger, self.code)
        self.assertEqual(caught.exception.code, "class_full")
