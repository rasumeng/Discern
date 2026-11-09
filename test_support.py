"""Shared helpers for retrieval tests.

Tests never touch the production database. A read-only snapshot is
created once for read-only tests; tests that mutate data or indexes use
their own temporary copy.
"""

import atexit
import sqlite3
import tempfile
from contextlib import contextmanager
from pathlib import Path

from database import DB_PATH, create_database


def _snapshot(destination):
    """Copy production Scripture data, or build it from USFM if absent."""
    destination = Path(destination)
    if DB_PATH.exists():
        source = sqlite3.connect(DB_PATH)
        target = sqlite3.connect(destination)
        try:
            source.backup(target)
        finally:
            target.close()
            source.close()
        return

    create_database(destination)
    from ingest_webp import run_import

    connection = sqlite3.connect(destination)
    try:
        run_import(connection, verbose=False)
    finally:
        connection.close()


@contextmanager
def temporary_db():
    """Yield a fresh throwaway database path."""
    with tempfile.TemporaryDirectory(prefix="discern-retrieval-") as tmp:
        path = Path(tmp) / "discern.db"
        _snapshot(path)
        yield path


_SHARED = None


def shared_db():
    """Return one snapshot reused by read-only tests."""
    global _SHARED
    if _SHARED is None:
        tmp = tempfile.TemporaryDirectory(prefix="discern-retrieval-shared-")
        path = Path(tmp.name) / "discern.db"
        _snapshot(path)
        _SHARED = (tmp, path)
        atexit.register(tmp.cleanup)
    return _SHARED[1]


def open_db(path):
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection
