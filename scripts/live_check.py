"""End-to-end check against a running StudyMate server.

Start the server first::

    python manage.py runserver 8000

then run::

    python scripts/live_check.py
    python scripts/live_check.py --base-url http://127.0.0.1:8000

The script registers two throw-away students, walks the whole journey
(register, course, upload, ask, generate, dashboard, notes) and then checks
that the second student cannot see any of the first student's data.  It uses
nothing but the standard library and ``requests``, which is already a project
dependency, and it cleans up the course and the two accounts it created.

Every check prints PASS or FAIL; the exit code is 0 only when all of them
pass.
"""

from __future__ import annotations

import argparse
import sys
import time
import uuid

import requests

DEFAULT_BASE_URL = "http://127.0.0.1:8000"
PASSWORD = "LiveCheck123!pass"

SAMPLE_TEXT = """Bayes' theorem relates the probability of an event to the
probabilities of the conditions under which it occurs.  The formula is
P(A|B) = P(B|A) * P(A) / P(B), where P(A|B) is the posterior probability of
A given B, P(A) is the prior probability and P(B) is the evidence.

In medical diagnosis, Bayes' theorem is used to work out how likely a
disease is once a test result is known.  A test with a high false-positive
rate can still make a disease unlikely when the result is negative.

Bayes' theorem is also the foundation of naive Bayes classification, which
applies the formula independently to every feature of a training example.
"""


class LiveCheck:
    """Runs the checks and records the outcome of each one."""

    def __init__(self, base_url: str, timeout: int = 120) -> None:
        self.base = base_url.rstrip("/")
        self.timeout = timeout
        self.results: list[tuple[str, bool, str]] = []

    # -- plumbing --------------------------------------------------------
    def url(self, path: str) -> str:
        return f"{self.base}{path}"

    def record(self, name: str, ok: bool, detail: str = "") -> bool:
        self.results.append((name, bool(ok), detail))
        marker = "PASS" if ok else "FAIL"
        line = f"  [{marker}] {name}"
        if detail:
            line += f"\n         {detail}"
        print(line)
        return bool(ok)

    def check(self, name: str, condition: bool, detail: str = "") -> bool:
        return self.record(name, condition, detail)

    @staticmethod
    def items(payload) -> list:
        """Return the list of records in a response body.

        A list endpoint answers either with a bare JSON list or with the
        paginated envelope ``{"count": ..., "results": [...]}``, depending on
        whether the view paginates.  Both shapes are handled here so the
        checks do not have to care which one a given endpoint uses.
        """
        if isinstance(payload, list):
            return payload
        if isinstance(payload, dict):
            results = payload.get("results")
            if isinstance(results, list):
                return results
        return []

    def request(
        self,
        method: str,
        path: str,
        token: str | None = None,
        json_body: dict | None = None,
        files: dict | None = None,
        data: dict | None = None,
    ):
        """Return ``(status_code, payload)``; ``(None, error)`` on a failure."""
        headers = {}
        if token:
            headers["Authorization"] = f"Token {token}"
        try:
            response = requests.request(
                method,
                self.url(path),
                headers=headers,
                json=json_body,
                files=files,
                data=data,
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            return None, {"_error": str(exc)}
        try:
            payload = response.json()
        except ValueError:
            payload = {"_raw": response.text[:400]}
        return response.status_code, payload

    # -- the journey -----------------------------------------------------
    def run(self) -> bool:
        print(f"StudyMate live check against {self.base}")
        print()

        # -- the server is up ------------------------------------------
        status, payload = self.request("GET", "/health/")
        if status is None:
            print(f"  [FAIL] the server is not reachable: {payload.get('_error')}")
            print("         start it with: python manage.py runserver 8000")
            return False
        self.check(
            "the health endpoint reports a healthy server and database",
            status == 200 and payload.get("status") == "ok" and payload.get("database") == "ok",
            f"status={status} payload={payload}",
        )

        # -- authentication is required --------------------------------
        status, payload = self.request("GET", "/api/courses/")
        self.check(
            "an unauthenticated request to a protected endpoint is rejected",
            status in (401, 403),
            f"status={status}",
        )

        # -- registration ------------------------------------------------
        suffix = uuid.uuid4().hex[:8]
        student_a = f"livecheck-a-{suffix}"
        student_b = f"livecheck-b-{suffix}"

        token_a = self._register(student_a, "Alice Livecheck", f"{student_a}@example.com")
        token_b = self._register(student_b, "Bob Livecheck", f"{student_b}@example.com")
        if not token_a or not token_b:
            return self.summarise()

        status, payload = self.request(
            "POST",
            "/api/auth/login/",
            json_body={"username": student_a, "password": PASSWORD},
        )
        self.check(
            "the student can sign in with their username",
            status == 200 and payload.get("token"),
            f"status={status}",
        )

        status, payload = self.request(
            "POST",
            "/api/auth/login/",
            json_body={"username": student_a, "password": "wrong-password"},
        )
        self.check(
            "a wrong password is rejected",
            status == 401,
            f"status={status}",
        )

        status, payload = self.request("GET", "/api/auth/profile/", token=token_a)
        self.check(
            "the profile endpoint returns the signed-in student",
            status == 200 and payload.get("username") == student_a,
            f"status={status}",
        )

        # -- a course ----------------------------------------------------
        status, payload = self.request(
            "POST",
            "/api/courses/",
            token=token_a,
            json_body={
                "code": f"LC{suffix[:6].upper()}",
                "title": "Live check course",
                "description": "Created by scripts/live_check.py",
            },
        )
        if not self.check(
            "the student can create a course",
            status == 201 and payload.get("id"),
            f"status={status} payload={payload}",
        ):
            return self.summarise()
        course_id = payload["id"]

        status, payload = self.request("GET", "/api/courses/", token=token_a)
        courses = self.items(payload)
        self.check(
            "the course appears in the owner's course list",
            status == 200 and any(c.get("id") == course_id for c in courses),
            f"status={status} count={len(courses)}",
        )

        # -- isolation ---------------------------------------------------
        status, payload = self.request("GET", "/api/courses/", token=token_b)
        courses_b = self.items(payload)
        self.check(
            "another student does not see the course in their list",
            status == 200 and not any(c.get("id") == course_id for c in courses_b),
            f"status={status} count={len(courses_b)}",
        )

        status, payload = self.request("GET", f"/api/courses/{course_id}/", token=token_b)
        self.check(
            "another student cannot open the course by id",
            status == 404,
            f"status={status}",
        )

        status, payload = self.request(
            "PATCH",
            f"/api/courses/{course_id}/",
            token=token_b,
            json_body={"title": "Hijacked"},
        )
        self.check(
            "another student cannot modify the course",
            status in (403, 404),
            f"status={status}",
        )

        # -- upload ------------------------------------------------------
        status, payload = self.request(
            "POST",
            "/api/documents/upload/",
            token=token_a,
            data={"course": course_id, "title": "Bayes theorem notes"},
            files={"file": ("bayes.txt", SAMPLE_TEXT.encode("utf-8"), "text/plain")},
        )
        if not self.check(
            "the student can upload a document",
            status == 201 and payload.get("id"),
            f"status={status} payload={payload}",
        ):
            return self.summarise()
        document_id = payload["id"]

        status, payload = self.request(
            "POST",
            "/api/documents/upload/",
            token=token_a,
            data={"course": course_id},
            files={"file": ("notes.exe", b"MZ\x90\x00not a real document", "application/octet-stream")},
        )
        self.check(
            "a file whose contents do not match its extension is rejected",
            status == 400,
            f"status={status}",
        )

        # Wait for the document to finish processing.
        status_code = None
        for _ in range(60):
            status, payload = self.request(
                "GET", f"/api/documents/{document_id}/status/", token=token_a
            )
            status_code = payload.get("status")
            if status_code in ("ready", "failed"):
                break
            time.sleep(1)
        self.check(
            "the uploaded document is processed",
            status_code == "ready",
            f"status={status_code}",
        )

        status, payload = self.request(
            "GET", f"/api/documents/{document_id}/chunks/", token=token_a
        )
        chunks = self.items(payload)
        self.check(
            "the document's chunks are readable by its owner",
            status == 200 and len(chunks) > 0,
            f"status={status} chunks={len(chunks)}",
        )

        status, payload = self.request(
            "GET", f"/api/documents/{document_id}/status/", token=token_b
        )
        self.check(
            "another student cannot read the document's status",
            status == 404,
            f"status={status}",
        )

        # -- chat --------------------------------------------------------
        status, payload = self.request(
            "POST",
            "/api/chats/",
            token=token_a,
            json_body={"course": course_id, "title": "Live check chat"},
        )
        if not self.check(
            "the student can open a chat session",
            status == 201 and payload.get("id"),
            f"status={status} payload={payload}",
        ):
            return self.summarise()
        session_id = payload["id"]

        status, payload = self.request(
            "POST",
            f"/api/chats/{session_id}/ask/",
            token=token_a,
            json_body={
                "question": "What does Bayes' theorem state?",
                "course": course_id,
                "answer_style": "simple",
                "language": "en",
            },
        )
        answered = self.check(
            "the tutor answers a question about the uploaded material",
            status == 200 and payload.get("answer"),
            f"status={status} not_found={payload.get('not_found')}",
        )
        if answered and payload.get("not_found"):
            print(
                "         note: the tutor reported that it could not find the "
                "passage -- the request worked, the grounding did not match"
            )

        status, payload = self.request(
            "POST",
            f"/api/chats/{session_id}/ask/",
            token=token_b,
            json_body={"question": "What does Bayes' theorem state?", "course": course_id},
        )
        self.check(
            "another student cannot post into the chat session",
            status == 404,
            f"status={status}",
        )

        # -- semantic search ---------------------------------------------
        status, payload = self.request(
            "GET",
            f"/api/search/material/?q=Bayes&course={course_id}",
            token=token_a,
        )
        results = self.items(payload)
        self.check(
            "semantic search finds the material",
            status == 200 and len(results) > 0,
            f"status={status} results={len(results)}",
        )

        status, payload = self.request(
            "GET",
            f"/api/search/material/?q=Bayes&course={course_id}",
            token=token_b,
        )
        self.check(
            "semantic search is scoped to the signed-in student",
            status in (403, 404),
            f"status={status}",
        )

        # -- generation ---------------------------------------------------
        status, payload = self.request(
            "POST",
            "/api/generate/summary/",
            token=token_a,
            json_body={"course": course_id, "detail": "simple", "document_ids": [document_id]},
        )
        self.check(
            "a summary can be generated from the material",
            status == 201 and payload.get("text"),
            f"status={status} payload={str(payload)[:200]}",
        )

        status, payload = self.request(
            "POST",
            "/api/generate/quiz/",
            token=token_a,
            json_body={"course": course_id, "count": 3, "difficulty": "easy"},
        )
        quiz_id = payload.get("id") if status == 201 else None
        self.check(
            "a quiz can be generated from the material",
            status == 201 and quiz_id,
            f"status={status} payload={str(payload)[:200]}",
        )

        status, payload = self.request(
            "POST",
            "/api/generate/flashcards/",
            token=token_a,
            json_body={"course": course_id, "count": 3},
        )
        # The endpoint answers with the new deck, not with a text artifact.
        deck_id = payload.get("id") if status == 201 else None
        self.check(
            "flashcards can be generated from the material",
            status == 201 and deck_id and payload.get("card_count", 0) > 0,
            f"status={status} payload={str(payload)[:200]}",
        )
        if deck_id:
            status, cards = self.request(
                "GET", f"/api/decks/{deck_id}/cards/", token=token_a
            )
            self.check(
                "the generated flashcards can be reviewed",
                status == 200 and len(self.items(cards)) > 0,
                f"status={status} cards={len(self.items(cards))}",
            )

        status, payload = self.request(
            "POST",
            "/api/generate/viva/",
            token=token_a,
            json_body={"course": course_id, "count": 3},
        )
        self.check(
            "viva questions can be generated from the material",
            status == 201 and payload.get("text"),
            f"status={status}",
        )

        status, payload = self.request(
            "POST",
            "/api/generate/glossary/",
            token=token_a,
            json_body={"course": course_id},
        )
        self.check(
            "a glossary can be generated from the material",
            status == 201 and payload.get("text"),
            f"status={status}",
        )

        # -- quiz attempt -------------------------------------------------
        if quiz_id:
            status, payload = self.request("GET", f"/api/quizzes/{quiz_id}/", token=token_a)
            questions = payload.get("questions", [])
            self.check(
                "the generated quiz lists its questions",
                status == 200 and len(questions) > 0,
                f"status={status} questions={len(questions)}",
            )
            if questions:
                first = questions[0]
                options = first.get("options", [])
                correct = first.get("correct_index")
                if isinstance(correct, int) and 0 <= correct < len(options):
                    status, payload = self.request(
                        "POST",
                        f"/api/quizzes/{quiz_id}/submit/",
                        token=token_a,
                        json_body={
                            "answers": {str(first.get("id")): correct},
                            "time_taken_seconds": 12,
                        },
                    )
                    attempt = payload.get("attempt", {}) if isinstance(payload, dict) else {}
                    self.check(
                        "the student can submit an attempt and is scored",
                        status == 201 and attempt.get("percentage") is not None,
                        f"status={status} payload={str(payload)[:200]}",
                    )

        # -- dashboard ----------------------------------------------------
        status, payload = self.request(
            "GET", f"/api/dashboard/summary/?course={course_id}", token=token_a
        )
        self.check(
            "the dashboard summary loads",
            status == 200 and "questions_asked" in payload and "average_score" in payload,
            f"status={status} payload={str(payload)[:160]}",
        )

        status, payload = self.request(
            "GET", f"/api/dashboard/activity/?days=30", token=token_a
        )
        activity = payload.get("activity", [])
        self.check(
            "the activity chart returns one bucket per day",
            status == 200 and len(activity) == 30,
            f"status={status} buckets={len(activity)}",
        )

        status, payload = self.request(
            "GET", f"/api/dashboard/weak-topics/?course={course_id}", token=token_a
        )
        self.check(
            "the weak-topics report loads",
            status == 200 and isinstance(payload.get("topics"), list),
            f"status={status} payload={str(payload)[:160]}",
        )

        status, payload = self.request(
            "GET", f"/api/dashboard/scores/?course={course_id}", token=token_a
        )
        self.check(
            "the score history loads",
            status == 200 and isinstance(payload.get("scores"), list),
            f"status={status} payload={str(payload)[:160]}",
        )

        status, payload = self.request(
            "GET", f"/api/dashboard/recent-activity/", token=token_a
        )
        self.check(
            "the recent-activity feed loads",
            status == 200 and isinstance(payload.get("events"), list),
            f"status={status}",
        )

        # -- notes ---------------------------------------------------------
        status, payload = self.request(
            "POST",
            "/api/notes/from-message/",
            token=token_a,
            json_body={"message": self._first_assistant_message(session_id, token_a)},
        )
        self.check(
            "an answer can be bookmarked into the notes",
            status == 201 and payload.get("id"),
            f"status={status} payload={str(payload)[:200]}",
        )

        # -- password change and logout -------------------------------------
        status, payload = self.request(
            "POST",
            "/api/auth/change-password/",
            token=token_b,
            json_body={
                "current_password": PASSWORD,
                "new_password": "LiveCheck456!pass",
            },
        )
        self.check(
            "the student can change their password",
            status == 200,
            f"status={status} payload={str(payload)[:200]}",
        )

        # The password really changed: the old one no longer works.
        status, _ = self.request(
            "POST",
            "/api/auth/login/",
            json_body={"username": student_b, "password": PASSWORD},
        )
        self.check(
            "the old password no longer signs in",
            status in (400, 401, 403),
            f"status={status}",
        )

        status, payload = self.request(
            "POST",
            "/api/auth/login/",
            json_body={"username": student_b, "password": "LiveCheck456!pass"},
        )
        self.check(
            "the new password signs in",
            status == 200,
            f"status={status}",
        )
        # Changing the password ends the session, so the rest of the checks
        # need the token from the fresh sign-in.
        token_b = payload.get("token") or token_b

        status, payload = self.request(
            "POST", "/api/auth/change-password/", token=token_b,
            json_body={
                "current_password": "wrong",
                "new_password": "LiveCheck456!pass",
            },
        )
        self.check(
            "a wrong current password is rejected",
            status in (400, 403),
            f"status={status}",
        )

        status, payload = self.request("POST", "/api/auth/logout/", token=token_b)
        self.check(
            "the student can sign out",
            status in (200, 204),
            f"status={status}",
        )

        status, payload = self.request("GET", "/api/courses/", token=token_b)
        self.check(
            "the token stops working after signing out",
            status in (401, 403),
            f"status={status}",
        )

        # -- clean up --------------------------------------------------------
        status, _ = self.request("DELETE", f"/api/courses/{course_id}/", token=token_a)
        print()
        print(f"  cleanup: deleted the test course (status {status})")
        self._delete_users(student_a, student_b)

        return self.summarise()

    # -- helpers ----------------------------------------------------------
    def _delete_users(self, *usernames: str) -> None:
        """Remove the throw-away student accounts the check created.

        There is no API endpoint for deleting an account, so the rows are
        removed through the ORM.  That only works when the server under
        test runs against the database in this folder; when it does not,
        the usernames are printed so that they can be removed by hand.
        """
        try:
            import os

            project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            if project_root not in sys.path:
                sys.path.insert(0, project_root)

            os.environ.setdefault("DJANGO_SETTINGS_MODULE", "studymate.settings")
            os.environ.setdefault("DJANGO_DEBUG", "1")

            import django

            django.setup()

            from apps.accounts.models import User

            deleted, _ = User.objects.filter(username__in=list(usernames)).delete()
            print(f"  cleanup: removed the test accounts ({deleted} rows)")
        except Exception as exc:  # noqa: BLE001
            print(
                "  cleanup: could not remove the test accounts "
                f"({exc}); delete them by hand: {', '.join(usernames)}"
            )

    def _register(self, username: str, full_name: str, email: str) -> str | None:
        status, payload = self.request(
            "POST",
            "/api/auth/register/",
            json_body={
                "username": username,
                "email": email,
                "full_name": full_name,
                "password": PASSWORD,
                "password_confirm": PASSWORD,
            },
        )
        if not self.check(
            f"the student '{username}' can register",
            status == 201 and payload.get("token"),
            f"status={status} payload={str(payload)[:200]}",
        ):
            return None
        return payload["token"]

    def _first_assistant_message(self, session_id: str, token: str) -> str | None:
        status, payload = self.request("GET", f"/api/chats/{session_id}/", token=token)
        messages = payload.get("messages", []) if isinstance(payload, dict) else []
        for message in messages:
            if message.get("role") == "assistant":
                return message.get("id")
        return None

    def summarise(self) -> bool:
        passed = sum(1 for _, ok, _ in self.results if ok)
        failed = [(name, detail) for name, ok, detail in self.results if not ok]
        print()
        print("=" * 70)
        print(f"{passed}/{len(self.results)} checks passed.")
        if failed:
            print()
            print("Failed checks:")
            for name, detail in failed:
                print(f"  - {name}")
                if detail:
                    print(f"      {detail}")
            return False
        return True


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--base-url",
        default=DEFAULT_BASE_URL,
        help=f"the server to check (default: {DEFAULT_BASE_URL})",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=120,
        help="per-request timeout in seconds (default: 120)",
    )
    args = parser.parse_args()

    checker = LiveCheck(args.base_url, timeout=args.timeout)
    try:
        ok = checker.run()
    except KeyboardInterrupt:
        print("\ninterrupted")
        return 130
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
