import subprocess
from datetime import timedelta
from unittest import mock

from desk.app.demos import ACTORS as A
from desk.domain.models import Forbidden, Precondition
from desk.infra import clock

from .helpers import DeskCase


class RegressionTests(DeskCase):
    def test_expired_approval_can_be_replaced(self):
        rid = self.bug_awaiting_approval()
        self.desk.approve(rid, A["approver"])
        later = clock.now() + timedelta(hours=1)
        with mock.patch("desk.infra.clock.now", return_value=later):
            with self.assertRaises(Forbidden):
                self.desk.execute(rid, A["engineer"])
            self.desk.approve(rid, A["approver"])
            self.assertEqual(self.desk.execute(rid, A["engineer"])["state"], "pending_validation")

    def test_stale_target_escalates_so_request_is_recoverable(self):
        rid = self.bug_awaiting_approval()
        self.desk.approve(rid, A["approver"])
        p = self.target / "dashboard.py"
        p.write_text(p.read_text() + "\n# edited\n")
        r = self.desk.execute(rid, A["engineer"])
        self.assertEqual(r["state"], "escalated")
        self.assertEqual(r["evidence"][-1]["kind"], "stale_base")
        self.assertEqual(self.desk.retry(rid, A["engineer"])["state"], "ready")

    def test_deleted_target_file_escalates_not_crash(self):
        rid = self.bug_awaiting_approval()
        self.desk.approve(rid, A["approver"])
        (self.target / "dashboard.py").unlink()
        self.assertEqual(self.desk.execute(rid, A["engineer"])["state"], "escalated")

    def test_reinvestigated_proposal_gets_fresh_approval(self):
        rid = self.bug_awaiting_approval()
        self.desk.approve(rid, A["approver"])
        p = self.target / "dashboard.py"
        original = p.read_text()
        p.write_text(original + "\n# edited\n")
        self.desk.execute(rid, A["engineer"])  # escalates
        p.write_text(original)
        self.desk.retry(rid, A["engineer"])
        self.desk.investigate(rid, A["engineer"])
        self.desk.approve(rid, A["approver"])  # old approval was for the old proposal
        self.assertEqual(self.desk.execute(rid, A["engineer"])["state"], "pending_validation")

    def test_probe_failure_escalates_with_evidence(self):
        rid = self.ready("The collection dashboard is showing incorrect numbers.")
        for exc in (RuntimeError("boom"), subprocess.TimeoutExpired("python", 30)):
            with mock.patch("desk.infra.sandbox.call", side_effect=exc):
                r = self.desk.investigate(rid, A["engineer"])
            self.assertEqual(r["state"], "escalated")
            self.assertEqual(r["evidence"][-1]["kind"], "probe_error")
            self.desk.retry(rid, A["engineer"])

    def test_non_string_answer_key_rejected(self):
        rid = self.desk.create("The collection dashboard is showing incorrect numbers.", A["requester"])["id"]
        with self.assertRaises(Precondition):
            self.desk.answer(rid, "x", A["requester"], key=["expected"])


class RetryGuardTests(DeskCase):
    def test_retry_only_from_escalated(self):
        from desk.app.demos import ACTORS as A
        from desk.domain.models import InvalidTransition

        rid = self.bug_awaiting_approval()
        self.desk.approve(rid, A["approver"])
        self.desk.execute(rid, A["engineer"])
        with self.assertRaises(InvalidTransition):
            self.desk.retry(rid, A["engineer"])  # pending_validation: requester must decide
