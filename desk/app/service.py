"""Commands and read models. Every change is validated against the projection, then appended as events."""

import logging
import re
import sqlite3
import subprocess
import uuid
from datetime import timedelta
from pathlib import Path
from typing import Optional

from ..config import ROOT
from ..domain import playbooks, policy, triage
from ..domain.models import (
    TRANSITIONS,
    ConcurrencyConflict,
    Forbidden,
    InvalidTransition,
    NotFound,
    Precondition,
    State,
    can_transition,
)
from ..domain.projection import fold
from ..infra import clock, llm, sandbox
from ..infra.events import EventStore
from ..infra.fixtures import ensure_seeded
from . import investigations, metrics, remediation, similar
from .investigations import INVESTIGATIONS, PLANS, build_prd, prd_diff
from .runs import Run

log = logging.getLogger("desk.service")
APPROVAL_TTL = timedelta(minutes=30)
# Failures a probe or sandbox run can raise; recorded as evidence and escalated instead of a 500.
PROBE_ERRORS = (RuntimeError, subprocess.SubprocessError, sqlite3.Error, OSError, ValueError, KeyError)
PERMS = {
    "approve": {"approver"},
    "execute": {"engineer", "approver"},
    "retry": {"engineer", "approver"},
    "prd": {"engineer", "owner"},
    "resolve_conflict": {"owner"},
    "review": {"owner"},
    "merge": {"requester", "engineer"},
}
KINDS = ("bug", "policy", "feature")

# state -> (action, label, roles who may take it)
NEXT_ACTIONS = {
    "clarifying": ("answer", "Answer the open question", ["requester"]),
    "ready": ("investigate", "Start investigation", ["engineer"]),
    "awaiting_approval": ("approve", "Approve change", ["approver"]),
    "pending_validation": ("validate", "Confirm the outcome", ["requester"]),
    "discovery": ("prd", "Draft the PRD", ["engineer", "owner"]),
    "awaiting_review": ("review", "Review the PRD", ["owner"]),
    "blocked": ("resolve", "Decide the conflict", ["owner"]),
    "escalated": ("retry", "Send back for investigation", ["engineer", "approver"]),
}


def _need(actor, action):
    if actor.role not in PERMS[action]:
        raise Forbidden(f"'{action}' requires role {' or '.join(sorted(PERMS[action]))}; you are {actor.role}.")


def _text(value, what):
    if not isinstance(value, str) or not value.strip():
        raise Precondition(f"{what} is required.")
    return value.strip()


def _active_approval(r, p):
    """Latest unconsumed approval for the current proposal (approvals for older proposals never apply)."""
    if p is None:
        return None
    return next(
        (a for a in reversed(r.approvals) if a["status"] == "active" and a["proposal_id"] == p["proposal_id"]), None
    )


def _live_approval(r, p):
    a = _active_approval(r, p)
    return a if a is not None and clock.parse(a["expires_at"]) > clock.now() else None


def _files_changed(diff: str) -> list[dict]:
    out, cur = [], None
    for line in (diff or "").splitlines():
        if line.startswith("+++ "):
            cur = {"path": re.sub(r"^b/", "", line[4:].strip()), "additions": 0, "deletions": 0}
            out.append(cur)
        elif line.startswith("--- ") or cur is None:
            continue
        elif line.startswith("+"):
            cur["additions"] += 1
        elif line.startswith("-"):
            cur["deletions"] += 1
    return out


def _next_action(r, live_approval) -> Optional[dict]:
    if r.state == State.AWAITING_APPROVAL.value and live_approval is not None:
        return {
            "action": "execute",
            "label": "Run the approved change",
            "role": "engineer",
            "roles": ["engineer", "approver"],
        }
    spec = NEXT_ACTIONS.get(r.state)
    if spec is None:
        return None
    action, label, roles = spec
    return {"action": action, "label": label, "role": roles[0], "roles": roles}


def _repro_run(r):
    return next((t for t in reversed(r.test_runs) if t["phase"] == "reproduction_before_patch"), None)


def _classify(text: str) -> dict:
    """Rules first; the optional LLM may refine kind/confidence/rationale. Records the path used."""
    c = {**playbooks.classify(text), "source": "rules"}
    out = llm.structured(
        "classify_request",
        "Classify this engineering desk request as bug (something is broken), policy (a rule or control blocks "
        f"something) or feature (new capability).\nRequest: {text}",
        {
            "type": "object",
            "required": ["kind", "confidence", "rationale"],
            "properties": {
                "kind": {"type": "string", "enum": list(KINDS)},
                "confidence": {"type": "number"},
                "rationale": {"type": "string"},
            },
        },
    )
    if out and out.get("kind") in KINDS and isinstance(out.get("confidence"), (int, float)):
        c = {
            "kind": out["kind"],
            "confidence": round(max(0.0, min(0.95, float(out["confidence"]))), 2),
            "matched": c["matched"],
            "rationale": str(out.get("rationale", ""))[:300] or c["rationale"],
            "source": "llm",
        }
    return {**c, **triage.assess(text, c["kind"])}


def _phrase(r_text: str, fact) -> Optional[tuple]:
    """An LLM-phrased version of the playbook question, as a question_phrased event, or None."""
    text = llm.text_field(
        "phrase_question",
        "Rephrase this clarifying question so it fits the request. One sentence, same meaning.\n"
        f"Request: {r_text}\nQuestion: {fact.question}",
        max_len=300,
    )
    return ("question_phrased", {"key": fact.key, "text": text, "source": "llm"}) if text else None


def _file_sha(path):
    try:
        return remediation.sha(path.read_text())
    except OSError:
        return None


class Desk:
    def __init__(self, db_path=ROOT / "data" / "desk.db", target=ROOT / "target_app"):
        self.store, self.target = EventStore(db_path), Path(target)
        ensure_seeded(self.target)

    # ---- reads
    def get(self, rid):
        r = fold(self.store.load(rid))
        if r is None:
            raise NotFound(f"Request {rid} not found.")
        return r

    def _load(self, rid):
        events = self.store.load(rid)
        r = fold(events)
        if r is None:
            raise NotFound(f"Request {rid} not found.")
        return r, events

    def view(self, rid):
        r, events = self._load(rid)
        d = r.to_dict()
        phrasing = d.pop("question_phrasing")
        missing = playbooks.missing_facts(r.kind, r.facts) if r.state == State.CLARIFYING else []
        if missing:
            ph = phrasing.get(missing[0].key, {"text": missing[0].question, "source": "rules"})
            d["next_question"] = {"key": missing[0].key, "text": ph["text"], "source": ph["source"]}
        else:
            d["next_question"] = None
        d["allowed_next"] = sorted(s.value for s in TRANSITIONS[State(r.state)])
        for p in d["proposals"]:
            p.pop("files", None)
            p["files_changed"] = _files_changed(p.get("diff", ""))
        d["sla"] = triage.sla(events, r.priority, clock.now())
        nxt = _next_action(r, _live_approval(r, r.proposal))
        d["next_action"] = nxt and {k: nxt[k] for k in ("action", "label", "role")}
        d["needs"] = nxt["roles"] if nxt else []
        d["similar"] = self.similar(rid)
        return d

    def similar(self, rid, k=3):
        texts = self.store.request_texts()
        out = []
        for other, score in similar.rank(rid, texts, k=k):
            o = self.get(other)
            out.append({"id": o.id, "text": o.text, "state": o.state, "score": score})
        return out

    def summary(self, r, events):
        nxt = _next_action(r, _live_approval(r, r.proposal))
        return {
            "id": r.id,
            "text": r.text,
            "kind": r.kind,
            "state": r.state,
            "requester": r.requester,
            "updated_at": r.updated_at,
            "created_at": r.created_at,
            "priority": r.priority,
            "sla": triage.sla(events, r.priority, clock.now()),
            "duplicate_of": r.duplicate_of,
            "needs": nxt["roles"] if nxt else [],
        }

    def list(self):
        return [self.summary(*self._load(rid)) for rid in self.store.request_ids(limit=500)]

    def metrics(self):
        return metrics.compute(self.store.load_all(), clock.now())

    def verify(self):
        return self.store.verify()

    # ---- helpers
    def _move(self, r, to, reason):
        if not can_transition(r.state, to):
            raise InvalidTransition(f"Cannot move from {r.state} to {State(to).value}.")
        return ("state_changed", {"from": r.state, "to": State(to).value, "reason": reason})

    def _commit(self, r, actor, events):
        self.store.append(r.id, actor, events, expected_version=r.version)

    def _require(self, r, *states):
        if r.state not in {s.value for s in states}:
            raise InvalidTransition(f"Not available while request is {r.state}.")

    # ---- commands
    def create(self, text, actor):
        text = _text(text, "A request description")
        rid = "REQ-" + uuid.uuid4().hex[:8].upper()
        c = _classify(text)
        events = [
            ("request_created", {"text": text, "requester": actor.name, "state": State.CLARIFYING.value}),
            ("classified", c),
        ]
        missing = playbooks.missing_facts(c["kind"], {})
        if not missing:
            events.append(("state_changed", {"from": "clarifying", "to": "ready", "reason": "No context needed."}))
        else:
            events += [e for e in [_phrase(text, missing[0])] if e]
        self.store.append(rid, actor, events, expected_version=0)
        return self.view(rid)

    def answer(self, rid, text, actor, key=None):
        r = self.get(rid)
        self._require(r, State.CLARIFYING)
        missing = playbooks.missing_facts(r.kind, r.facts)
        if not missing:
            raise Precondition("No outstanding questions for this request.")
        key = key or missing[0].key
        if not isinstance(key, str) or key not in {f.key for f in missing}:
            raise Precondition(f"'{key}' is not an outstanding question.")
        events = [("fact_captured", {"key": key, "value": _text(text, "An answer")})]
        remaining = [f for f in missing if f.key != key]
        if not remaining:
            events.append(self._move(r, State.READY, "All required context captured."))
        else:
            events += [e for e in [_phrase(r.text, remaining[0])] if e]
        self._commit(r, actor, events)
        return self.view(rid)

    def investigate(self, rid, actor):
        r = self.get(rid)
        self._require(r, State.READY)
        run = Run(r, PLANS[r.kind])
        try:
            state, reason = INVESTIGATIONS[r.kind](self.target, r, run)
        except PROBE_ERRORS as e:
            log.exception("Investigation of %s failed", rid)
            run.evidence(
                "investigation", r.kind, f"Investigation failed: {type(e).__name__}: {str(e)[:300]}", "probe_error"
            )
            state, reason = State.ESCALATED, "An investigation probe failed; needs an engineer."
        self._commit(r, actor, run.events + [self._move(r, state, reason)])
        return self.view(rid)

    def approve(self, rid, actor):
        _need(actor, "approve")
        r = self.get(rid)
        self._require(r, State.AWAITING_APPROVAL)
        if actor.name == r.requester:
            raise Forbidden("Requesters cannot approve changes to their own request.")
        p = r.proposal
        if _live_approval(r, p) is not None:
            raise Precondition("An active approval already exists.")
        latest = {h["id"]: h for h in r.hypotheses}  # a re-recorded hypothesis overrides earlier records
        hyp = latest.get(p.get("hypothesis_id"))
        hyp = hyp if hyp and hyp["status"] == "confirmed" else None
        probe_of = {e["id"]: e["probe"] for e in r.evidence}
        repro = _repro_run(r)
        changed = _files_changed(p.get("diff", ""))
        decision = policy.evaluate(
            {
                "actor_name": actor.name,
                "actor_role": actor.role,
                "requester": r.requester,
                "kind": r.kind,
                "priority": r.priority,
                "hypothesis_id": hyp and hyp["id"],
                "supporting_probes": [probe_of[e] for e in (hyp or {}).get("supports", []) if e in probe_of],
                "repro_failed": bool(repro) and not repro["passed"] and not repro.get("flaky"),
                "changed_lines": sum(f["additions"] + f["deletions"] for f in changed),
                "paths": [f["path"] for f in changed],
            },
            policy.RULES,
        )
        events = [("policy_evaluated", {**decision, "proposal_id": p["proposal_id"]})]
        if not decision["allow"]:
            self._commit(r, actor, events)
            failed = [x["rule"] for x in decision["results"] if not x["passed"]]
            raise Forbidden("Approval policy denied: " + ", ".join(failed) + ".")
        provenance = {
            "proposal_id": p["proposal_id"],
            "fingerprint": p["fingerprint"],
            "hypothesis_id": hyp["id"],
            "test_run_seq": repro["seq"],
            "base": p["base"],
        }
        events.append(
            (
                "approval_granted",
                {
                    "approval_id": "APR-" + uuid.uuid4().hex[:8].upper(),
                    "proposal_id": p["proposal_id"],
                    "fingerprint": p["fingerprint"],
                    "expires_at": clock.iso(clock.now() + APPROVAL_TTL),
                    "provenance": provenance,
                },
            )
        )
        self._commit(r, actor, events)
        return self.view(rid)

    def execute(self, rid, actor, fault=False):
        _need(actor, "execute")
        r = self.get(rid)
        self._require(r, State.AWAITING_APPROVAL)
        p = r.proposal
        a = _active_approval(r, p)
        if a is None:
            raise Forbidden("No active approval for this change.")
        if clock.parse(a["expires_at"]) <= clock.now():
            raise Forbidden("The approval has expired; request a new one.")
        if not (
            a["proposal_id"] == p["proposal_id"]
            and a["fingerprint"] == p["fingerprint"] == remediation.fingerprint(p["files"])
        ):
            raise Forbidden("The change no longer matches what was approved.")
        prov = a.get("provenance")
        if prov is not None:
            repro = _repro_run(r)
            confirmed = {h["id"] for h in {x["id"]: x for x in r.hypotheses}.values() if h["status"] == "confirmed"}
            if not (
                prov["hypothesis_id"] == p.get("hypothesis_id")
                and prov["hypothesis_id"] in confirmed
                and repro is not None
                and prov["test_run_seq"] == repro["seq"]
                and prov["base"] == p["base"]
                and prov["fingerprint"] == p["fingerprint"]
            ):
                raise Forbidden("The evidence, tests or base the approval was bound to have changed.")
        stale = [rel for rel, digest in p["base"].items() if _file_sha(self.target / rel) != digest]
        if stale:
            # Escalate rather than raise: AWAITING_APPROVAL has no other way back to READY.
            self._commit(
                r,
                actor,
                [
                    (
                        "evidence_added",
                        {
                            "probe": "base_check",
                            "source": "target",
                            "kind": "stale_base",
                            "observation": f"{', '.join(stale)} changed since the proposal was made; re-investigate.",
                            "data": {"files": stale},
                        },
                    ),
                    self._move(r, State.ESCALATED, "Target changed since the proposal; approval not used."),
                ],
            )
            return self.view(rid)
        files = p["files"]
        events = [("approval_consumed", {"approval_id": a["approval_id"]})]
        if fault:
            files = remediation.broken_variant(files, next(iter(p["base"])))
            events.append(
                (
                    "evidence_added",
                    {
                        "probe": "fault_injection",
                        "source": "sandbox",
                        "kind": "fault_injection",
                        "observation": "Fault injection on: a deliberately wrong patch was tested.",
                        "data": {},
                    },
                )
            )
        trace = Run(r)
        try:
            results = [
                trace.step("Run full suite after patch", "sandbox", sandbox.run_tests, self.target, files)
                for _ in range(investigations.REPEATS)
            ]
        except PROBE_ERRORS as e:
            log.exception("Execution of %s failed", rid)
            trace.evidence("sandbox", "run_tests", f"Sandbox failed: {type(e).__name__}: {str(e)[:300]}", "probe_error")
            self._commit(
                r,
                actor,
                events + trace.events + [self._move(r, State.ESCALATED, "The sandbox run failed; needs an engineer.")],
            )
            return self.view(rid)
        runs = [x["passed"] for x in results]
        flaky = len(set(runs)) > 1
        shown = next((x for x in results if not x["passed"]), results[0])
        trace.add(
            "test_run",
            {
                "phase": "full_suite_after_patch",
                "expect": "pass",
                **shown,
                "passed": all(runs),
                "runs": runs,
                "flaky": flaky,
            },
        )
        events += trace.events
        if all(runs):
            events.append(self._move(r, State.PENDING_VALIDATION, "Full suite and reproduction pass in the sandbox."))
        elif flaky:
            events.append(self._move(r, State.ESCALATED, "Tests are flaky after the patch; not marking resolved."))
        else:
            events.append(self._move(r, State.ESCALATED, "Tests failed after the patch; not marking resolved."))
        self._commit(r, actor, events)
        return self.view(rid)

    def validate(self, rid, actor, accepted, note=""):
        r = self.get(rid)
        self._require(r, State.PENDING_VALIDATION)
        if actor.name != r.requester:
            raise Forbidden("Only the original requester can validate the outcome.")
        to = State.CLOSED if accepted else State.READY
        self._commit(
            r,
            actor,
            [
                ("outcome_validated", {"accepted": bool(accepted), "note": note or ""}),
                self._move(r, to, "Requester confirmed." if accepted else "Requester reopened; re-investigate."),
            ],
        )
        return self.view(rid)

    def retry(self, rid, actor):
        _need(actor, "retry")
        r = self.get(rid)
        self._require(r, State.ESCALATED)  # never bypass requester validation from pending_validation
        self._commit(r, actor, [self._move(r, State.READY, f"{actor.name} sent the request back for investigation.")])
        return self.view(rid)

    def generate_prd(self, rid, actor):
        _need(actor, "prd")
        r = self.get(rid)
        self._require(r, State.DISCOVERY)
        v = len(r.prds) + 1
        content = build_prd(r, v)
        data = {"version": v, "content": content}
        if r.prds:
            data["diff_from_previous"] = prd_diff(r.prds[-1]["content"], content)
        self._commit(
            r,
            actor,
            [
                ("prd_versioned", data),
                self._move(r, State.AWAITING_REVIEW, f"PRD v{v} drafted."),
            ],
        )
        return self.view(rid)

    def raise_conflict(self, rid, actor, a, b):
        r = self.get(rid)
        self._require(r, State.DISCOVERY, State.AWAITING_REVIEW)
        cid = "CNF-" + uuid.uuid4().hex[:6].upper()
        self._commit(
            r,
            actor,
            [
                ("conflict_raised", {"conflict_id": cid, "a": _text(a, "Statement A"), "b": _text(b, "Statement B")}),
                self._move(r, State.BLOCKED, "Contradictory requirements need an owner decision."),
            ],
        )
        return self.view(rid)

    def resolve_conflict(self, rid, actor, decision):
        _need(actor, "resolve_conflict")
        r = self.get(rid)
        self._require(r, State.BLOCKED)
        events = [
            ("conflict_resolved", {"conflict_id": c["conflict_id"], "decision": _text(decision, "A decision")})
            for c in r.open_conflicts()
        ]
        self._commit(
            r, actor, events + [self._move(r, State.DISCOVERY, "Owner decision recorded; PRD must be revised.")]
        )
        return self.view(rid)

    def review(self, rid, actor, approved, note=""):
        _need(actor, "review")
        r = self.get(rid)
        self._require(r, State.AWAITING_REVIEW)
        to = State.CLOSED if approved else State.DISCOVERY
        self._commit(
            r,
            actor,
            [
                ("review_recorded", {"approved": bool(approved), "note": note or ""}),
                self._move(r, to, "PRD approved." if approved else "PRD sent back for revision."),
            ],
        )
        return self.view(rid)

    def merge(self, rid, actor, into):
        """Close ``rid`` as a duplicate of ``into`` and leave a linked note on the target."""
        _need(actor, "merge")
        into = _text(into, "A target request id ('into')")
        r = self.get(rid)
        self._require(r, State.CLARIFYING, State.READY)
        if actor.role == "requester" and actor.name != r.requester:
            raise Forbidden("Only the original requester or an engineer can merge this request.")
        if into == rid:
            raise Precondition("A request cannot be merged into itself.")
        target = self.get(into)
        if target.duplicate_of:
            raise Precondition(f"{into} is itself a duplicate of {target.duplicate_of}; merge into that instead.")
        self._commit(
            r,
            actor,
            [("marked_duplicate", {"into": into}), self._move(r, State.CLOSED, f"Duplicate of {into}.")],
        )
        note = ("note_added", {"kind": "linked", "request_id": rid, "note": f"{rid} was merged into this request."})
        for _ in range(5):
            try:
                self.store.append(into, actor, [note], expected_version=self.get(into).version)
                break
            except ConcurrencyConflict:
                continue
        return self.view(rid)
