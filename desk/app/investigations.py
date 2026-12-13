"""Playbook investigations.

Each investigation receives a :class:`~desk.app.runs.Run`, records a plan, wraps every probe or
sandbox call as a step, and returns an Outcome (next state + reason). Events live on the run.
"""

import re
from collections import namedtuple

from ..domain.models import State
from ..infra import llm, probes, sandbox
from . import remediation

Outcome = namedtuple("Outcome", "state reason")
REPEATS = 3  # reproduction runs before the patch / full-suite runs after it (flakiness guard)


def _number(text):
    m = re.search(r"-?\d[\d,]*(?:\.\d+)?", text or "")
    return float(m.group().replace(",", "")) if m else None


def _clock(text):
    t = (text or "").lower()
    m = re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b", t)
    if m:
        h = int(m.group(1)) % 12 + (12 if m.group(3) == "pm" else 0)
        return f"{h:02d}:{m.group(2) or '00'}"
    m = re.search(r"\b([01]?\d|2[0-3]):([0-5]\d)\b", t)
    return f"{int(m.group(1)):02d}:{m.group(2)}" if m else None


def score(supports, contradicts):
    """Confidence in [0, 1]: grows with support, collapses with contradiction (Laplace-smoothed)."""
    s, c = len(supports), len(contradicts)
    return (s + 0.5) / (s + 3 * c + 1.5) * min(1.0, 0.4 + 0.2 * s) if s else 0.1 / (1 + c)


def confirmable(supports, contradicts, probe_of):
    """Confirmation needs >=2 supporting items from distinct probes and nothing contradicting."""
    return len(supports) >= 2 and len({probe_of[e] for e in supports}) >= 2 and not contradicts


def _rank_and_record(run, candidates, probe_of):
    """candidates: [(statement, supports, contradicts, basis)]. Records them ranked; returns confirmed id."""
    scored = []
    for statement, sup, con, basis in candidates:
        scored.append((score(sup, con), statement, sup, con, basis))
    scored.sort(key=lambda x: -x[0])
    confirmed = None
    for i, (conf, statement, sup, con, basis) in enumerate(scored):
        if i == 0 and confirmable(sup, con, probe_of):
            status = "confirmed"
        elif con:
            status = "rejected"
        else:
            status = "open"
        hid = run.hypothesis(statement, status, conf, sup, con, basis)
        if status == "confirmed":
            confirmed = hid
    _explain(run, scored, confirmed)
    return confirmed


def _explain(run, scored, confirmed):
    lines = [f"{s[1]} ({s[0]:.0%}; {len(s[2])} for, {len(s[3])} against)" for s in scored]
    rules = (
        "Ranked by supporting vs contradicting evidence: "
        + "; ".join(lines)
        + ". "
        + ("Top hypothesis confirmed." if confirmed else "No hypothesis met the confirmation bar.")
    )
    text = llm.text_field(
        "explain_ranking",
        "Explain in two sentences, for an engineering approver, why these hypotheses are ranked this way. "
        "Do not add facts.\n" + rules,
    )
    run.add("hypotheses_explained", {"text": text or rules, "source": "llm" if text else "rules"})


BUG_PLAN = [
    "Query ledger totals by status",
    "Run dashboard total in sandbox",
    "Search aggregation code",
    "Search application logs",
    "Draft remediation",
    "Run reproduction test before patch",
]


def investigate_bug(target, r, run):
    run_plan = BUG_PLAN
    probe_of = {}

    def ev(probe, *a, **kw):
        eid = run.evidence(probe, *a, **kw)
        probe_of[eid] = probe
        return eid

    rows = run.step(
        run_plan[0],
        "sql",
        probes.sql,
        target,
        "SELECT status, COUNT(*) AS accounts, SUM(amount) AS amount FROM accounts GROUP BY status ORDER BY status",
    )
    all_total = sum(x["amount"] for x in rows)
    active = next((x["amount"] for x in rows if x["status"] == "active"), 0)
    e_sql = ev(
        "sql",
        "ledger.accounts by status",
        "; ".join(f"{x['status']}: {x['accounts']} accounts, {x['amount']}" for x in rows)
        + f". Active-only total {active}; all-status total {all_total}.",
        "observed_data",
        {"rows": rows},
    )
    shown = run.step(run_plan[1], "sandbox", sandbox.call, target, "dashboard", "collection_total", ["data/ledger.db"])
    e_run = ev(
        "runtime",
        "dashboard.collection_total()",
        f"The dashboard currently returns {shown}.",
        "observed_behaviour",
        {"value": shown},
    )
    hits = run.step(run_plan[2], "code_search", probes.code_search, target, r"SUM\(amount\)")
    e_code = [
        ev("code", f"{h['file']}:{h['line']}", f"Aggregation query: {h['text']}", "observed_code", h) for h in hits
    ]
    logs = run.step(run_plan[3], "log_search", probes.log_search, target, ("dashboard", "collection"))
    e_log = None
    if logs:
        e_log = ev(
            "logs",
            "logs/app.log",
            f"{len(logs)} related warning/error line(s). Latest: {logs[-1]}",
            "log",
            {"lines": logs[-5:]},
        )
    expected = _number(r.facts.get("expected"))
    e_req = None
    if expected is not None:
        verdict = "matches" if expected == active else "does not match"
        e_req = ev(
            "requester",
            "facts.expected",
            f"Requester expects {expected:g}; this {verdict} the active-only total {active}.",
            "context",
        )

    unfiltered = [h for h, _ in zip(hits, e_code) if "status" not in h["text"].lower()]
    unfiltered_ids = [eid for h, eid in zip(hits, e_code) if "status" not in h["text"].lower()]
    filtered_ids = [eid for h, eid in zip(hits, e_code) if "status" in h["text"].lower()]
    log_text = " ".join(logs).lower()

    # H: non-active accounts included
    sup, con = [], []
    (sup if active != all_total else con).append(e_sql)
    (sup if shown == all_total and shown != active else con).append(e_run)
    sup += unfiltered_ids
    con += filtered_ids
    if e_log and "status_filter=none" in log_text:
        sup.append(e_log)
    if e_req and expected == active:
        sup.append(e_req)
    h_status = (
        "Non-active (cancelled/settled) accounts are included in the dashboard total.",
        sup,
        con,
        f"Dashboard returns {shown}; all-status total {all_total}; active-only {active}; "
        f"{len(unfiltered_ids)} aggregation(s) without a status filter.",
    )
    # H: stale cache / data lag
    sup2, con2 = [], []
    if e_log and re.search(r"cache|stale|lag", log_text):
        sup2.append(e_log)
    if shown in (all_total, active):
        con2.append(e_run)  # the value is computed live from the current ledger
    if e_log and "recomputed" in log_text:
        con2.append(e_log)
    h_cache = (
        "A stale cache or data lag makes the dashboard disagree with the ledger.",
        sup2,
        con2,
        "The runtime value is recomputed from the live ledger on every call.",
    )
    # H: portfolio filter wrong
    sup3, con3 = [], []
    if shown == all_total:
        con3.append(e_run)  # no portfolio filter applied, yet the value equals the whole ledger
    h_portfolio = (
        "The portfolio filter selects the wrong accounts.",
        sup3,
        con3,
        "The unfiltered total equals the whole-ledger total, so the portfolio filter is not involved.",
    )
    confirmed = _rank_and_record(run, [h_status, h_cache, h_portfolio], probe_of)

    if not confirmed or not unfiltered:
        return Outcome(State.ESCALATED, "Could not confirm a root cause from evidence; needs an engineer.")
    proposal = run.step(
        run_plan[4],
        "remediation",
        remediation.missing_status_filter,
        target,
        unfiltered[0]["file"],
        active,
        r.id,
        summary=lambda p: p["summary"] if p else "no safe remediation",
    )
    if proposal is None:
        return Outcome(State.ESCALATED, "Root cause confirmed but no safe automatic remediation applies.")
    overlay = {k: v for k, v in proposal["files"].items() if k.startswith("test_repro")}
    results = [
        run.step(run_plan[5], "sandbox", sandbox.run_tests, target, overlay, only=proposal["test_module"])
        for _ in range(REPEATS)
    ]
    runs = [x["passed"] for x in results]
    flaky = len(set(runs)) > 1
    failing = next((x for x in results if not x["passed"]), results[0])
    run.add(
        "test_run",
        {
            "phase": "reproduction_before_patch",
            "expect": "fail",
            **failing,
            "passed": any(runs),
            "runs": runs,
            "flaky": flaky,
        },
    )
    if flaky:
        return Outcome(State.ESCALATED, "Reproduction test is flaky (mixed results across runs); not trusted.")
    if any(runs):
        return Outcome(
            State.ESCALATED, "Reproduction test passes on unpatched code, so it does not capture the defect."
        )
    run.add("change_proposed", {**proposal, "hypothesis_id": confirmed})
    return Outcome(State.AWAITING_APPROVAL, "Root cause confirmed and reproduced; patch awaits approval.")


POLICY_PLAN = ["Read calling-hours policy", "Read dialer config", "Search blocked-call logs"]


def investigate_policy(target, r, run):
    pol = run.step(
        POLICY_PLAN[0],
        "read_json",
        probes.read_json,
        target,
        "policy/calling_hours.json",
        summary=lambda p: f"{p['policy_id']} §{p['section']}",
    )
    cfg = run.step(
        POLICY_PLAN[1],
        "read_json",
        probes.read_json,
        target,
        "config/dialer.json",
        summary=lambda c: f"{c['call_start']}-{c['call_cutoff']}",
    )
    e_pol = run.evidence("policy", f"{pol['policy_id']} §{pol['section']}", pol["text"], "authoritative_policy", pol)
    e_cfg = run.evidence(
        "config",
        "config/dialer.json",
        f"Dialer allows {cfg['call_start']}–{cfg['call_cutoff']} ({cfg['timezone_mode']}).",
        "configuration",
        cfg,
    )
    blocked = run.step(POLICY_PLAN[2], "log_search", probes.log_search, target, ("calling_window",), levels=("INFO",))
    e_log = None
    if blocked:
        e_log = run.evidence("logs", "logs/app.log", f"Blocked attempt: {blocked[-1]}", "log", {"lines": blocked[-5:]})
    reported = _clock(" ".join([r.text, *r.facts.values()]))
    inside = reported is not None and pol["window_start"] <= reported < pol["window_end"]
    e_req = None
    if reported:
        e_req = run.evidence(
            "requester",
            "reported time",
            f"Reported time {reported} is {'inside' if inside else 'outside'} the permitted window.",
            "context",
        )
    aligned = (
        cfg["call_cutoff"] == pol["window_end"]
        and cfg["call_start"] == pol["window_start"]
        and cfg["timezone_mode"] == pol["timezone"]
    )
    probe_of = {e_pol: "policy", e_cfg: "config", e_log: "logs", e_req: "requester"}
    intended = "The block is intentional and required by policy."
    if aligned and not inside:
        sup = [x for x in (e_pol, e_cfg, e_req, e_log) if x]
        _rank_and_record(
            run,
            [
                (intended, sup, [], "Config matches the policy and the reported time is outside the window."),
                ("The dialer config diverges from the approved policy.", [], [e_cfg], "Config equals the policy."),
            ],
            probe_of,
        )
        return Outcome(
            State.RESOLVED_NO_CHANGE,
            f"Calls after {pol['window_end']} are blocked by {pol['policy_id']}; no bypass is permitted.",
        )
    why = (
        "Dialer config diverges from the approved policy."
        if not aligned
        else "Calls blocked inside the permitted window; config does not explain it."
    )
    run.add(
        "classified",
        {
            "kind": "bug",
            "confidence": 0.8,
            "matched": [],
            "source": "rules",
            "rationale": "Reclassified after investigation: " + why,
        },
    )
    sup = [x for x in ((e_pol, e_cfg) if not aligned else (e_req, e_pol)) if x]
    _rank_and_record(
        run,
        [
            (why, sup, [], "Policy and config/reported time compared directly."),
            (intended, [], [e_cfg if not aligned else e_req], "The evidence contradicts an intentional block."),
        ],
        probe_of,
    )
    return Outcome(State.ESCALATED, why + " Changes to compliance controls need the compliance owner.")


FEATURE_PLAN = ["Read capability inventory"]


def investigate_feature(target, r, run):
    data = run.step(
        FEATURE_PLAN[0],
        "read_json",
        probes.read_json,
        target,
        "knowledge/capabilities.json",
        summary=lambda d: "agent_workspace capabilities",
    )
    cap = data["agent_workspace"]
    run.evidence("knowledge", "capabilities: present", ", ".join(cap["has"]), "knowledge", {"has": cap["has"]})
    run.evidence("knowledge", "capabilities: missing", ", ".join(cap["lacks"]), "knowledge", {"lacks": cap["lacks"]})
    run.evidence(
        "knowledge",
        "metrics available",
        ", ".join(cap["metrics_available"]),
        "knowledge",
        {"metrics": cap["metrics_available"]},
    )
    return Outcome(State.DISCOVERY, "Discovery evidence gathered; a PRD can be drafted.")


INVESTIGATIONS = {"bug": investigate_bug, "policy": investigate_policy, "feature": investigate_feature}
PLANS = {"bug": BUG_PLAN, "policy": POLICY_PLAN, "feature": FEATURE_PLAN}

OPTION_NOTES = {
    "conversation summarisation": (
        ["Cuts after-call note time", "Uses existing call transcripts"],
        ["Summary accuracy must be QA-checked"],
    ),
    "case prioritisation": (["Focuses agents on likely payers"], ["Needs a scoring model and fairness review"]),
    "next-best-action suggestions": (["Guides newer agents in-call"], ["Risk of over-reliance; needs guardrails"]),
}


def build_prd(r, version):
    lacks = next((e["data"].get("lacks") for e in r.evidence if "lacks" in e["data"]), [])
    metrics = next((e["data"].get("metrics") for e in r.evidence if "metrics" in e["data"]), [])
    base = _number(r.facts.get("baseline"))
    target = (
        f"Reduce to {base * 0.9:g} (−10%) in a 4-week pilot without lowering QA score."
        if base
        else "Agree a numeric baseline before the pilot."
    )
    metric_name = metrics[0].capitalize() if metrics else "Primary outcome metric"
    decision_of = {d["conflict_id"]: d["id"] for d in r.decisions}
    constraints = [
        {"text": c["decision"], "decision_id": decision_of.get(c["conflict_id"])}
        for c in r.conflicts
        if c["status"] == "resolved"
    ]
    options = []
    for x in lacks:
        pros, cons = OPTION_NOTES.get(x, (["Fills a known capability gap"], ["Effort not yet estimated"]))
        options.append({"title": x[:1].upper() + x[1:], "pros": list(pros), "cons": list(cons)})
    problem = r.text
    drafted = llm.text_field(
        "draft_problem",
        "Rewrite this product request as a two-sentence problem statement. Do not invent numbers.\n"
        f"Request: {r.text}\nUsers: {r.facts.get('users', 'unknown')}\nBaseline: {r.facts.get('baseline', 'unknown')}",
    )
    return {
        "version": version,
        "problem": drafted or problem,
        "users": r.facts.get("users", "Unconfirmed"),
        "baseline": r.facts.get("baseline", "Unconfirmed"),
        "goals": [f"Improve {metric_name.lower()} for {r.facts.get('users', 'the target users')}."],
        "non_goals": ["Changing calling-hours policy or other compliance controls.", "Replacing agents' judgement."],
        "options": options,
        "success_metrics": [
            {"metric": metric_name, "baseline": f"{base:g}" if base else "Unconfirmed", "target": target}
        ],
        "success_metric": target,
        "available_metrics": metrics,
        "constraints": constraints,
        "risks": ["Model output quality varies; pilot with QA review.", "Agents may distrust suggestions."],
        "open_questions": [f"{c['a']} vs {c['b']}" for c in r.open_conflicts()] or ["Which option to pilot first?"],
        "evidence_refs": [e["id"] for e in r.evidence if e["probe"] == "knowledge"],
        "source": "llm" if drafted else "rules",
    }


def prd_diff(old: dict, new: dict):
    """Top-level keys whose values changed (version/source excluded)."""
    keys = (set(old) | set(new)) - {"version", "source"}
    return sorted(k for k in keys if old.get(k) != new.get(k))
