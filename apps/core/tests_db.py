"""The project database is MySQL; make sure the driver shim keeps working."""

from __future__ import annotations

import importlib

from django.test import SimpleTestCase, TestCase


class MySQLDriverTests(SimpleTestCase):
    def test_pymysql_shim_satisfies_djangos_mysqlclient_version_check(self):
        import studymate  # noqa: F401 - registers PyMySQL as MySQLdb

        MySQLdb = importlib.import_module("MySQLdb")
        self.assertGreaterEqual(MySQLdb.version_info[:3], (2, 2, 1))

    def test_django_mysql_backend_imports(self):
        # Raises ImproperlyConfigured when the reported driver is too old.
        importlib.import_module("django.db.backends.mysql.base")


class MySQLTimeZoneTablesTests(TestCase):
    """Date filters (admin date_hierarchy, per-day analytics) use CONVERT_TZ on MySQL.

    Without the server's time zone tables CONVERT_TZ returns NULL and those
    pages fail with "Database returned an invalid datetime value". Load them with
    ``mariadb-tzinfo-to-sql /usr/share/zoneinfo | mariadb -u root mysql``
    (the official mysql Docker image loads them automatically).
    """

    def test_time_zone_tables_are_loaded(self):
        from django.conf import settings
        from django.db import connection

        if connection.vendor != "mysql":
            self.skipTest("MySQL only")
        with connection.cursor() as cursor:
            cursor.execute("SELECT CONVERT_TZ('2026-01-01 00:00:00', 'UTC', %s)", [settings.TIME_ZONE])
            converted = cursor.fetchone()[0]
        self.assertIsNotNone(converted, "MySQL time zone tables are not loaded - see this test's docstring")
