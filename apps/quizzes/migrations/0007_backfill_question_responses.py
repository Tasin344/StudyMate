"""Backfill QuestionResponse rows from the attempts made before they existed.

Every attempt before question types was multiple choice, so each answer is
graded against the answer key; unanswered questions count as wrong, as they
did when the attempt was scored.
"""

from django.db import migrations


def backfill(apps, schema_editor):
    QuizAttempt = apps.get_model("quizzes", "QuizAttempt")
    Question = apps.get_model("quizzes", "Question")
    QuestionResponse = apps.get_model("quizzes", "QuestionResponse")

    attempts = QuizAttempt.objects.filter(responses__isnull=True).order_by("completed_at")
    for attempt in attempts.iterator(chunk_size=200):
        answers = attempt.answers if isinstance(attempt.answers, dict) else {}
        rows = []
        for question in Question.objects.filter(quiz_id=attempt.quiz_id):
            chosen = answers.get(str(question.id))
            if isinstance(chosen, bool) or not isinstance(chosen, int):
                chosen = None
            correct = chosen is not None and chosen == question.correct_index
            rows.append(
                QuestionResponse(
                    attempt_id=attempt.id,
                    question_id=question.id,
                    user_id=attempt.user_id,
                    course_id=attempt.course_id,
                    question_type="mcq",
                    answer=chosen,
                    score=1.0 if correct else 0.0,
                    is_correct=correct,
                    graded_by="exact",
                )
            )
        if rows:
            QuestionResponse.objects.bulk_create(rows)
            QuestionResponse.objects.filter(attempt_id=attempt.id).update(created_at=attempt.completed_at)


class Migration(migrations.Migration):
    dependencies = [
        ("quizzes", "0006_question_types_and_responses"),
    ]

    operations = [
        migrations.RunPython(backfill, migrations.RunPython.noop),
    ]
