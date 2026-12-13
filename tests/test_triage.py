import unittest
from datetime import timedelta
from unittest import mock

from desk.app import demos
from desk.app.demos import ACTORS as A
from desk.domain import triage
from desk.infra import clock

from .helpers import DeskCase


class PriorityTests(unittest.TestCase):
    def test_matrix(self):
        self.assertEqual(triage.assess("Finance totals wrong; we are blocked now", "bug")["priority"], "P1")
        self.assertEqual(triage.assess("Compliance report is wrong", "bug")["priority"], "P2")
        self.assertEqual(triage.assess("The dashboard is showing incorrect numbers", "bug")["priority"], "P3")
        self.assertEqual(triage.assess("Would be nice to tidy the help page", "feature")["priority"], "P4")

    def test_demo_priorities_are_deterministic(self):
        got = {
            n: triage.assess(demos.SCENARIOS[n][0], k)["priority"]
            for n, k in [("dashboard_bug", "bug"), ("calling_policy", "policy"), ("productivity", "feature")]
        }
        self.assertEqual(got, {"dashboard_bug": "P3", "calling_policy": "P2", "productivity": "P4"})


class SlaTests(DeskCase):
    def at(self, delta):
        return mock.patch("desk.infra.clock.now", return_value=self.t0 + delta)

    def setUp(self):
        super().setUp()
        self.t0 = clock.now()

    def test_view_and_list_carry_priority_and_sla(self):
        rid = self.ready("The collection dashboard is showing incorrect numbers.")
        v = self.desk.view(rid)
        self.assertEqual((v["priority"], v["impact"], v["urgency"]), ("P3", "medium", "medium"))
        self.assertEqual(v["sla"]["target"], "respond")
        row = self.desk.list()[0]
        self.assertEqual({"priority", "sla", "requester", "created_at", "needs", "duplicate_of"} - set(row), set())

    def test_clock_paused_while_clarifying(self):
        with self.at(timedelta(0)):
            rid = self.desk.create("The collection dashboard is showing incorrect numbers.", A["requester"])["id"]
        with self.at(timedelta(days=30)):
            self.assertEqual(self.desk.view(rid)["sla"]["state"], "paused")

    def test_ok_at_risk_breached_then_met(self):
        with self.at(timedelta(0)):
            rid = self.ready("The collection dashboard is showing incorrect numbers.")  # P3: respond 4h
        with self.at(timedelta(hours=1)):
            self.assertEqual(self.desk.view(rid)["sla"]["state"], "ok")
        with self.at(timedelta(hours=3, minutes=30)):
            self.assertEqual(self.desk.view(rid)["sla"]["state"], "at_risk")
        with self.at(timedelta(hours=5)):
            s = self.desk.view(rid)["sla"]
            self.assertEqual((s["state"], s["target"]), ("breached", "respond"))
        with self.at(timedelta(hours=1)):
            self.desk.investigate(rid, A["engineer"])
        with self.at(timedelta(hours=2)):
            s = self.desk.view(rid)["sla"]
            self.assertEqual((s["state"], s["target"]), ("ok", "resolve"))

    def test_resolved_within_target_is_met(self):
        with self.at(timedelta(0)):
            rid = self.ready("The system is not allowing agents to call customers after 7 PM.", ["7:15 PM", "sales"])
            self.desk.investigate(rid, A["engineer"])
        with self.at(timedelta(days=9)):
            self.assertEqual(self.desk.view(rid)["sla"]["state"], "met")
