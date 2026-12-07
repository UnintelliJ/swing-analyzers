"""SQLite connection handling and schema migrations."""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

_MIGRATIONS = Path(__file__).with_name("migrations")
_MIGRATION_NAME = re.compile(r"^(\d{3})_[a-z0-9_]+\.sql$")


class Database:
    """A SQLite file. Connections are short-lived: one per transaction.

    SQLite connections can't be shared across threads, and the API serves
    requests from a thread pool while the worker writes from its own
    thread, so each unit of work opens its own connection. WAL mode lets
    readers carry on while the worker writes.
    """

    def __init__(self, path: Path) -> None:
        self._path = path

    @property
    def path(self) -> Path:
        return self._path

    def migrate(self) -> int:
        """Apply any migrations newer than the database's version.

        Each migration runs in its own transaction together with the
        version bump, so a failure leaves the database at the previous
        version. Returns the resulting schema version.
        """
        self._path.parent.mkdir(parents=True, exist_ok=True)
        connection = self._connect()
        try:
            connection.execute("PRAGMA journal_mode = WAL")
            version = connection.execute("PRAGMA user_version").fetchone()[0]
            for number, script in _pending_migrations(version):
                # executescript() would commit mid-way; wrap it ourselves.
                connection.executescript(f"BEGIN;\n{script}\nPRAGMA user_version = {number};\nCOMMIT;")
                version = number
            return version
        except Exception:
            if connection.in_transaction:
                connection.execute("ROLLBACK")
            raise
        finally:
            connection.close()

    @contextmanager
    def transaction(self, write: bool = False) -> Iterator[sqlite3.Connection]:
        """A connection inside one transaction; commits on success, rolls back on error.

        write=True takes the write lock up front (BEGIN IMMEDIATE). That
        avoids the deadlock where two transactions both read, then both try
        to upgrade to a write lock.
        """
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield connection
            connection.execute("COMMIT")
        except BaseException:
            if connection.in_transaction:
                connection.execute("ROLLBACK")
            raise
        finally:
            connection.close()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self._path, timeout=10.0, isolation_level=None)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 10000")
        return connection


def _pending_migrations(current: int) -> list[tuple[int, str]]:
    found = []
    for path in sorted(_MIGRATIONS.glob("*.sql")):
        match = _MIGRATION_NAME.match(path.name)
        if not match:
            raise RuntimeError(f"badly named migration {path.name}")
        number = int(match.group(1))
        if number > current:
            found.append((number, path.read_text()))
    return found
