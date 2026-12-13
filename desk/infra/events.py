"""Append-only, hash-chained event store.

Request state is never stored directly; it is folded from events. Every row carries
``hash = sha256(prev_hash, type, actor, data, ts)`` chained over the whole log in ``seq`` order, so
editing or deleting a row (after bypassing the append-only triggers) is detectable with :meth:`verify`.
"""

import hashlib
import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from ..domain.models import ConcurrencyConflict
from . import clock

GENESIS = "0" * 64
SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    request_id TEXT NOT NULL,
    type TEXT NOT NULL,
    actor TEXT NOT NULL,
    data TEXT NOT NULL,
    ts TEXT NOT NULL,
    prev_hash TEXT,
    hash TEXT
);
CREATE INDEX IF NOT EXISTS events_by_request ON events(request_id, seq);
"""
TRIGGERS = """
CREATE TRIGGER IF NOT EXISTS events_no_update BEFORE UPDATE ON events
    BEGIN SELECT RAISE(ABORT, 'events are append-only'); END;
CREATE TRIGGER IF NOT EXISTS events_no_delete BEFORE DELETE ON events
    BEGIN SELECT RAISE(ABORT, 'events are append-only'); END;
"""


def chain_hash(prev_hash: str, typ: str, actor: str, data: str, ts: str) -> str:
    """SHA-256 over the previous hash and the event's stored fields (unit-separator joined)."""
    return hashlib.sha256("\x1f".join((prev_hash, typ, actor, data, ts)).encode()).hexdigest()


class EventStore:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as c:
            c.executescript(SCHEMA)
            self._migrate(c)
            c.executescript(TRIGGERS)

    @staticmethod
    def _migrate(c):
        """Add hash columns to pre-0.3 databases and backfill the chain for rows that lack it."""
        cols = {r[1] for r in c.execute("PRAGMA table_info(events)")}
        for col in ("prev_hash", "hash"):
            if col not in cols:
                c.execute(f"ALTER TABLE events ADD COLUMN {col} TEXT")
        if c.execute("SELECT 1 FROM events WHERE hash IS NULL LIMIT 1").fetchone() is None:
            return
        c.execute("BEGIN IMMEDIATE")
        c.execute("DROP TRIGGER IF EXISTS events_no_update")  # recreated by the caller right after
        prev = GENESIS
        for row in c.execute("SELECT seq, type, actor, data, ts, hash FROM events ORDER BY seq").fetchall():
            if row["hash"] is None:
                h = chain_hash(prev, row["type"], row["actor"], row["data"], row["ts"])
                c.execute("UPDATE events SET prev_hash=?, hash=? WHERE seq=?", (prev, h, row["seq"]))
                prev = h
            else:
                prev = row["hash"]
        c.execute("COMMIT")

    @contextmanager
    def connect(self):
        c = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        c.row_factory = sqlite3.Row
        try:
            yield c
            if c.in_transaction:
                c.execute("COMMIT")
        except BaseException:
            if c.in_transaction:
                c.execute("ROLLBACK")
            raise
        finally:
            c.close()

    def append(self, request_id, actor, events, expected_version):
        """Atomically append (type, data) events if the stream is still at expected_version.

        expected_version is the seq of the last event the caller read (0 for a new stream).
        BEGIN IMMEDIATE takes the write lock before the check, so check-and-append (and the
        hash chain's "previous hash") are atomic.
        """
        ts = clock.iso()
        with self.connect() as c:
            c.execute("BEGIN IMMEDIATE")
            current = c.execute(
                "SELECT COALESCE(MAX(seq), 0) FROM events WHERE request_id=?", (request_id,)
            ).fetchone()[0]
            if current != expected_version:
                raise ConcurrencyConflict("The request changed while you were acting on it; reload and retry.")
            last = c.execute("SELECT hash FROM events ORDER BY seq DESC LIMIT 1").fetchone()
            prev = (last[0] if last else None) or GENESIS
            rows = []
            for typ, data in events:
                payload, who = json.dumps(data), str(actor)
                h = chain_hash(prev, typ, who, payload, ts)
                rows.append((request_id, typ, who, payload, ts, prev, h))
                prev = h
            c.executemany(
                "INSERT INTO events(request_id, type, actor, data, ts, prev_hash, hash) VALUES (?,?,?,?,?,?,?)", rows
            )

    @staticmethod
    def _rows(rows):
        return [{**dict(r), "data": json.loads(r["data"])} for r in rows]

    def load(self, request_id):
        with self.connect() as c:
            rows = c.execute("SELECT * FROM events WHERE request_id=? ORDER BY seq", (request_id,)).fetchall()
        return self._rows(rows)

    def load_all(self):
        with self.connect() as c:
            return self._rows(c.execute("SELECT * FROM events ORDER BY seq").fetchall())

    def version(self, request_id) -> int:
        with self.connect() as c:
            return c.execute("SELECT COALESCE(MAX(seq), 0) FROM events WHERE request_id=?", (request_id,)).fetchone()[0]

    def request_ids(self, limit=100):
        with self.connect() as c:
            rows = c.execute(
                "SELECT request_id FROM events GROUP BY request_id ORDER BY MAX(seq) DESC LIMIT ?", (limit,)
            ).fetchall()
        return [r[0] for r in rows]

    def request_texts(self):
        """{request_id: text} for every request, read from request_created events only."""
        with self.connect() as c:
            rows = c.execute("SELECT request_id, data FROM events WHERE type='request_created'").fetchall()
        return {r["request_id"]: json.loads(r["data"])["text"] for r in rows}

    def verify(self) -> dict:
        """Recompute the chain. Returns {ok, events, broken_at: first bad seq or None}."""
        prev, n, broken = GENESIS, 0, None  # type: str, int, Optional[int]
        with self.connect() as c:
            for row in c.execute("SELECT seq, type, actor, data, ts, prev_hash, hash FROM events ORDER BY seq"):
                n += 1
                expected = chain_hash(prev, row["type"], row["actor"], row["data"], row["ts"])
                if broken is None and (row["prev_hash"] != prev or row["hash"] != expected):
                    broken = row["seq"]
                prev = row["hash"] or ""
        return {"ok": broken is None, "events": n, "broken_at": broken}
