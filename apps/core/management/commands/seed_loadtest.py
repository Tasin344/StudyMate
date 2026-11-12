"""Management command: create (or delete) the ``loadtest_*`` students used by loadtest/.

Each student gets one course with a processed text document (so the tutor
has chunks to retrieve), a five-question quiz, deadlines and planner tasks.
The password comes from the ``LOADTEST_PASSWORD`` environment variable - it
is never stored in the code - and the locustfile reads the same variable.

    LOADTEST_PASSWORD=... manage.py seed_loadtest --users 25
    manage.py seed_loadtest --delete          # remove every loadtest_* user + data

Refuses to run with DEBUG off unless ``--force`` (never seed production).
"""

from __future__ import annotations

import os
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

PREFIX = "loadtest_"
EMAIL_DOMAIN = "loadtest.invalid"  # RFC 2606: can never receive mail

NOTES = """\
Operating systems: processes and threads.

A process is a program in execution. It owns an address space, open files and
at least one thread of control. The operating system keeps a process control
block for each process with its state, registers, scheduling information and
memory map. A process moves between the states new, ready, running, waiting
and terminated.

A thread is the unit of CPU scheduling inside a process. Threads of one process
share code, data and open files but each has its own stack and registers.
Creating a thread is cheaper than creating a process, and switching between
threads of the same process does not change the address space.

CPU scheduling decides which ready thread runs next. First-come first-served is
simple but suffers from the convoy effect. Shortest job first minimises the
average waiting time but needs to know burst lengths. Round robin gives every
thread a time quantum; a small quantum improves response time at the cost of
more context switches. Priority scheduling can starve low-priority work, which
aging solves by raising the priority of threads that wait for a long time.

Synchronisation protects shared data. A race condition occurs when the result
depends on the order of concurrent accesses. A critical section must satisfy
mutual exclusion, progress and bounded waiting. Mutex locks, semaphores and
monitors are the usual tools. A deadlock needs four conditions at once: mutual
exclusion, hold and wait, no preemption and circular wait. Breaking any one of
them prevents deadlock; the banker's algorithm avoids it instead.

Memory management maps logical addresses to physical ones. Paging splits
memory into fixed-size frames and removes external fragmentation; the page
table translates page numbers to frame numbers and a translation lookaside
buffer caches recent translations. Virtual memory lets a process run while
only part of it is in memory; a page fault loads the missing page from disk.
Page replacement algorithms such as FIFO, optimal and least recently used
decide which page to evict. Thrashing happens when processes spend more time
paging than executing.
"""

QUESTIONS = [
    ("Which part of a process is NOT shared between its threads?",
     ["The code section", "The stack", "Open files", "Global data"], 1, "Threads"),
    ("Which scheduling algorithm minimises the average waiting time?",
     ["First-come first-served", "Round robin", "Shortest job first", "Priority"], 2, "Scheduling"),
    ("What does aging prevent in priority scheduling?",
     ["Deadlock", "Starvation", "Thrashing", "Fragmentation"], 1, "Scheduling"),
    ("Which condition is NOT required for a deadlock?",
     ["Mutual exclusion", "Hold and wait", "Preemption", "Circular wait"], 2, "Deadlock"),
    ("What does a translation lookaside buffer cache?",
     ["Disk blocks", "Page table translations", "Process states", "Semaphores"], 1, "Memory"),
]


class Command(BaseCommand):
    help = "Create or delete the loadtest_* students (password from LOADTEST_PASSWORD)."

    def add_arguments(self, parser):
        parser.add_argument("--users", type=int, default=25, help="How many students (default 25).")
        parser.add_argument("--delete", action="store_true", help="Delete every loadtest_* user and their data.")
        parser.add_argument("--force", action="store_true", help="Allow running with DEBUG off.")

    def handle(self, *args, **options):
        if not settings.DEBUG and not options["force"]:
            raise CommandError("Refusing to touch load-test users with DEBUG off (pass --force on a staging copy).")
        User = get_user_model()
        if options["delete"]:
            users = list(User.objects.filter(username__startswith=PREFIX, email__endswith="@" + EMAIL_DOMAIN))
            for user in users:
                user.delete()  # cascades; document signals remove files and vectors
            self.stdout.write(self.style.SUCCESS(f"Deleted {len(users)} {PREFIX}* users and their data."))
            return

        password = os.environ.get("LOADTEST_PASSWORD", "")
        if len(password) < 12:
            raise CommandError("Set LOADTEST_PASSWORD (12+ characters) in the environment first.")
        created = existing = 0
        for number in range(1, options["users"] + 1):
            username = f"{PREFIX}{number:03d}"
            if User.objects.filter(username=username).exists():
                existing += 1
                continue
            self._seed_student(User, username, password)
            created += 1
        self.stdout.write(self.style.SUCCESS(
            f"{created} {PREFIX}* students created, {existing} already existed. "
            f"Remove them with: manage.py seed_loadtest --delete"
        ))

    def _seed_student(self, User, username: str, password: str) -> None:
        from apps.courses.models import Course
        from apps.documents.models import Document
        from apps.documents.tasks import process_document_task
        from apps.planner.models import Deadline, PersonalTask
        from apps.quizzes.models import Question, Quiz

        now = timezone.now()
        with transaction.atomic():
            user = User.objects.create_user(
                username=username, email=f"{username}@{EMAIL_DOMAIN}", password=password,
                first_name="Load", last_name=f"Test {username[-3:]}",
            )
            course = Course.objects.create(owner=user, code="LT101", title="Operating Systems (load test)")
            document = Document(owner=user, course=course, title="Processes, scheduling and memory",
                                original_filename="os-notes.txt", file_type=Document.FileType.TXT)
            payload = NOTES.encode()
            document.file.save("os-notes.txt", ContentFile(payload), save=False)
            document.file_size = len(payload)
            document.save()
            quiz = Quiz.objects.create(user=user, course=course, title="OS basics check")
            Question.objects.bulk_create([
                Question(quiz=quiz, text=text, options=options, correct_index=correct, topic=topic,
                         question_type=Question.QuestionType.MCQ, order=index)
                for index, (text, options, correct, topic) in enumerate(QUESTIONS)
            ])
            for days, title in ((3, "Scheduling problem set"), (10, "Midterm: processes and memory")):
                Deadline.objects.create(user=user, course=course, title=title, due_at=now + timedelta(days=days))
            for index, title in enumerate(("Read chapter 5", "Revise paging", "Practice deadlock questions")):
                PersonalTask.objects.create(user=user, course=course, title=title,
                                            due_at=now + timedelta(days=index + 1))
        # Chunk + embed in this process (no worker needed), outside the transaction.
        process_document_task.apply(args=[str(document.id)])
