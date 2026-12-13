import json

from desk.app.demos import ACTORS as A
from desk.domain.models import Forbidden

from .helpers import DeskCase

CALL = "The system is not allowing agents to call customers after 7 PM. Please fix this."
FEATURE = "We need AI to improve agent productivity."


class PolicyTests(DeskCase):
    def test_policy_block_is_upheld(self):
        rid = self.ready(CALL, ["7:15 PM customer local time", "sales targets"])
        r = self.desk.investigate(rid, A["engineer"])
        self.assertEqual((r["kind"], r["state"]), ("policy", "resolved_no_change"))
        self.assertTrue(any(e["kind"] == "authoritative_policy" for e in r["evidence"]))

    def test_config_drift_reclassifies_and_escalates(self):
        cfg = self.target / "config" / "dialer.json"
        cfg.write_text(json.dumps({"call_cutoff": "18:00", "call_start": "08:00", "timezone_mode": "customer_local"}))
        rid = self.ready(CALL, ["6:30 PM local", "policy CP-12"])
        r = self.desk.investigate(rid, A["engineer"])
        self.assertEqual((r["kind"], r["state"]), ("bug", "escalated"))
        self.assertEqual(len(r["classifications"]), 2)


class ProductTests(DeskCase):
    def test_prd_conflict_and_review(self):
        rid = self.ready(FEATURE, ["Collections agents", "Average handling time is 14 minutes"])
        self.assertEqual(self.desk.investigate(rid, A["engineer"])["state"], "discovery")
        with self.assertRaises(Forbidden):
            self.desk.generate_prd(rid, A["requester"])
        r = self.desk.generate_prd(rid, A["engineer"])
        self.assertIn("12.6", r["prds"][0]["content"]["success_metric"])
        r = self.desk.raise_conflict(rid, A["owner"], "Show full history", "Never show history")
        self.assertEqual(r["state"], "blocked")
        with self.assertRaises(Forbidden):
            self.desk.resolve_conflict(rid, A["engineer"], "x")
        self.desk.resolve_conflict(rid, A["owner"], "Show 90 days of history only.")
        r = self.desk.generate_prd(rid, A["engineer"])
        self.assertEqual(
            r["prds"][-1]["content"]["constraints"], [{"text": "Show 90 days of history only.", "decision_id": "D1"}]
        )
        self.assertEqual(self.desk.review(rid, A["owner"], True)["state"], "closed")


class ReplayTests(DeskCase):
    def test_state_is_rebuilt_from_events(self):
        rid = self.bug_awaiting_approval()
        from desk.domain.projection import fold

        self.assertEqual(fold(self.desk.store.load(rid)).state, self.desk.view(rid)["state"])
        self.assertEqual(
            [h["seq"] for h in self.desk.view(rid)["history"]], sorted(h["seq"] for h in self.desk.view(rid)["history"])
        )

    def test_all_demos_reach_expected_states(self):
        from desk.app import demos

        expected = {
            "dashboard_bug": "awaiting_approval",
            "calling_policy": "resolved_no_change",
            "productivity": "awaiting_review",
            "conflict": "blocked",
            "failed_patch": "escalated",
        }
        for name, state in expected.items():
            self.assertEqual(demos.run(self.desk, name)["state"], state, name)
