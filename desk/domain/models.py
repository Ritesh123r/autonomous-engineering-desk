"""Workflow states, allowed transitions, actors and the request projection."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum


class State(str, Enum):
    CLARIFYING = "clarifying"
    READY = "ready"
    AWAITING_APPROVAL = "awaiting_approval"
    PENDING_VALIDATION = "pending_validation"
    DISCOVERY = "discovery"
    AWAITING_REVIEW = "awaiting_review"
    BLOCKED = "blocked"
    RESOLVED_NO_CHANGE = "resolved_no_change"
    ESCALATED = "escalated"
    CLOSED = "closed"


S = State
# The only legal moves. Anything else is rejected by the workflow.
TRANSITIONS = {
    S.CLARIFYING: {S.READY, S.CLOSED},  # -> closed only when merged as a duplicate
    S.READY: {S.AWAITING_APPROVAL, S.RESOLVED_NO_CHANGE, S.DISCOVERY, S.ESCALATED, S.CLOSED},
    S.AWAITING_APPROVAL: {S.PENDING_VALIDATION, S.ESCALATED},
    S.PENDING_VALIDATION: {S.CLOSED, S.READY},
    S.DISCOVERY: {S.AWAITING_REVIEW, S.BLOCKED},
    S.AWAITING_REVIEW: {S.CLOSED, S.DISCOVERY, S.BLOCKED},
    S.BLOCKED: {S.DISCOVERY},
    S.ESCALATED: {S.READY},
    S.RESOLVED_NO_CHANGE: set(),
    S.CLOSED: set(),
}
TERMINAL = {s for s, nxt in TRANSITIONS.items() if not nxt}


def can_transition(src, dst):
    return State(dst) in TRANSITIONS[State(src)]


ROLES = ("requester", "engineer", "approver", "owner")


@dataclass(frozen=True)
class Actor:
    name: str
    role: str

    @classmethod
    def parse(cls, raw):
        name, _, role = (raw or "").partition(":")
        if not name.strip() or role not in ROLES:
            raise Forbidden("Actor must be 'name:role' with role one of " + ", ".join(ROLES) + ".")
        return cls(name.strip(), role)

    def __str__(self):
        return f"{self.name}:{self.role}"


class DeskError(Exception):
    status = 400


class NotFound(DeskError):
    status = 404


class Forbidden(DeskError):
    status = 403


class InvalidTransition(DeskError):
    status = 409


class Precondition(DeskError):
    status = 409


class ConcurrencyConflict(DeskError):
    status = 409


@dataclass
class Request:
    id: str
    text: str
    requester: str
    created_at: str
    state: str = S.CLARIFYING.value
    updated_at: str = ""
    version: int = 0
    kind: str = ""
    confidence: float = 0.0
    rationale: str = ""
    classifications: list = field(default_factory=list)
    facts: dict = field(default_factory=dict)
    evidence: list = field(default_factory=list)
    hypotheses: list = field(default_factory=list)
    proposals: list = field(default_factory=list)
    approvals: list = field(default_factory=list)
    test_runs: list = field(default_factory=list)
    prds: list = field(default_factory=list)
    conflicts: list = field(default_factory=list)
    reviews: list = field(default_factory=list)
    history: list = field(default_factory=list)
    priority: str = "P4"
    impact: str = "low"
    urgency: str = "low"
    plan: list = field(default_factory=list)
    steps: list = field(default_factory=list)
    decisions: list = field(default_factory=list)
    links: list = field(default_factory=list)
    duplicate_of: str | None = None
    policy_evaluations: list = field(default_factory=list)
    hypotheses_explanation: dict | None = None
    question_phrasing: dict = field(default_factory=dict)

    @property
    def proposal(self):
        return self.proposals[-1] if self.proposals else None

    def open_conflicts(self):
        return [c for c in self.conflicts if c["status"] == "open"]

    def to_dict(self):
        return asdict(self)
