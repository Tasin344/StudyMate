"""StudyMate AI project package.

PyMySQL is registered here so Django's MySQL backend can be used without
compiling mysqlclient.  Django checks the driver's ``version_info`` against
the oldest supported mysqlclient (2.2.1 for Django 6); PyMySQL 1.1+ already
reports a compatible mysqlclient version, so it is only raised when an older
PyMySQL reports less - never lowered.
"""

_MIN_MYSQLCLIENT = (2, 2, 1)

try:  # pragma: no cover - import guard
    import pymysql

    if tuple(pymysql.version_info[:3]) < _MIN_MYSQLCLIENT:
        pymysql.version_info = (*_MIN_MYSQLCLIENT, "final", 0)
    pymysql.install_as_MySQLdb()
except ImportError:  # pragma: no cover
    # MySQL support is optional at import time so that management commands
    # like ``test`` can run against SQLite without the driver present.
    pass
