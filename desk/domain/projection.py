"""Fold an event stream into the current Request view.

Ids shown to people are assigned here, by order, so they are stable on replay: evidence ``E1..``,
decisions ``D1..``. Hypothesis (``H1..``), plan (``P1..``) and step (``S1..``) ids are written into
the events by the investigation that produced them.
"""

from . import triage
from .models import Request

_BULKY = ("files", "diff", "output", "content", "data")


def _plan_status(plan, steps):
    for item in plan:
        mine = [s for s in steps if s.get("plan_id") == item["id"]]
        if any(s["status"] == "failed" for s in mine):
            item["status"] = "failed"
        elif any(s["status"] == "running" for s in mine):
            item["status"] = "running"
        elif mine:
            item["status"] = "done"


def fold(events):
    r = None
    run_open = False
    for e in events:
        t, d = e["type"], e["data"]
        if t == "request_created":
            r = Request(
                id=e["request_id"], text=d["text"], requester=d["requester"], created_at=e["ts"], state=d["state"]
            )
        elif r is None:
            raise ValueError("event stream does not start with request_created")
        elif t == "classified":
            r.kind, r.confidence, r.rationale = d["kind"], d["confidence"], d["rationale"]
            r.classifications.append({**d, "source": d.get("source", "rules"), "ts": e["ts"]})
            tri = {k: d[k] for k in ("priority", "impact", "urgency") if k in d} or triage.assess(r.text, r.kind)
            r.priority, r.impact, r.urgency = tri["priority"], tri["impact"], tri["urgency"]
        elif t == "fact_captured":
            r.facts[d["key"]] = d["value"]
        elif t == "question_phrased":
            r.question_phrasing[d["key"]] = {"text": d["text"], "source": d.get("source", "rules")}
        elif t == "state_changed":
            r.state = d["to"]
            if run_open:  # a run ends when the request moves on; unstarted plan items were skipped
                for item in r.plan:
                    if item["status"] == "pending":
                        item["status"] = "skipped"
                run_open = False
        elif t == "evidence_added":
            r.evidence.append({"id": f"E{len(r.evidence) + 1}", **d, "ts": e["ts"]})
        elif t == "hypothesis_recorded":
            h = {"confidence": None, "supports": [], "contradicts": [], **d, "ts": e["ts"]}
            h.setdefault("id", f"H{len(r.hypotheses) + 1}")
            r.hypotheses.append(h)
        elif t == "hypotheses_explained":
            r.hypotheses_explanation = {"text": d["text"], "source": d.get("source", "rules")}
        elif t == "plan_proposed":
            r.plan = [{"id": s["id"], "title": s["title"], "status": "pending"} for s in d["steps"]]
            run_open = True
        elif t == "step_started":
            r.steps.append(
                {
                    "id": d["id"],
                    "name": d["name"],
                    "tool": d["tool"],
                    "plan_id": d.get("plan_id"),
                    "status": "running",
                    "started_at": d.get("started_at", e["ts"]),
                    "finished_at": None,
                    "duration_ms": None,
                    "summary": "",
                    "error": None,
                }
            )
            _plan_status(r.plan, r.steps)
        elif t == "step_finished":
            for s in r.steps:
                if s["id"] == d["id"]:
                    s.update(
                        status=d["status"],
                        finished_at=d.get("finished_at", e["ts"]),
                        duration_ms=d.get("duration_ms"),
                        summary=d.get("summary", ""),
                        error=d.get("error"),
                    )
            _plan_status(r.plan, r.steps)
        elif t == "change_proposed":
            r.proposals.append(dict(d))
        elif t == "policy_evaluated":
            r.policy_evaluations.append({**d, "ts": e["ts"]})
        elif t == "approval_granted":
            r.approvals.append({**d, "status": "active", "by": e["actor"], "ts": e["ts"]})
        elif t == "approval_consumed":
            for a in r.approvals:
                if a["approval_id"] == d["approval_id"]:
                    a["status"] = "consumed"
        elif t == "test_run":
            r.test_runs.append({**d, "seq": e["seq"], "ts": e["ts"]})
        elif t == "prd_versioned":
            r.prds.append({**d, "ts": e["ts"]})
        elif t == "conflict_raised":
            r.conflicts.append({**d, "status": "open", "decision": None, "by": e["actor"]})
        elif t == "conflict_resolved":
            for c in r.conflicts:
                if c["conflict_id"] == d["conflict_id"]:
                    c.update(status="resolved", decision=d["decision"], decided_by=e["actor"])
            r.decisions.append(
                {
                    "id": f"D{len(r.decisions) + 1}",
                    "conflict_id": d["conflict_id"],
                    "decision": d["decision"],
                    "by": e["actor"],
                    "ts": e["ts"],
                }
            )
        elif t in ("outcome_validated", "review_recorded"):
            r.reviews.append({**d, "type": t, "by": e["actor"], "ts": e["ts"]})
        elif t == "marked_duplicate":
            r.duplicate_of = d["into"]
        elif t == "note_added":
            r.links.append({**d, "ts": e["ts"]})
        r.updated_at = e["ts"]
        r.version = e["seq"]
        r.history.append(
            {
                "seq": e["seq"],
                "type": t,
                "actor": e["actor"],
                "ts": e["ts"],
                "data": {k: v for k, v in d.items() if k not in _BULKY},
            }
        )
    return r
