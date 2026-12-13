"""Scenario eval harness: ``python -m desk eval``.

Runs every case in ``evals/cases.json`` against a throwaway copy of ``target_app`` (LLM disabled
unless ``--llm`` is passed), then prints a scorecard: classification accuracy, terminal-state match
and evidence sufficiency. Returns non-zero if any score is below ``evals/baseline.json``.
"""

import json
import os
import shutil
import tempfile
from pathlib import Path
from typing import Optional

from ..config import ROOT
from .demos import ACTORS as A

CASES = ROOT / "evals" / "cases.json"
BASELINE = ROOT / "evals" / "baseline.json"
METRICS = ("classification_accuracy", "state_accuracy", "evidence_ok")


def _act(desk, rid, action):
    if action == "approve":
        desk.approve(rid, A["approver"])
    elif action in ("execute", "execute_fault"):
        desk.execute(rid, A["engineer"], fault=action == "execute_fault")
    elif action == "prd":
        desk.generate_prd(rid, A["engineer"])
    elif action == "conflict":
        desk.raise_conflict(
            rid,
            A["owner"],
            "Show the full payment history to every agent.",
            "Agents must never see payment history beyond 90 days.",
        )
    else:
        raise ValueError(f"unknown eval action {action}")


def run_case(case: dict) -> dict:
    from .service import Desk

    with tempfile.TemporaryDirectory(prefix="desk-eval-") as tmp:
        target = Path(tmp) / "target"
        shutil.copytree(ROOT / "target_app", target, ignore=shutil.ignore_patterns("__pycache__", "*.db"))
        desk = Desk(Path(tmp) / "desk.db", target)
        rid = desk.create(case["text"], A["requester"])["id"]
        kind_at_intake = desk.view(rid)["kind"]
        for value in case.get("answers", []):
            if desk.view(rid)["next_question"]:
                desk.answer(rid, value, A["requester"])
        error = None
        try:
            desk.investigate(rid, A["engineer"])
            for action in case.get("actions", []):
                _act(desk, rid, action)
        except Exception as e:  # recorded as a failed case, never crashes the run
            error = f"{type(e).__name__}: {e}"
        v = desk.view(rid)
    exp = case["expect"]
    return {
        "id": case["id"],
        "tags": case.get("tags", []),
        "kind": kind_at_intake,
        "state": v["state"],
        "evidence": len(v["evidence"]),
        "kind_ok": kind_at_intake == exp["kind"],
        "state_ok": v["state"] == exp["state"] and error is None,
        "evidence_ok": len(v["evidence"]) >= exp.get("min_evidence", 0),
        "error": error,
    }


def score(results: list[dict]) -> dict:
    n = len(results) or 1
    return {
        "cases": len(results),
        "classification_accuracy": round(sum(r["kind_ok"] for r in results) / n, 3),
        "state_accuracy": round(sum(r["state_ok"] for r in results) / n, 3),
        "evidence_ok": round(sum(r["evidence_ok"] for r in results) / n, 3),
    }


def main(
    cases_path: Optional[str] = None, baseline_path: Optional[str] = None, use_llm: bool = False, as_json: bool = False
) -> int:
    if not use_llm:
        os.environ["DESK_LLM"] = "off"
    cases = json.loads(Path(cases_path or CASES).read_text())["cases"]
    results = [run_case(c) for c in cases]
    card = score(results)
    baseline = json.loads(Path(baseline_path or BASELINE).read_text())
    below = [m for m in METRICS if card[m] < baseline.get(m, 0)]
    if as_json:
        print(json.dumps({"scorecard": card, "baseline": baseline, "results": results}, indent=2))
    else:
        print(f"{'case':34} {'kind':8} {'state':20} ev  ok")
        for r in results:
            ok = "PASS" if r["kind_ok"] and r["state_ok"] and r["evidence_ok"] else "FAIL"
            print(
                f"{r['id']:34} {r['kind']:8} {r['state']:20} {r['evidence']:<3} {ok}"
                + (f"  ({r['error']})" if r["error"] else "")
            )
        print()
        for m in METRICS:
            print(f"{m:26} {card[m]:.3f}  (baseline {baseline.get(m, 0):.3f})")
        print(f"\n{'BELOW BASELINE: ' + ', '.join(below) if below else 'OK: at or above baseline'}")
    return 1 if below else 0
