"""The project database is MySQL; make sure the driver shim keeps working."""

from __future__ import annotations

import importlib

from django.test import SimpleTestCase


class MySQLDriverTests(SimpleTestCase):
    def test_pymysql_shim_satisfies_djangos_mysqlclient_version_check(self):
        import studymate  # noqa: F401 - registers PyMySQL as MySQLdb

        MySQLdb = importlib.import_module("MySQLdb")
        self.assertGreaterEqual(MySQLdb.version_info[:3], (2, 2, 1))

    def test_django_mysql_backend_imports(self):
        # Raises ImproperlyConfigured when the reported driver is too old.
        importlib.import_module("django.db.backends.mysql.base")
