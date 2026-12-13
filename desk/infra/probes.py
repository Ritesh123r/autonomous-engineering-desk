"""Read-only investigation probes against the target system."""

import json
import re
import sqlite3
from contextlib import closing
from pathlib import Path
from urllib.parse import quote


def sql(target, query, args=()):
    if not re.match(r"\s*select\b", query, re.I) or ";" in query.strip().rstrip(";"):
        raise ValueError("The SQL probe accepts a single SELECT statement only.")
    uri = "file:" + quote((Path(target) / "data" / "ledger.db").resolve().as_posix()) + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as c:
        c.row_factory = sqlite3.Row
        return [dict(r) for r in c.execute(query, args)]


def code_search(target, pattern):
    rx, root, hits = re.compile(pattern), Path(target), []
    for path in sorted(root.rglob("*.py")):
        if path.name.startswith("test_"):
            continue
        for n, line in enumerate(path.read_text().splitlines(), 1):
            if rx.search(line):
                hits.append({"file": path.relative_to(root).as_posix(), "line": n, "text": line.strip()})
    return hits


def log_search(target, terms, levels=("WARN", "ERROR")):
    log = Path(target) / "logs" / "app.log"
    if not log.exists():
        return []
    return [
        line
        for line in log.read_text().splitlines()
        if any(f" {lv} " in line for lv in levels) and any(t in line.lower() for t in terms)
    ]


def read_json(target, rel):
    return json.loads((Path(target) / rel).read_text())
