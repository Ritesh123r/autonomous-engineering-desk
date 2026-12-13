import sqlite3
from datetime import timedelta
from unittest import mock

from desk.app.demos import ACTORS as A
from desk.domain.models import Forbidden, InvalidTransition, Precondition
from desk.infra import clock

from .helpers import DeskCase


class BugFlowTests(DeskCase):
    def test_classify_and_clarify(self):
        r = self.desk.create("The collection dashboard is showing incorrect numbers.", A["requester"])
        self.assertEqual((r["kind"], r["state"]), ("bug", "clarifying"))
        self.assertEqual(r["next_question"]["key"], "expected")
        with self.assertRaises(InvalidTransition):
            self.desk.investigate(r["id"], A["engineer"])

    def test_investigation_uses_real_evidence_and_proposes_patch(self):
        r = self.desk.view(self.bug_awaiting_approval())
        self.assertEqual(r["state"], "awaiting_approval")
        probes = {e["probe"] for e in r["evidence"]}
        self.assertTrue({"sql", "runtime", "code", "logs"} <= probes)
        self.assertEqual(r["hypotheses"][0]["status"], "confirmed")  # ranked first
        self.assertIn("status = 'active'", r["proposals"][-1]["diff"])
        before = r["test_runs"][0]
        self.assertEqual(before["phase"], "reproduction_before_patch")
        self.assertFalse(before["passed"])

    def test_full_happy_path_never_touches_target(self):
        original = (self.target / "dashboard.py").read_text()
        rid = self.bug_awaiting_approval()
        self.desk.approve(rid, A["approver"])
        r = self.desk.execute(rid, A["engineer"])
        self.assertEqual(r["state"], "pending_validation")
        self.assertTrue(r["test_runs"][-1]["passed"])
        self.assertEqual((self.target / "dashboard.py").read_text(), original)
        with self.assertRaises(Forbidden):
            self.desk.validate(rid, A["engineer"], True)
        self.assertEqual(self.desk.validate(rid, A["requester"], True)["state"], "closed")

    def test_reopen_returns_to_ready(self):
        rid = self.bug_awaiting_approval()
        self.desk.approve(rid, A["approver"])
        self.desk.execute(rid, A["engineer"])
        self.assertEqual(self.desk.validate(rid, A["requester"], False)["state"], "ready")

    def test_role_rules(self):
        rid = self.bug_awaiting_approval()
        with self.assertRaises(Forbidden):
            self.desk.approve(rid, A["engineer"])
        with self.assertRaises(Forbidden):  # approver who is also the requester
            from desk.domain.models import Actor

            self.desk.approve(rid, Actor("alex", "approver"))
        with self.assertRaises(Forbidden):
            self.desk.execute(rid, A["engineer"])  # no approval yet

    def test_approval_cannot_be_reused_or_doubled(self):
        rid = self.bug_awaiting_approval()
        self.desk.approve(rid, A["approver"])
        with self.assertRaises(Precondition):
            self.desk.approve(rid, A["approver"])
        self.desk.execute(rid, A["engineer"])
        with self.assertRaises(InvalidTransition):
            self.desk.execute(rid, A["engineer"])

    def test_expired_approval_rejected(self):
        rid = self.bug_awaiting_approval()
        self.desk.approve(rid, A["approver"])
        later = clock.now() + timedelta(hours=1)
        with mock.patch("desk.infra.clock.now", return_value=later), self.assertRaises(Forbidden):
            self.desk.execute(rid, A["engineer"])

    def test_tampered_proposal_rejected(self):
        rid = self.bug_awaiting_approval()
        self.desk.approve(rid, A["approver"])
        with sqlite3.connect(self.tmp / "desk.db") as c:
            with self.assertRaises(sqlite3.DatabaseError):  # append-only triggers
                c.execute("UPDATE events SET data='{}' WHERE type='change_proposed'")
            c.execute("DROP TRIGGER events_no_update")
            c.execute("UPDATE events SET data=replace(data, 'status = ''active''', '1=1') WHERE type='change_proposed'")
        with self.assertRaises(Forbidden):
            self.desk.execute(rid, A["engineer"])

    def test_stale_target_rejected(self):
        rid = self.bug_awaiting_approval()
        self.desk.approve(rid, A["approver"])
        p = self.target / "dashboard.py"
        p.write_text(p.read_text() + "\n# edited\n")
        self.assertEqual(self.desk.execute(rid, A["engineer"])["state"], "escalated")

    def test_failed_patch_escalates_then_retries(self):
        rid = self.bug_awaiting_approval()
        self.desk.approve(rid, A["approver"])
        r = self.desk.execute(rid, A["engineer"], fault=True)
        self.assertEqual(r["state"], "escalated")
        self.assertFalse(r["test_runs"][-1]["passed"])
        self.assertEqual(self.desk.retry(rid, A["engineer"])["state"], "ready")

    def test_already_fixed_code_is_not_reproduced(self):
        p = self.target / "dashboard.py"
        p.write_text(
            p.read_text()
            .replace('FROM accounts"', "FROM accounts WHERE status = 'active'\"")
            .replace('" WHERE portfolio', '" AND portfolio')
        )
        rid = self.ready("The collection dashboard is showing incorrect numbers.")
        r = self.desk.investigate(rid, A["engineer"])
        self.assertEqual(r["state"], "escalated")
        self.assertNotIn("confirmed", {h["status"] for h in r["hypotheses"]})
