"""Desk metrics, computed as a pure fold over the whole event log (no counters are stored)."""

import math
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from typing import Optional

from ..domain import triage
from ..domain.projection import fold

RESOLVED = triage.TERMINAL_STATES


def percentile(values: list[float], p: float) -> Optional[float]:
    """Nearest-rank percentile; None for no data."""
    if not values:
        return None
    s = sorted(values)
    return s[max(0, math.ceil(p / 100 * len(s)) - 1)]


def _secs(a: str, b: str) -> float:
    return (datetime.fromisoformat(b) - datetime.fromisoformat(a)).total_seconds()


def _ratio(n: int, d: int) -> Optional[float]:
    return round(n / d, 3) if d else None


def compute(all_events: list[dict], now: datetime) -> dict:
    streams: dict[str, list[dict]] = defaultdict(list)
    for e in all_events:
        streams[e["request_id"]].append(e)

    by_state, by_kind, by_priority = Counter(), Counter(), Counter()
    ttfr, mttr, approval_wait = [], [], []
    resolved = automated = validations = reopens = sla_met = open_breaches = 0
    created_on, closed_on = Counter(), Counter()

    for events in streams.values():
        r = fold(events)
        if r is None:
            continue
        by_state[r.state] += 1
        by_kind[r.kind or "unknown"] += 1
        by_priority[r.priority] += 1
        created_on[r.created_at[:10]] += 1
        first = triage.first_response_ts(events)
        if first:
            ttfr.append(_secs(r.created_at, first))
        escalated, entered_approval = False, None
        for e in events:
            d = e["data"]
            if e["type"] == "state_changed":
                if d["to"] == "escalated":
                    escalated = True
                if d["to"] == "awaiting_approval":
                    entered_approval = e["ts"]
                if d["to"] in RESOLVED:
                    closed_on[e["ts"][:10]] += 1
            elif e["type"] == "approval_granted" and entered_approval:
                approval_wait.append(_secs(entered_approval, e["ts"]))
                entered_approval = None
            elif e["type"] == "outcome_validated":
                validations += 1
                reopens += 0 if d.get("accepted") else 1
        sla = triage.sla(events, r.priority, now)
        if r.state in RESOLVED:
            resolved += 1
            automated += 0 if escalated else 1
            sla_met += 1 if sla["state"] == "met" else 0
            mttr.append(_secs(r.created_at, r.updated_at))
        elif sla["state"] == "breached":
            open_breaches += 1

    today = now.date()
    days = [(today - timedelta(days=i)).isoformat() for i in range(6, -1, -1)]
    return {
        "total": sum(by_state.values()),
        "by_state": dict(by_state),
        "by_kind": dict(by_kind),
        "by_priority": dict(by_priority),
        "automation_rate": _ratio(automated, resolved),
        "reopen_rate": _ratio(reopens, validations),
        "ttfr_p50_s": percentile(ttfr, 50),
        "mttr_p50_s": percentile(mttr, 50),
        "mttr_p90_s": percentile(mttr, 90),
        "approval_wait_p50_s": percentile(approval_wait, 50),
        "sla_attainment": _ratio(sla_met, resolved),
        "open_breaches": open_breaches,
        "throughput_7d": [{"date": d, "created": created_on[d], "closed": closed_on[d]} for d in days],
    }
