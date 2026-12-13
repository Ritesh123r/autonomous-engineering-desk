import itertools
from unittest import mock

from desk.app import investigations
from desk.app.demos import ACTORS as A
from desk.infra import sandbox

from .helpers import DeskCase

BUG = "The collection dashboard is showing incorrect numbers."


class TraceTests(DeskCase):
    def test_plan_and_steps_wrap_every_probe(self):
        r = self.desk.view(self.bug_awaiting_approval())
        self.assertEqual([p["status"] for p in r["plan"]], ["done"] * len(investigations.BUG_PLAN))
        tools = [s["tool"] for s in r["steps"]]
        self.assertEqual(tools.count("sandbox"), 1 + investigations.REPEATS)
        self.assertTrue({"sql", "code_search", "log_search", "remediation"} <= set(tools))
        for s in r["steps"]:
            self.assertEqual(s["status"], "done")
            self.assertIsInstance(s["duration_ms"], int)
            self.assertTrue(s["started_at"] and s["finished_at"])
        self.assertEqual([e["id"] for e in r["evidence"]], [f"E{i + 1}" for i in range(len(r["evidence"]))])

    def test_execute_records_suite_steps(self):
        rid = self.bug_awaiting_approval()
        self.desk.approve(rid, A["approver"])
        r = self.desk.execute(rid, A["engineer"])
        suite = [s for s in r["steps"] if s["name"] == "Run full suite after patch"]
        self.assertEqual(len(suite), investigations.REPEATS)
        self.assertEqual(r["test_runs"][-1]["runs"], [True] * investigations.REPEATS)
        self.assertFalse(r["test_runs"][-1]["flaky"])

    def test_failed_step_is_marked_and_escalates(self):
        rid = self.ready(BUG)
        with mock.patch("desk.infra.sandbox.call", side_effect=RuntimeError("boom")):
            r = self.desk.investigate(rid, A["engineer"])
        self.assertEqual(r["state"], "escalated")
        failed = [s for s in r["steps"] if s["status"] == "failed"]
        self.assertEqual(len(failed), 1)
        self.assertIn("boom", failed[0]["error"])
        statuses = {p["title"]: p["status"] for p in r["plan"]}
        self.assertEqual(statuses["Run dashboard total in sandbox"], "failed")
        self.assertEqual(statuses["Search aggregation code"], "skipped")


class HypothesisTests(DeskCase):
    def test_ranked_hypotheses_cite_evidence(self):
        r = self.desk.view(self.bug_awaiting_approval())
        hs = r["hypotheses"]
        self.assertGreaterEqual(len(hs), 2)
        self.assertEqual([h["id"] for h in hs], [f"H{i + 1}" for i in range(len(hs))])
        self.assertEqual(sorted((h["confidence"] for h in hs), reverse=True), [h["confidence"] for h in hs])
        top = hs[0]
        self.assertEqual(top["status"], "confirmed")
        ids = {e["id"]: e["probe"] for e in r["evidence"]}
        self.assertGreaterEqual(len({ids[e] for e in top["supports"]}), 2)
        self.assertTrue(all(h["status"] == "rejected" and h["contradicts"] for h in hs[1:]))
        self.assertEqual(r["proposals"][-1]["hypothesis_id"], top["id"])
        self.assertEqual(r["hypotheses_explanation"]["source"], "rules")

    def test_confirmation_needs_two_distinct_probes(self):
        probe_of = {"E1": "sql", "E2": "sql", "E3": "code"}
        self.assertFalse(investigations.confirmable(["E1", "E2"], [], probe_of))
        self.assertFalse(investigations.confirmable(["E1", "E3"], ["E2"], probe_of))
        self.assertTrue(investigations.confirmable(["E1", "E3"], [], probe_of))

    def test_flaky_reproduction_escalates(self):
        real = sandbox.run_tests
        flips = itertools.cycle([False, True, False])

        def flaky(target, overlay=None, only=None, timeout=60):
            out = real(target, overlay, only, timeout)
            return {**out, "passed": next(flips)} if only else out

        rid = self.ready(BUG)
        with mock.patch("desk.infra.sandbox.run_tests", side_effect=flaky):
            r = self.desk.investigate(rid, A["engineer"])
        self.assertEqual(r["state"], "escalated")
        self.assertTrue(r["test_runs"][-1]["flaky"])
        self.assertEqual(r["test_runs"][-1]["runs"], [False, True, False])
        self.assertEqual(r["proposals"], [])

    def test_flaky_suite_after_patch_escalates(self):
        rid = self.bug_awaiting_approval()
        self.desk.approve(rid, A["approver"])
        real, flips = sandbox.run_tests, itertools.cycle([True, False, True])
        with mock.patch(
            "desk.infra.sandbox.run_tests", side_effect=lambda *a, **k: {**real(*a, **k), "passed": next(flips)}
        ):
            r = self.desk.execute(rid, A["engineer"])
        self.assertEqual(r["state"], "escalated")
        self.assertTrue(r["test_runs"][-1]["flaky"])
