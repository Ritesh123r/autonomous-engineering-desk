"""Priority (impact x urgency -> P1..P4) and SLA clocks, as pure functions over text and events."""

import re
from datetime import datetime, timedelta
from typing import Optional

LEVELS = ("low", "medium", "high")
HIGH_IMPACT = r"money|revenue|financ|payment|compliance|complian|regulat|legal|all users|all agents|everyone"
MEDIUM_IMPACT = r"customers?|dashboard|report|team|agents?|supervisors?|ledger|totals?"
HIGH_URGENCY = r"\bblocked\b|cannot|can't|can not|\bnow\b|urgent|asap|outage|\bdown\b|immediately|not allowing"
MEDIUM_URGENCY = r"\btoday\b|\bsince\b|incorrect|wrong|broken|fix"

# (impact, urgency) -> priority
MATRIX = {
    ("high", "high"): "P1",
    ("high", "medium"): "P2",
    ("medium", "high"): "P2",
    ("high", "low"): "P3",
    ("medium", "medium"): "P3",
    ("low", "high"): "P3",
}

M, H, D = 60, 3600, 86400
SLA_TARGETS = {
    "P1": {"respond": 15 * M, "resolve": 4 * H},
    "P2": {"respond": 1 * H, "resolve": 1 * D},
    "P3": {"respond": 4 * H, "resolve": 3 * D},
    "P4": {"respond": 1 * D, "resolve": 7 * D},
}
PAUSED_STATES = {"clarifying", "pending_validation"}  # waiting on the requester
TERMINAL_STATES = {"closed", "resolved_no_change"}
RESPONSE_EVENTS = {"plan_proposed", "step_started", "evidence_added"}
AT_RISK_FRACTION = 0.25


def assess(text: str, kind: str) -> dict[str, str]:
    """Derive impact and urgency from keywords plus the request kind, then map to a priority."""
    t = (text or "").lower()
    impact = "high" if re.search(HIGH_IMPACT, t) else "medium" if re.search(MEDIUM_IMPACT, t) else "low"
    if kind == "policy" and impact == "low":
        impact = "medium"
    if re.search(HIGH_URGENCY, t):
        urgency = "high"
    elif re.search(MEDIUM_URGENCY, t) or kind in ("bug", "policy"):
        urgency = "medium"
    else:
        urgency = "low"
    return {"impact": impact, "urgency": urgency, "priority": MATRIX.get((impact, urgency), "P4")}


def first_response_ts(events: list[dict]) -> Optional[str]:
    for e in events:
        if e["type"] in RESPONSE_EVENTS or (e["type"] == "state_changed" and e["data"].get("from") == "ready"):
            return e["ts"]
    return None


def _timeline(events: list[dict]):
    """[(start_ts, state)] intervals from the event stream."""
    out = []
    for e in events:
        if e["type"] == "request_created":
            out.append((e["ts"], e["data"]["state"]))
        elif e["type"] == "state_changed":
            out.append((e["ts"], e["data"]["to"]))
    return out


def active_seconds(events: list[dict], until: datetime) -> float:
    """Seconds the SLA clock ran (state not paused/terminal) from creation up to ``until``."""
    tl, total = _timeline(events), 0.0
    for i, (start, state) in enumerate(tl):
        if state in PAUSED_STATES or state in TERMINAL_STATES:
            continue
        a = datetime.fromisoformat(start)
        b = datetime.fromisoformat(tl[i + 1][0]) if i + 1 < len(tl) else until
        b = min(b, until)
        if b > a:
            total += (b - a).total_seconds()
    return total


def sla(events: list[dict], priority: str, now: datetime) -> dict:
    """{state, due_at, target}. Respond target until first response, then resolve target."""
    if not events:
        return {"state": "ok", "due_at": None, "target": "respond"}
    targets = SLA_TARGETS.get(priority, SLA_TARGETS["P4"])
    tl = _timeline(events)
    current = tl[-1][1] if tl else "clarifying"
    responded = first_response_ts(events)
    target = "resolve" if responded or current in TERMINAL_STATES else "respond"
    limit = targets[target]
    if current in TERMINAL_STATES:
        end = datetime.fromisoformat(tl[-1][0])
        used = active_seconds(events, end)
        due = end + timedelta(seconds=limit - used)
        state = "met" if used <= limit else "breached"
        return {"state": state, "due_at": due.isoformat(timespec="seconds"), "target": target}
    used = active_seconds(events, now)
    remaining = limit - used
    due = (now + timedelta(seconds=remaining)).isoformat(timespec="seconds")
    if remaining < 0:
        state = "breached"
    elif current in PAUSED_STATES:
        state = "paused"
    elif remaining < AT_RISK_FRACTION * limit:
        state = "at_risk"
    else:
        state = "ok"
    return {"state": state, "due_at": due, "target": target}
