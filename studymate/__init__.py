"""StudyMate AI project package.

PyMySQL is registered here so Django's MySQL backend can be used without
compiling mysqlclient.  The install_requires check is patched out because
PyMySQL reports its version in a different format than mysqlclient does.
"""

try:  # pragma: no cover - import guard
    import pymysql

    pymysql.version_info = (1, 4, 6, "final", 0)
    pymysql.install_as_MySQLdb()
except Exception:  # pragma: no cover
    # MySQL support is optional at import time so that management commands
    # like ``test`` can run against SQLite without the driver present.
    pass
