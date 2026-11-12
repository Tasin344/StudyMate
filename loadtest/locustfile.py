"""Load test: students using StudyMate (Locust).

Every simulated user signs in as one of the seeded ``loadtest_NNN`` students
(``manage.py seed_loadtest``) through ``POST /api/v1/auth/login/`` and then
behaves like a student between classes: dashboard, courses, documents,
planner, an occasional tutor question and quiz.  The password is read from
``LOADTEST_PASSWORD``; nothing secret is stored here.

    LOADTEST_PASSWORD=... locust -f loadtest/locustfile.py --headless \\
        -u 25 -r 5 -t 90s -H http://127.0.0.1:8010 --csv reports/loadtest

``LOADTEST_THINK=0.1,0.5`` turns the realistic pacing into a stress test.

See docs/performance/load-test.md for the procedure and the results.
"""

from __future__ import annotations

import itertools
import os
import random

from locust import HttpUser, between, events, task

PASSWORD = os.environ.get("LOADTEST_PASSWORD", "")
SEEDED_USERS = int(os.environ.get("LOADTEST_USERS", "25"))
#: Think time in seconds, "min,max" (default: a student reading the page).
THINK = tuple(float(x) for x in os.environ.get("LOADTEST_THINK", "1,4").split(","))
API = "/api/v1"
QUESTIONS = (
    "What is the difference between a process and a thread?",
    "Why does round robin need a good time quantum?",
    "How does aging prevent starvation?",
    "Which four conditions cause a deadlock?",
    "What does the TLB cache and why does it help?",
)
_next_user = itertools.count()


@events.init.add_listener
def _require_password(environment, **kwargs):
    if not PASSWORD:
        raise SystemExit("Set LOADTEST_PASSWORD (the one given to manage.py seed_loadtest).")


def items(payload):
    """List endpoints are paginated ({"results": [...]}) or plain lists."""
    if isinstance(payload, dict):
        return payload.get("results", [])
    return payload or []


class Student(HttpUser):
    # Think time between two actions of one student (LOADTEST_THINK).
    wait_time = between(*THINK)

    def on_start(self):
        number = next(_next_user) % SEEDED_USERS + 1
        self.username = f"loadtest_{number:03d}"
        with self.client.post(f"{API}/auth/login/", json={"username": self.username, "password": PASSWORD},
                              name="POST /auth/login/", catch_response=True) as response:
            if response.status_code != 200:
                response.failure(f"login {self.username}: HTTP {response.status_code}")
                self.stop()
                return
            token = response.json()["token"]
        self.client.headers["Authorization"] = f"Token {token}"
        courses = items(self.client.get(f"{API}/courses/", name="GET /courses/").json())
        self.course_id = courses[0]["id"] if courses else None
        quizzes = items(self.client.get(f"{API}/quizzes/", params={"course": self.course_id},
                                        name="GET /quizzes/").json())
        self.quiz_ids = [quiz["id"] for quiz in quizzes]
        self.chat_id = None

    # -- browsing (most of the traffic) -------------------------------------
    @task(6)
    def dashboard(self):
        self.client.get(f"{API}/dashboard/summary/", name="GET /dashboard/summary/")

    @task(3)
    def courses(self):
        self.client.get(f"{API}/courses/", name="GET /courses/")

    @task(3)
    def course_detail(self):
        if self.course_id:
            self.client.get(f"{API}/courses/{self.course_id}/", name="GET /courses/{id}/")

    @task(3)
    def documents(self):
        self.client.get(f"{API}/documents/", params={"course": self.course_id}, name="GET /documents/")

    @task(3)
    def planner(self):
        self.client.get(f"{API}/tasks/", name="GET /tasks/")
        self.client.get(f"{API}/deadlines/", name="GET /deadlines/")

    # -- the expensive actions -------------------------------------------------
    @task(1)
    def ask_tutor(self):
        if not self.course_id:
            return
        if self.chat_id is None:
            response = self.client.post(f"{API}/chats/", json={"course": self.course_id}, name="POST /chats/")
            if response.status_code != 201:
                return
            self.chat_id = response.json()["id"]
        self.client.post(
            f"{API}/chats/{self.chat_id}/ask/",
            json={"question": random.choice(QUESTIONS), "course": self.course_id},
            name="POST /chats/{id}/ask/",
        )

    @task(1)
    def take_quiz(self):
        if not self.quiz_ids:
            return
        quiz_id = random.choice(self.quiz_ids)
        quiz = self.client.get(f"{API}/quizzes/{quiz_id}/", name="GET /quizzes/{id}/").json()
        answers = {
            question["id"]: random.randrange(max(1, len(question.get("options") or [])))
            for question in quiz.get("questions", [])
        }
        self.client.post(f"{API}/quizzes/{quiz_id}/submit/",
                         json={"answers": answers, "time_taken_seconds": random.randint(60, 300)},
                         name="POST /quizzes/{id}/submit/")
