"""Profile pictures are private uploads; they are served through an authenticated view.

They used to be saved in the private upload root, whose ``/private-uploads/``
URLs are deliberately never served (course material lives there), so every
avatar was a broken image. They were also stored at full size (3.3 MB).
"""

from __future__ import annotations

import io

from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image

from apps.api.tests import APITestCase


def _png(width=1200, height=800) -> SimpleUploadedFile:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), (200, 80, 20)).save(buffer, format="PNG")
    return SimpleUploadedFile("me.png", buffer.getvalue(), content_type="image/png")


class AvatarTests(APITestCase):
    def upload(self):
        response = self.client.patch("/api/auth/profile/", {"avatar": _png()}, format="multipart")
        self.assertEqual(response.status_code, 200, response.data)
        return response.data["avatar"]

    def test_the_profile_points_at_a_url_that_serves_the_picture(self):
        url = self.upload()
        self.assertTrue(url.startswith(f"/api/auth/avatar/{self.user.pk}/"), url)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response["Content-Type"].startswith("image/"))
        self.assertIn("private", response["Cache-Control"])
        image = Image.open(io.BytesIO(b"".join(response.streaming_content)))
        self.assertLessEqual(max(image.size), 256)  # stored small, not the 1200 px upload

    def test_a_new_picture_gets_a_new_url(self):
        first = self.upload()
        second = self.upload()
        self.assertNotEqual(first, second)  # browsers do not keep showing the old one

    def test_another_student_cannot_fetch_it(self):
        url = self.upload()
        self.client.force_authenticate(self.other)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.client.force_authenticate(None)
        self.assertIn(self.client.get(url).status_code, (401, 403))

    def test_no_picture_means_no_url(self):
        response = self.client.get("/api/auth/profile/")
        self.assertIsNone(response.data["avatar"])
        self.assertEqual(self.client.get(f"/api/auth/avatar/{self.user.pk}/").status_code, 404)

    def test_a_file_that_is_not_an_image_is_rejected(self):
        bogus = SimpleUploadedFile("me.png", b"not an image", content_type="image/png")
        response = self.client.patch("/api/auth/profile/", {"avatar": bogus}, format="multipart")
        self.assertEqual(response.status_code, 400)
