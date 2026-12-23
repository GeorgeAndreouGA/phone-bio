"""SQLite storage. One connection per operation; writes take an immediate lock."""

import json
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

from .content import seed_content, validate

SCHEMA = (
    "CREATE TABLE IF NOT EXISTS content (id INTEGER PRIMARY KEY CHECK (id = 1),"
    " version INTEGER NOT NULL, body TEXT NOT NULL, updated_at INTEGER NOT NULL)",
    "CREATE TABLE IF NOT EXISTS sessions (token_hash TEXT PRIMARY KEY, csrf TEXT NOT NULL,"
    " password_fingerprint TEXT NOT NULL, created_at INTEGER NOT NULL, last_seen INTEGER NOT NULL)",
    "CREATE TABLE IF NOT EXISTS login_failures (ip TEXT NOT NULL, at INTEGER NOT NULL)",
    "CREATE TABLE IF NOT EXISTS totp_used (counter INTEGER PRIMARY KEY)",
)


class VersionConflict(Exception):
    pass


class Database:
    def __init__(self, path: Path):
        self.path = path

    @contextmanager
    def transaction(self, write: bool = False):
        connection = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        try:
            connection.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield connection
            connection.execute("COMMIT")
        finally:
            if connection.in_transaction:
                connection.execute("ROLLBACK")
            connection.close()

    def initialise(self) -> None:
        with self.transaction(write=True) as db:
            for statement in SCHEMA:
                db.execute(statement)
            db.execute(
                "INSERT OR IGNORE INTO content (id, version, body, updated_at) VALUES (1, 1, ?, ?)",
                (json.dumps(validate(seed_content()), ensure_ascii=False), int(time.time())),
            )

    def load_content(self) -> tuple[dict, int, int]:
        with self.transaction() as db:
            body, version, updated_at = db.execute(
                "SELECT body, version, updated_at FROM content WHERE id = 1"
            ).fetchone()
        return json.loads(body), version, updated_at

    def save_content(self, document: dict, expected_version: int) -> int:
        with self.transaction(write=True) as db:
            changed = db.execute(
                "UPDATE content SET body = ?, version = version + 1, updated_at = ?"
                " WHERE id = 1 AND version = ?",
                (json.dumps(document, ensure_ascii=False), int(time.time()), expected_version),
            ).rowcount
        if not changed:
            raise VersionConflict
        return expected_version + 1
