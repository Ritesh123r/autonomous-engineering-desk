"""Approval policy as data.

``RULES`` is a declarative table; :func:`evaluate` is a pure function that runs every rule against an
approval context and returns ``{allow, policy_version, results}``. The service records the result as a
``policy_evaluated`` event on every approval attempt (an OPA-style decision log without OPA).

Context keys: ``actor_name, actor_role, requester, kind, priority, changed_lines, paths,
supporting_probes`` (probes of the evidence that supports the confirmed hypothesis, one per item),
``hypothesis_id`` and ``repro_failed`` (bool: the reproduction failed on every pre-patch run).
"""

from fnmatch import fnmatch
from typing import Callable

POLICY_VERSION = "2026-12-01"

RULES: list[dict] = [
    {
        "id": "approver-role",
        "type": "role_in",
        "roles": {"*": ["approver"]},
        "description": "Only approvers may approve changes.",
    },
    {
        "id": "separation-of-duties",
        "type": "not_requester",
        "description": "The requester cannot approve their own change.",
    },
    {
        "id": "confirmed-hypothesis",
        "type": "has_hypothesis",
        "description": "A change must be linked to a confirmed hypothesis.",
    },
    {
        "id": "evidence-count",
        "type": "min_evidence",
        "min": {"bug": 2, "*": 1},
        "distinct_probes": 2,
        "description": "The confirmed hypothesis needs >=2 supporting evidence items from distinct probes.",
    },
    {
        "id": "reproduction",
        "type": "repro_failed",
        "description": "The reproduction test must fail on every pre-patch run.",
    },
    {
        "id": "max-diff-size",
        "type": "max_changed_lines",
        "max": 80,
        "description": "Automatic changes are limited to 80 changed lines.",
    },
    {
        "id": "protected-paths",
        "type": "forbid_paths",
        "patterns": ["config/*", "policy/*", "*.json", "*secret*"],
        "description": "Config, policy and secret files cannot be changed through the desk.",
    },
]


def _for_kind(table: dict, kind: str):
    return table.get(kind, table.get("*"))


def _role_in(rule, ctx):
    roles = _for_kind(rule["roles"], ctx["kind"]) or []
    return ctx["actor_role"] in roles, f"role {ctx['actor_role']}; allowed {', '.join(roles)}"


def _not_requester(rule, ctx):
    return ctx["actor_name"] != ctx["requester"], f"approver {ctx['actor_name']}, requester {ctx['requester']}"


def _has_hypothesis(rule, ctx):
    return bool(ctx.get("hypothesis_id")), f"hypothesis {ctx.get('hypothesis_id') or 'none'}"


def _min_evidence(rule, ctx):
    probes = ctx.get("supporting_probes") or []
    need, distinct = _for_kind(rule["min"], ctx["kind"]), len(set(probes))
    ok = len(probes) >= need and distinct >= min(rule["distinct_probes"], need)
    return ok, f"{len(probes)} supporting item(s) from {distinct} probe(s); need {need}"


def _repro_failed(rule, ctx):
    return bool(ctx.get("repro_failed")), "reproduction failed before patch" if ctx.get(
        "repro_failed"
    ) else "no failing reproduction"


def _max_changed_lines(rule, ctx):
    n = ctx.get("changed_lines", 0)
    return n <= rule["max"], f"{n} changed line(s); max {rule['max']}"


def _forbid_paths(rule, ctx):
    bad = [p for p in ctx.get("paths", []) if any(fnmatch(p, pat) for pat in rule["patterns"])]
    return not bad, ("protected: " + ", ".join(bad)) if bad else "no protected paths"


EVALUATORS: dict[str, Callable] = {
    "role_in": _role_in,
    "not_requester": _not_requester,
    "has_hypothesis": _has_hypothesis,
    "min_evidence": _min_evidence,
    "repro_failed": _repro_failed,
    "max_changed_lines": _max_changed_lines,
    "forbid_paths": _forbid_paths,
}


def evaluate(ctx: dict, rules: list[dict] = RULES) -> dict:
    results = []
    for rule in rules:
        passed, detail = EVALUATORS[rule["type"]](rule, ctx)
        results.append(
            {"rule": rule["id"], "description": rule["description"], "passed": bool(passed), "detail": detail}
        )
    return {"allow": all(r["passed"] for r in results), "policy_version": POLICY_VERSION, "results": results}
