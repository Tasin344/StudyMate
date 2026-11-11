"""Drive the whole student flow against a running server.

Usage::

    python scripts/walkthrough.py [base_url]

The script talks to the live application over HTTP, exactly as the browser
does, and prints what actually happened at every step.  It is a smoke test
for the user journeys, not a unit test: it needs the server to be running
and a seeded demo account to exist.
"""

from __future__ import annotations

import json
import re
import sys

import requests

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000").rstrip("/")
API = BASE + "/api/v1"

USERNAME = "demo"
PASSWORD = "studymate123"

step = 0


def head(title: str) -> None:
    global step
    step += 1
    print()
    print("=" * 72)
    print(f"{step}. {title}")
    print("=" * 72)


def show(label: str, value) -> None:
    text = value if isinstance(value, str) else json.dumps(value, indent=1, default=str)
    if len(text) > 700:
        text = text[:700] + "\n    ... (truncated)"
    print(f"  {label}: {text}")


def main() -> int:
    session = requests.Session()

    head("The server is up")
    health = session.get(BASE + "/health/", timeout=20).json()
    show("health", health)

    head("Sign in")
    response = session.post(
        API + "/auth/login/",
        json={"username": USERNAME, "password": PASSWORD},
        timeout=20,
    )
    show("status", response.status_code)
    if response.status_code != 200:
        print(response.text[:500])
        return 1
    token = response.json()["token"]
    show("token prefix", token[:8] + "...")
    headers = {"Authorization": f"Token {token}"}

    head("My courses")
    courses = session.get(API + "/courses/", headers=headers, timeout=20).json()
    show("courses", courses)
    course = courses[0] if isinstance(courses, list) else courses["results"][0]
    course_id = course["id"]
    show("working with", f"{course['code']} - {course['title']}")

    head("My documents")
    documents = session.get(API + "/documents/", headers=headers, timeout=20).json()
    show("documents", documents)
    document = documents[0] if isinstance(documents, list) else documents["results"][0]

    head("Ask the tutor a question about the material")
    chat = session.post(
        API + "/chats/",
        headers=headers,
        json={"title": "RAG questions", "course": course_id, "answer_style": "simple"},
        timeout=20,
    )
    show("chat session", chat.status_code)
    session_id = chat.json()["id"]

    answer = session.post(
        f"{API}/chats/{session_id}/ask/",
        headers=headers,
        json={
            "question": "What is Retrieval Augmented Generation and why chunking?",
            "course": course_id,
            "answer_style": "detailed",
        },
        timeout=60,
    )
    body = answer.json()
    reply = body.get("answer", {})
    show("status", answer.status_code)
    show("answer status", reply.get("answer_status"))
    show("model used", reply.get("model_used"))
    show("top similarity", reply.get("top_similarity"))
    show("latency ms", reply.get("latency_ms"))
    show("answer", (reply.get("content") or "")[:600])
    show("citations", reply.get("citations"))

    head("Ask a question the material does not answer")
    refusal = session.post(
        f"{API}/chats/{session_id}/ask/",
        headers=headers,
        json={
            "question": "Who won the 1998 FIFA World Cup final?",
            "course": course_id,
        },
        timeout=60,
    ).json()
    show("answer status", refusal.get("answer", {}).get("answer_status"))
    show("not found", refusal.get("not_found"))
    show("answer", (refusal.get("answer", {}).get("content") or "")[:400])

    head("Generate a summary")
    summary = session.post(
        API + "/generate/summary/",
        headers=headers,
        json={"course": course_id, "detail": "detailed", "language": "en"},
        timeout=120,
    )
    show("status", summary.status_code)
    show("summary", (summary.json().get("text") or "")[:500])

    head("Generate a quiz")
    quiz_response = session.post(
        API + "/generate/quiz/",
        headers=headers,
        json={"course": course_id, "count": 5, "difficulty": "medium"},
        timeout=120,
    )
    show("status", quiz_response.status_code)
    quiz_body = quiz_response.json()
    quiz_id = quiz_body.get("quiz", {}).get("id") or quiz_body.get("id")
    show("quiz", {k: quiz_body.get(k) for k in ("id", "title", "time_limit_seconds", "total_points") if k in quiz_body})

    head("Take the quiz")
    detail = session.get(f"{API}/quizzes/{quiz_id}/", headers=headers, timeout=20).json()
    questions = detail.get("questions", [])
    show("questions", len(questions))
    for question in questions[:2]:
        show("q", (question.get("text") or "")[:160])
        show("  options", question.get("options"))

    # Answer everything with the first option and see how it is scored.
    answers = {str(question["id"]): 0 for question in questions}
    submission = session.post(
        f"{API}/quizzes/{quiz_id}/submit/",
        headers=headers,
        json={"answers": answers, "time_taken_seconds": 42},
        timeout=30,
    )
    show("status", submission.status_code)
    result = submission.json()
    attempt = result.get("attempt", {})
    show("score", {k: attempt.get(k) for k in ("score", "total_points", "correct_count", "question_count", "percentage", "time_taken_seconds")})
    show("incorrect topics", result.get("incorrect_topics"))
    first_result = (result.get("results") or [{}])[0]
    show("feedback for q1", {k: first_result.get(k) for k in ("question", "is_correct", "correct_answer", "explanation", "source_citation")})

    head("Generate flashcards")
    cards = session.post(
        API + "/generate/flashcards/",
        headers=headers,
        json={"course": course_id, "count": 5},
        timeout=120,
    )
    show("status", cards.status_code)
    show("deck", cards.json().get("title"))

    head("Review a flashcard (spaced repetition)")
    decks = session.get(API + "/decks/", headers=headers, timeout=20).json()
    deck = decks[0] if isinstance(decks, list) else decks["results"][0]
    show("deck", {"title": deck.get("title"), "card_count": deck.get("card_count"), "due_count": deck.get("due_count")})
    card_list = session.get(
        f"{API}/decks/{deck['id']}/cards/", headers=headers, timeout=20
    ).json()
    card = card_list[0] if isinstance(card_list, list) else card_list["results"][0]
    show("card", {"front": card.get("front"), "back": card.get("back")})
    review = session.post(
        f"{API}/decks/{deck['id']}/review/",
        headers=headers,
        json={"card": card["id"], "was_correct": True},
        timeout=20,
    )
    show("review", f"{review.status_code}  next review: {review.json().get('next_review_date')}")

    head("Practise the topics you answered wrong")
    practice = session.post(
        API + "/quizzes/practice-weak-topics/",
        headers=headers,
        json={"course": course_id, "count": 3},
        timeout=120,
    )
    show("status", practice.status_code)
    show("quiz", practice.json().get("title"))

    head("Generate viva questions")
    viva = session.post(
        API + "/generate/viva/",
        headers=headers,
        json={"course": course_id, "count": 3},
        timeout=120,
    )
    show("status", viva.status_code)
    show("viva", (viva.json().get("text") or "")[:400])

    head("Generate a glossary")
    glossary = session.post(
        API + "/generate/glossary/",
        headers=headers,
        json={"course": course_id},
        timeout=120,
    )
    show("status", glossary.status_code)
    show("glossary", (glossary.json().get("text") or "")[:400])

    head("Get written-answer feedback")
    evaluation = session.post(
        API + "/generate/evaluate-answer/",
        headers=headers,
        json={
            "course": course_id,
            "question": "Explain why chunking keeps the page number accurate.",
            "student_answer": (
                "Chunking splits the document into overlapping pieces so that each "
                "piece is small enough to embed well, and the overlap stops a "
                "sentence from being cut in half. Because every chunk remembers "
                "where it came from, the answer can cite the page."
            ),
        },
        timeout=120,
    )
    show("status", evaluation.status_code)
    show("feedback", (evaluation.json().get("text") or "")[:500])

    head("Progress dashboard")
    for endpoint in ("summary", "weak-topics", "mastery", "activity", "scores", "recent-activity"):
        data = session.get(
            f"{API}/dashboard/{endpoint}/", headers=headers, timeout=20
        ).json()
        show(f"dashboard/{endpoint}", data)

    head("Search across the material")
    found = session.get(
        API + f"/search/material/?q=chunking&course={course_id}", headers=headers, timeout=20
    ).json()
    show("results", found)

    head("Search your whole workspace")
    workspace = session.get(
        API + "/search/workspace/?q=chunking", headers=headers, timeout=20
    ).json()
    show("results", [
        {"kind": item["kind"], "label": item["label"], "url": item["url"]}
        for item in workspace.get("results", [])[:8]
    ])

    head("The web pages a student actually sees")
    browser = requests.Session()
    login_page = browser.get(BASE + "/accounts/login/", timeout=20)
    token = re.search(
        r'name="csrfmiddlewaretoken" value="([^"]+)"', login_page.text
    ).group(1)
    signed_in = browser.post(
        BASE + "/accounts/login/",
        data={
            "username": USERNAME,
            "password": PASSWORD,
            "csrfmiddlewaretoken": token,
        },
        headers={"Referer": BASE + "/accounts/login/"},
        timeout=20,
    )
    show("login", f"{signed_in.status_code} -> {signed_in.url}")

    for path in (
        "/",
        "/courses/",
        f"/courses/{course_id}/",
        "/documents/",
        "/chat/",
        "/quizzes/",
        "/quizzes/decks/",
        "/export/material/",
        f"/export/material/?course={course_id}",
        "/export/generated/",
        "/accounts/profile/",
    ):
        page = browser.get(BASE + path, timeout=20)
        title = re.search(r"<title>(.*?)</title>", page.text)
        show(f"GET {path}", f"{page.status_code}  {len(page.text)} bytes  {title.group(1) if title else ''}")

    head("Switch the course you are working in")
    switch_page = browser.get(BASE + "/export/material/", timeout=20)
    switch_token = re.search(
        r'name="csrfmiddlewaretoken" value="([^"]+)"', switch_page.text
    ).group(1)
    switched = browser.post(
        BASE + "/active-course/",
        data={"course": course_id, "next": "/export/material/", "csrfmiddlewaretoken": switch_token},
        headers={"Referer": BASE + "/export/material/"},
        timeout=20,
    )
    show("switch", f"{switched.status_code} -> {switched.url}")
    scoped = browser.get(BASE + f"/export/material/?course={course_id}", timeout=20)
    show("scoped to the course", f"{scoped.status_code}  {len(scoped.text)} bytes")

    head("The admin console is closed to a student")
    console = browser.get(BASE + "/admin-panel/", timeout=20, allow_redirects=False)
    show("GET /admin-panel/", f"{console.status_code} -> {console.headers.get('Location')}")

    head("Export the study notes")
    export = browser.get(BASE + "/export/notes/pdf/", timeout=60)
    show("GET /export/notes/pdf/", f"{export.status_code}  ({len(export.content)} bytes, {export.headers.get('Content-Type')})")
    show("first bytes", export.content[:8])

    print()
    print("=" * 72)
    print("Walkthrough finished.")
    print("=" * 72)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
