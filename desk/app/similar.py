"""Duplicate / similar-request detection: stdlib TF-IDF with cosine similarity over request texts."""

import math
import re
from collections import Counter

_STOP = (
    "a an and are as at be been but by for from has have i in is it its of on or our please that the this to "
    "was we were will with you your can not no so do does me my they them there their"
)
STOPWORDS = frozenset(_STOP.split())
SYNONYMS = {
    "incorrect": "wrong",
    "totals": "total",
    "numbers": "number",
    "figures": "number",
    "showing": "show",
    "shows": "show",
    "accounts": "account",
    "calls": "call",
    "calling": "call",
    "agents": "agent",
}
THRESHOLD = 0.35


def tokens(text: str) -> list[str]:
    words = re.findall(r"[a-z0-9]+", (text or "").lower())
    return [SYNONYMS.get(w, w) for w in words if w not in STOPWORDS and len(w) > 1]


def _vectors(docs: dict[str, str]) -> dict[str, dict[str, float]]:
    tf = {k: Counter(tokens(v)) for k, v in docs.items()}
    df = Counter(t for c in tf.values() for t in c)
    n = len(docs)
    vecs = {}
    for k, c in tf.items():
        v = {t: cnt * (math.log((1 + n) / (1 + df[t])) + 1) for t, cnt in c.items()}
        norm = math.sqrt(sum(x * x for x in v.values())) or 1.0
        vecs[k] = {t: x / norm for t, x in v.items()}
    return vecs


def cosine(a: dict[str, float], b: dict[str, float]) -> float:
    if len(a) > len(b):
        a, b = b, a
    return sum(x * b.get(t, 0.0) for t, x in a.items())


def rank(query_id: str, docs: dict[str, str], k: int = 3, threshold: float = THRESHOLD) -> list[tuple[str, float]]:
    """Top-k (id, score) of other docs most similar to ``docs[query_id]`` with score >= threshold."""
    if query_id not in docs:
        return []
    vecs = _vectors(docs)
    q = vecs[query_id]
    scored = [(other, round(cosine(q, v), 3)) for other, v in vecs.items() if other != query_id]
    scored = [s for s in scored if s[1] >= threshold]
    return sorted(scored, key=lambda s: (-s[1], s[0]))[:k]
