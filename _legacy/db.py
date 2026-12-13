import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = ROOT / "data" / "desk.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS requests (id TEXT PRIMARY KEY, text TEXT NOT NULL, kind TEXT, status TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS messages (id INTEGER PRIMARY KEY AUTOINCREMENT, request_id TEXT, role TEXT, text TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS facts (request_id TEXT, key TEXT, value TEXT, PRIMARY KEY(request_id,key));
CREATE TABLE IF NOT EXISTS classifications (id INTEGER PRIMARY KEY AUTOINCREMENT, request_id TEXT, category TEXT, confidence REAL, rationale TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS evidence (id INTEGER PRIMARY KEY AUTOINCREMENT, request_id TEXT, source TEXT, observation TEXT, kind TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS hypotheses (id INTEGER PRIMARY KEY AUTOINCREMENT, request_id TEXT, statement TEXT, state TEXT, rationale TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS approvals (id TEXT PRIMARY KEY, request_id TEXT, action TEXT, fingerprint TEXT, status TEXT, expires_at TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY AUTOINCREMENT, request_id TEXT, event_type TEXT, detail TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS prds (id INTEGER PRIMARY KEY AUTOINCREMENT, request_id TEXT, version INTEGER, content TEXT, status TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS conflicts (id INTEGER PRIMARY KEY AUTOINCREMENT, request_id TEXT, statement_a TEXT, statement_b TEXT, status TEXT, decision TEXT, created_at TEXT);
"""

def now(): return datetime.now(timezone.utc).isoformat()
def connect(path=DEFAULT_DB):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(path); c.row_factory = sqlite3.Row; c.executescript(SCHEMA); return c
def rows(c, sql, args=()): return [dict(x) for x in c.execute(sql, args).fetchall()]
def event(c, rid, typ, detail): c.execute("INSERT INTO events(request_id,event_type,detail,created_at) VALUES(?,?,?,?)", (rid,typ,json.dumps(detail),now()))
