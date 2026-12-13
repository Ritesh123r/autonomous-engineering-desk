"""Scenario walkthroughs driven through the same commands and permission checks as the UI.

``seed`` creates ~12 backdated requests across states, priorities and timestamps (using
:func:`desk.infra.clock.shifted`) so the inbox and metrics look alive.
"""

from datetime import timedelta

from ..domain.models import Actor
from ..infra import clock

ACTORS = {
    r: Actor(n, r) for n, r in [("alex", "requester"), ("sam", "engineer"), ("jordan", "approver"), ("casey", "owner")]
}
A = ACTORS
SCENARIOS = {
    "dashboard_bug": (
        "The collection dashboard is showing incorrect numbers.",
        [
            "Finance says the active book total is lower than the dashboard.",
            "Collections dashboard, supervisors, since 1 Dec.",
        ],
    ),
    "calling_policy": (
        "The system is not allowing agents to call customers after 7 PM. Please fix this.",
        ["7:15 PM customer local time, retail segment.", "Sales targets require evening calls."],
    ),
    "productivity": (
        "We need AI to improve agent productivity.",
        ["Collections agents during delinquency calls.", "Average handling time is 14 minutes."],
    ),
    "conflict": (
        "We need AI to improve agent productivity for collections agents.",
        ["Collections agents during delinquency calls.", "Average handling time is 14 minutes."],
    ),
    "failed_patch": (
        "The collection dashboard is showing incorrect numbers.",
        ["The total looks too high.", "Collections dashboard, supervisors."],
    ),
}


NAMES = list(SCENARIOS) + ["seed"]

BUG_ANSWERS = ["Finance says the active book total is lower than the dashboard.", "Collections dashboard, supervisors."]
# (text, answers, steps, start offset) -- steps are (action, minutes after the previous step)
SEED = [
    (
        "The collection dashboard is showing incorrect numbers.",
        BUG_ANSWERS,
        [("investigate", 12), ("approve", 35), ("execute", 5), ("validate_yes", 600)],
        timedelta(days=6, hours=3),
    ),
    (
        "The system is not allowing agents to call customers after 7 PM. Please fix this.",
        ["7:15 PM customer local time, retail segment.", "Sales targets require evening calls."],
        [("investigate", 8)],
        timedelta(days=5, hours=6),
    ),
    (
        "We need AI to improve agent productivity.",
        ["Collections agents during delinquency calls.", "Average handling time is 14 minutes."],
        [("investigate", 30), ("prd", 120), ("review_yes", 900)],
        timedelta(days=5, hours=1),
    ),
    (
        "Collections dashboard totals are wrong for supervisors.",
        BUG_ANSWERS,
        [("investigate", 20), ("approve", 50), ("execute", 4), ("validate_no", 300)],
        timedelta(days=4, hours=2),
    ),
    (
        "We need AI to improve agent productivity for collections agents.",
        ["Collections agents during delinquency calls.", "Average handling time is 14 minutes."],
        [("investigate", 25), ("prd", 60), ("conflict", 240)],
        timedelta(days=4),
    ),
    (
        "The dashboard is showing broken totals after the last release.",
        ["The total looks too high.", "Supervisors."],
        [("investigate", 15), ("approve", 20), ("execute_fault", 3)],
        timedelta(days=3, hours=4),
    ),
    (
        "Agents cannot call customers at 7:30 PM in the retail segment because of a policy block.",
        ["7:30 PM local time, retail.", "Policy CP-12 should allow it."],
        [("investigate", 40)],
        timedelta(days=2, hours=5),
    ),
    (
        "Dashboard numbers are incorrect for the north portfolio.",
        BUG_ANSWERS,
        [("investigate", 25), ("approve", 45), ("execute", 6)],
        timedelta(days=2),
    ),
    (
        "Add case prioritisation so collections agents can build a better call list.",
        ["Collections agents planning their day.", "Promise-to-pay rate is 31%."],
        [("investigate", 90)],
        timedelta(days=1, hours=2),
    ),
    (
        "The collection dashboard is showing incorrect numbers for all supervisors.",
        BUG_ANSWERS,
        [("investigate", 18)],
        timedelta(hours=20),
    ),
    (
        "Finance export shows wrong totals versus the ledger; month-end close is blocked for all users.",
        BUG_ANSWERS,
        [],
        timedelta(hours=3),
    ),
    ("Collection dashboard showing incorrect numbers again.", [], [("merge", 10)], timedelta(hours=1)),
    ("We want to improve how supervisors review call quality.", [], [], timedelta(minutes=20)),
]
REQUESTERS = ["alex", "priya", "morgan"]


def seed(desk):
    """Create backdated requests in many states. Returns the last request's view plus ``seeded`` ids."""
    base, ids = clock.now(), []
    for i, (text, answers, steps, ago) in enumerate(SEED):
        who = Actor(REQUESTERS[i % len(REQUESTERS)], "requester")
        t = base - ago
        with clock.shifted(t):
            rid = desk.create(text, who)["id"]
            for value in answers:
                if desk.view(rid)["next_question"]:
                    desk.answer(rid, value, who)
        for action, minutes in steps:
            t += timedelta(minutes=minutes)
            with clock.shifted(t):
                _seed_step(desk, rid, action, who, ids)
        ids.append(rid)
    return {**desk.view(ids[-1]), "seeded": ids}


def _seed_step(desk, rid, action, who, ids):
    if action == "investigate":
        desk.investigate(rid, A["engineer"])
    elif action == "approve":
        desk.approve(rid, A["approver"])
    elif action in ("execute", "execute_fault"):
        desk.execute(rid, A["engineer"], fault=action == "execute_fault")
    elif action in ("validate_yes", "validate_no"):
        desk.validate(rid, who, action == "validate_yes", "" if action == "validate_yes" else "Still off by a bit.")
    elif action == "prd":
        desk.generate_prd(rid, A["engineer"])
    elif action == "review_yes":
        desk.review(rid, A["owner"], True, "Pilot approved.")
    elif action == "conflict":
        desk.raise_conflict(
            rid,
            A["owner"],
            "Show the full customer payment history to every agent.",
            "Agents must never see payment history beyond 90 days.",
        )
    elif action == "merge":
        desk.merge(rid, A["engineer"], ids[-2])


def run(desk, name):
    if name == "seed":
        return seed(desk)
    text, answers = SCENARIOS[name]
    rid = desk.create(text, A["requester"])["id"]
    for value in answers:
        if desk.view(rid)["next_question"]:
            desk.answer(rid, value, A["requester"])
    desk.investigate(rid, A["engineer"])
    if name == "productivity":
        desk.generate_prd(rid, A["engineer"])
    if name == "conflict":
        desk.generate_prd(rid, A["engineer"])
        desk.raise_conflict(
            rid,
            A["owner"],
            "Show the full customer payment history to every agent.",
            "Agents must never see payment history beyond 90 days.",
        )
    if name == "failed_patch":
        desk.approve(rid, A["approver"])
        desk.execute(rid, A["engineer"], fault=True)
    return desk.view(rid)
