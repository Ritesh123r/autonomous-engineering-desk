"""Classification and the facts each request type needs before investigation."""

import re
from collections import namedtuple

Fact = namedtuple("Fact", "key question")

PLAYBOOKS = {
    "bug": [
        Fact("expected", "What value or behaviour did you expect, and where did you see the wrong one?"),
        Fact("scope", "Which screen or report, which users, and since when?"),
    ],
    "policy": [
        Fact("when", "At what local time, and for which customer timezone or segment, were calls blocked?"),
        Fact("expectation", "Which policy or business rule do you believe should allow the call?"),
    ],
    "feature": [
        Fact("users", "Which roles will use this, and in which part of their workflow?"),
        Fact("baseline", "How is this measured today, and what is the current baseline?"),
    ],
}

SIGNALS = {
    "bug": [
        (r"\bincorrect\b", 3),
        (r"\bwrong\b", 3),
        (r"\berrors?\b", 2),
        (r"\bbroken\b", 3),
        (r"\bbug\b", 3),
        (r"mismatch", 2),
        (r"\bshowing\b", 1),
        (r"\bnumbers?\b", 1),
        (r"\bdashboard\b", 1),
    ],
    "policy": [
        (r"not allow", 3),
        (r"\bblock(ed|s)?\b", 2),
        (r"restrict", 2),
        (r"after \d{1,2}\s*(pm|am)", 2),
        (r"complian", 3),
        (r"\bpolic(y|ies)\b", 3),
        (r"calling hours", 3),
        (r"\bcalls?\b", 1),
        (r"timezone", 1),
    ],
    "feature": [
        (r"\bneed\b", 2),
        (r"\bbuild\b", 2),
        (r"\bwant\b", 2),
        (r"\bimprove\b", 2),
        (r"\bfeature\b", 3),
        (r"\badd\b", 1),
        (r"\bai\b", 2),
        (r"automat", 2),
    ],
}


def classify(text):
    t = text.lower()
    scores, matched = {}, {}
    for kind, rules in SIGNALS.items():
        hits = [p for p, _ in rules if re.search(p, t)]
        matched[kind] = hits
        scores[kind] = sum(w for p, w in rules if p in hits)
    total = sum(scores.values())
    kind = max(scores, key=scores.get)
    if not total:
        return {
            "kind": "feature",
            "confidence": 0.3,
            "matched": [],
            "rationale": "No strong signal; treated as a product request until context says otherwise.",
        }
    confidence = round(min(0.95, scores[kind] / total * min(1.0, scores[kind] / 5)), 2)
    return {
        "kind": kind,
        "confidence": confidence,
        "matched": matched[kind],
        "rationale": f"Matched {kind} signals ({', '.join(matched[kind])}); score {scores[kind]} of {total}.",
    }


def missing_facts(kind, facts):
    return [f for f in PLAYBOOKS.get(kind, []) if f.key not in facts]
