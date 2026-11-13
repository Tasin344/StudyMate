"""Names other students see in study groups and on share links.

Accounts store the name people sign up with in ``full_name``; Django's
``first_name`` is never filled by the app.  Groups and share previews
showed "first name, else username / 'A classmate'" from ``first_name``
only, so every real account appeared under its username (or anonymously)
however it had set its name.  Only the first word of the name is shown -
never the surname or the email.
"""

from __future__ import annotations

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from apps.courses.models import Course
from apps.quizzes.groups import display_name
from apps.quizzes.models import Flashcard, FlashcardDeck
from apps.quizzes.sharing import owner_first_name

User = get_user_model()


class DisplayNameTests(TestCase):
    def test_first_word_of_the_full_name_when_first_name_is_empty(self):
        user = User.objects.create_user("tasin", "tasin@example.com", "pw-12345678", full_name="Tasin Ahmed")
        self.assertEqual(display_name(user), "Tasin")
        self.assertEqual(owner_first_name(user), "Tasin")

    def test_first_name_wins_and_fallbacks_are_unchanged(self):
        named = User.objects.create_user("gina", "gina@example.com", "pw-12345678", first_name="Gina", full_name="Regina Lane")
        self.assertEqual((display_name(named), owner_first_name(named)), ("Gina", "Gina"))
        anonymous = User.objects.create_user("no_name", "no-name@example.com", "pw-12345678")
        self.assertEqual((display_name(anonymous), owner_first_name(anonymous)), ("no_name", "A classmate"))

    def test_groups_and_share_previews_show_the_first_name_only(self):
        client = APIClient()
        owner = User.objects.create_user("tasin", "tasin@example.com", "pw-12345678", full_name="Tasin Ahmed")
        client.force_authenticate(owner)
        group = client.post("/api/groups/", {"name": "Physics crew"}, format="json").json()
        members = client.get(f"/api/groups/{group['id']}/").json()["members"]
        self.assertEqual([m["name"] for m in members], ["Tasin"])

        course = Course.objects.create(owner=owner, code="PHY1", title="Physics")
        deck = FlashcardDeck.objects.create(user=owner, course=course, title="Forces")
        Flashcard.objects.create(deck=deck, user=owner, front="F = ?", back="m a")
        token = client.post("/api/shares/", {"kind": "deck", "id": str(deck.id)}, format="json").json()["token"]
        client.force_authenticate(None)
        preview = client.get(f"/api/shares/{token}/").json()
        self.assertEqual(preview["owner_name"], "Tasin")
        self.assertNotIn("Ahmed", str(preview))
        self.assertNotIn("tasin@example.com", str(preview))
