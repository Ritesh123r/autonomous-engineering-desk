import threading

from desk.app.demos import ACTORS as A
from desk.domain.models import ConcurrencyConflict, DeskError

from .helpers import DeskCase


class ConcurrencyTests(DeskCase):
    def test_stale_writer_is_rejected(self):
        rid = self.bug_awaiting_approval()
        stale = self.desk.get(rid)
        self.desk.approve(rid, A["approver"])
        with self.assertRaises(ConcurrencyConflict):
            self.desk._commit(stale, A["approver"], [("approval_granted", {"approval_id": "X"})])

    def test_simultaneous_approvals_grant_exactly_one(self):
        rid = self.bug_awaiting_approval()
        barrier, results = threading.Barrier(5), []

        def approve():
            barrier.wait()
            try:
                self.desk.approve(rid, A["approver"])
                results.append("ok")
            except DeskError as e:
                results.append(type(e).__name__)

        threads = [threading.Thread(target=approve) for _ in range(5)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(results.count("ok"), 1, results)
        self.assertEqual(len(self.desk.get(rid).approvals), 1)
