"""Deterministic seed data for the target app's ledger."""

import random
import sqlite3
from contextlib import closing
from pathlib import Path


def ensure_seeded(target):
    db = Path(target) / "data" / "ledger.db"
    if db.exists():
        return db
    db.parent.mkdir(parents=True, exist_ok=True)
    rng = random.Random(7)
    rows = []
    for i in range(60):
        status = rng.choices(["active", "cancelled", "settled"], [70, 20, 10])[0]
        rows.append((f"A-{1000 + i}", ["north", "south", "west"][i % 3], status, rng.randint(100, 5000)))
    with closing(sqlite3.connect(db)) as c, c:
        c.execute(
            "CREATE TABLE accounts ("
            "id TEXT PRIMARY KEY, portfolio TEXT NOT NULL, status TEXT NOT NULL, amount INTEGER NOT NULL)"
        )
        c.executemany("INSERT INTO accounts VALUES (?,?,?,?)", rows)
    return db
