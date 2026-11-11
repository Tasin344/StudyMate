"""Quiz, attempt and flashcard review views."""

from __future__ import annotations

from datetime import datetime

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from apps.core.navigation import set_breadcrumbs
from apps.courses.models import Course
from apps.quizzes.models import FlashcardDeck, Quiz, QuizAttempt


@login_required
def quiz_list_view(request):
    """List the user's quizzes."""
    set_breadcrumbs(request, ("Quizzes", reverse("quizzes:list")))

    quizzes = (
        Quiz.objects.filter(user=request.user)
        .select_related("course")
        .prefetch_related("questions")
    )

    course_id = request.GET.get("course")
    selected_course = None
    if course_id:
        selected_course = Course.objects.filter(pk=course_id, owner=request.user).first()
        if selected_course:
            quizzes = quizzes.filter(course=selected_course)

    # Attach the user's best score for each quiz.  The keys are strings so
    # the template can look them up with the quiz's id.
    best_scores = {}
    for attempt in QuizAttempt.objects.filter(user=request.user, quiz__in=quizzes):
        key = str(attempt.quiz_id)
        current = best_scores.get(key)
        if current is None or attempt.percentage > current:
            best_scores[key] = attempt.percentage

    return render(
        request,
        "quizzes/quiz_list.html",
        {
            "quizzes": quizzes,
            "best_scores": best_scores,
            "courses": Course.objects.filter(owner=request.user, is_archived=False),
            "selected_course": selected_course,
        },
    )


@login_required
def quiz_detail_view(request, pk):
    """A quiz with its questions and the user's attempt history."""
    quiz = get_object_or_404(Quiz, pk=pk, user=request.user)
    questions = quiz.questions.all()
    attempts = QuizAttempt.objects.filter(quiz=quiz, user=request.user)

    set_breadcrumbs(
        request,
        ("Quizzes", reverse("quizzes:list")),
        (quiz.title, reverse("quizzes:detail", args=[quiz.id])),
    )

    return render(
        request,
        "quizzes/quiz_detail.html",
        {
            "quiz": quiz,
            "questions": questions,
            "attempts": attempts,
            "best_score": max((a.percentage for a in attempts), default=None),
        },
    )


@login_required
def quiz_take_view(request, pk):
    """The quiz runner."""
    quiz = get_object_or_404(Quiz, pk=pk, user=request.user)
    questions = list(quiz.questions.all())

    if not questions:
        messages.warning(request, "This quiz has no questions yet.")
        return redirect("quizzes:detail", pk=quiz.id)

    # The server records when the quiz was opened.  The time limit is then
    # enforced on the server, where the student cannot reach it, instead of
    # only by the timer in the browser.  An existing stamp is kept when the
    # page is reloaded, so reloading cannot be used to buy extra time; it is
    # only replaced once the previous attempt has run out of time.
    now = timezone.now()
    limit = quiz.time_limit_seconds or 0
    grace = max(10, limit // 4) if limit else 0

    started = request.session.get("quiz_started_at") or {}
    key = str(quiz.id)
    started_at = None
    if key in started:
        try:
            started_at = datetime.fromisoformat(started[key])
        except (TypeError, ValueError):
            started_at = None
        if started_at is not None and timezone.is_naive(started_at):
            started_at = timezone.make_aware(started_at, timezone.get_current_timezone())
        if started_at is not None and limit and (now - started_at).total_seconds() > limit + grace:
            # The previous attempt ran out of time; this is a new one.
            started_at = None

    if started_at is None:
        started_at = now
        started[key] = now.isoformat()
        # The session is stored in a cookie, so it cannot grow without
        # bound.  The oldest stamps are dropped; they are for quizzes the
        # student has long finished.
        while len(started) > 20:
            started.pop(next(iter(started)), None)
        request.session["quiz_started_at"] = started
        request.session.modified = True

    elapsed = int((now - started_at).total_seconds())
    remaining = max(0, limit - elapsed) if limit else 0

    return render(
        request,
        "quizzes/quiz_take.html",
        {
            "quiz": quiz,
            "questions": questions,
            # The browser counts down from the same starting point as the
            # server.  Without this the two clocks drift apart by the page
            # load time and the server rejects the browser's own auto
            # submit as being late.
            "quiz_start_ms": int(started_at.timestamp() * 1000),
            "quiz_server_now_ms": int(now.timestamp() * 1000),
            "quiz_remaining": remaining,
        },
    )


@login_required
@require_http_methods(["POST"])
def quiz_delete_view(request, pk):
    """Delete a quiz and its attempts."""
    quiz = get_object_or_404(Quiz, pk=pk, user=request.user)
    title = quiz.title
    quiz.delete()
    messages.success(request, f"Quiz '{title}' deleted.")
    return redirect("quizzes:list")


@login_required
def deck_list_view(request):
    """List the user's flashcard decks."""
    set_breadcrumbs(request, ("Flashcards", reverse("quizzes:decks")))

    decks = (
        FlashcardDeck.objects.filter(user=request.user)
        .select_related("course")
        .prefetch_related("cards")
    )

    now = timezone.now()
    for deck in decks:
        deck.due = sum(1 for card in deck.cards.all() if card.next_review_at <= now)

    return render(
        request,
        "quizzes/deck_list.html",
        {"decks": decks},
    )


@login_required
def deck_review_view(request, pk):
    """The flashcard review screen."""
    deck = get_object_or_404(FlashcardDeck, pk=pk, user=request.user)

    set_breadcrumbs(
        request,
        ("Flashcards", reverse("quizzes:decks")),
        (deck.title, reverse("quizzes:deck_review", args=[deck.id])),
    )

    cards = list(deck.cards.all())
    due = [card for card in cards if card.next_review_at <= timezone.now()]

    return render(
        request,
        "quizzes/deck_review.html",
        {
            "deck": deck,
            "cards": due or cards,
            "total_cards": len(cards),
            "due_cards": len(due),
        },
    )


@login_required
def daily_review_view(request):
    """Aggregate due flashcards across all of the user's decks."""
    from django.db.models import Count, Q

    decks = (
        FlashcardDeck.objects.filter(user=request.user)
        .annotate(
            due=Count("cards", filter=Q(cards__next_review_at__lte=timezone.now())),
            total=Count("cards"),
        )
        .order_by("-due", "-created_at")
    )
    total_due = sum(d.due for d in decks)
    total_cards = sum(d.total for d in decks)
    set_breadcrumbs(request, ("Daily review", reverse("quizzes:daily_review")))
    return render(
        request,
        "quizzes/daily_review.html",
        {"decks": decks, "total_due": total_due, "total_cards": total_cards},
    )
