from datetime import timedelta
from unittest import mock

from desk.app import metrics
from desk.app.demos import ACTORS as A
from desk.infra import clock

from .helpers import DeskCase

FEATURE = "We need AI to improve agent productivity."


class MetricsTests(DeskCase):
    def test_empty_log_gives_nulls(self):
        m = self.desk.metrics()
        self.assertEqual(m["total"], 0)
        for k in (
            "automation_rate",
            "reopen_rate",
            "ttfr_p50_s",
            "mttr_p50_s",
            "approval_wait_p50_s",
            "sla_attainment",
        ):
            self.assertIsNone(m[k], k)
        self.assertEqual(len(m["throughput_7d"]), 7)

    def test_metrics_from_controlled_clock(self):
        t0 = clock.now()

        def at(minutes):
            return mock.patch("desk.infra.clock.now", return_value=t0 + timedelta(minutes=minutes))

        with at(0):
            rid = self.ready("The collection dashboard is showing incorrect numbers.")
        with at(10):
            self.desk.investigate(rid, A["engineer"])
        with at(40):
            self.desk.approve(rid, A["approver"])
        with at(45):
            self.desk.execute(rid, A["engineer"])
        with at(60):
            self.desk.validate(rid, A["requester"], False)  # reopen
        with at(70):
            self.desk.investigate(rid, A["engineer"])
        with at(80):
            self.desk.approve(rid, A["approver"])
            self.desk.execute(rid, A["engineer"])
        with at(120):
            self.desk.validate(rid, A["requester"], True)
            other = self.ready(FEATURE, ["agents", "14"])
        with at(121):
            m = self.desk.metrics()
        self.assertEqual(m["total"], 2)
        self.assertEqual(m["by_state"], {"closed": 1, "ready": 1})
        self.assertEqual(m["by_kind"], {"bug": 1, "feature": 1})
        self.assertEqual(m["ttfr_p50_s"], 600)
        self.assertEqual((m["mttr_p50_s"], m["mttr_p90_s"]), (7200, 7200))
        self.assertEqual(m["approval_wait_p50_s"], 600)  # waits of 30 and 10 minutes
        self.assertEqual(m["reopen_rate"], 0.5)
        self.assertEqual((m["automation_rate"], m["sla_attainment"]), (1.0, 1.0))
        self.assertEqual(m["throughput_7d"][-1]["created"] + m["throughput_7d"][-2]["created"], 2)
        self.assertEqual(m["open_breaches"], 0)
        with mock.patch("desk.infra.clock.now", return_value=t0 + timedelta(days=2)):
            self.assertEqual(self.desk.metrics()["open_breaches"], 1)  # P4 respond 1d
        self.assertTrue(other)

    def test_percentile(self):
        self.assertEqual(metrics.percentile([1, 2, 3, 4], 50), 2)
        self.assertEqual(metrics.percentile([1, 2, 3, 4], 90), 4)


class PrdV2Tests(DeskCase):
    def test_structured_prd_versions_and_decisions(self):
        rid = self.ready(FEATURE, ["Collections agents", "Average handling time is 14 minutes"])
        self.desk.investigate(rid, A["engineer"])
        v1 = self.desk.generate_prd(rid, A["engineer"])["prds"][-1]
        c = v1["content"]
        for key in (
            "version",
            "problem",
            "users",
            "baseline",
            "goals",
            "non_goals",
            "options",
            "success_metrics",
            "constraints",
            "risks",
            "open_questions",
            "evidence_refs",
        ):
            self.assertIn(key, c)
        self.assertEqual(set(c["options"][0]), {"title", "pros", "cons"})
        self.assertEqual(set(c["success_metrics"][0]), {"metric", "baseline", "target"})
        self.assertIn("12.6", c["success_metrics"][0]["target"])
        self.assertTrue(c["evidence_refs"])
        self.assertNotIn("diff_from_previous", v1)
        self.desk.raise_conflict(rid, A["owner"], "Show full history", "Never show history")
        r = self.desk.resolve_conflict(rid, A["owner"], "Show 90 days of history only.")
        self.assertEqual(r["decisions"][0]["id"], "D1")
        self.assertEqual(r["decisions"][0]["by"], "casey:owner")
        v2 = self.desk.generate_prd(rid, A["engineer"])["prds"][-1]
        self.assertEqual(v2["content"]["constraints"], [{"text": "Show 90 days of history only.", "decision_id": "D1"}])
        self.assertIn("constraints", v2["diff_from_previous"])
        self.assertNotIn("version", v2["diff_from_previous"])
