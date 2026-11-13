"""Concurrent sign-ins must not deadlock on the token table.

On MySQL/MariaDB (InnoDB, REPEATABLE READ) ``SELECT ... FOR UPDATE`` on the
non-unique ``user`` index takes gap locks.  Two accounts signing in at the
same moment both held a gap lock and then both tried to insert their new
token into that gap: InnoDB killed one of them with error 1213 (a 500 on
``/api/auth/login/``).  Token issuance now serialises on the account row
(a primary-key record lock, no gap), so different accounts never block
each other.  SQLite has no row locks, so the test runs on MySQL only.
"""

from __future__ import annotations

import threading
import unittest

from django.contrib.auth import get_user_model
from django.db import connection, connections
from django.test import TransactionTestCase, override_settings

from apps.api.models import ApiToken

User = get_user_model()


@unittest.skipUnless(connection.vendor == "mysql", "row-lock behaviour needs MySQL/MariaDB")
class ConcurrentTokenIssueTests(TransactionTestCase):
    ACCOUNTS = 4
    ROUNDS = 25

    def setUp(self):
        self.users = [
            User.objects.create_user(username=f"concurrent-{i}", email=f"concurrent-{i}@test.com")
            for i in range(self.ACCOUNTS)
        ]

    @override_settings(API_MAX_ACTIVE_TOKENS=2)
    def test_parallel_sign_ins_of_different_accounts_do_not_deadlock(self):
        errors = []
        start = threading.Barrier(self.ACCOUNTS)

        def sign_in(user):
            try:
                start.wait()
                for _ in range(self.ROUNDS):
                    ApiToken.issue(user)
            except Exception as exc:  # noqa: BLE001 - reported below
                errors.append(repr(exc))
            finally:
                connections.close_all()

        threads = [threading.Thread(target=sign_in, args=(user,)) for user in self.users]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(60)

        self.assertEqual(errors, [])
        for user in self.users:
            live = ApiToken.objects.filter(user=user, revoked_at__isnull=True).count()
            self.assertEqual(live, 2, user.username)
