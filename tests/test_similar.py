import unittest

from desk.app import similar
from desk.app.demos import ACTORS as A
from desk.domain.models import Actor, Forbidden, InvalidTransition, Precondition

from .helpers import DeskCase


class SimilarityTests(unittest.TestCase):
    def test_paraphrased_duplicate_ranks_first(self):
        docs = {
            "a": "dashboard numbers wrong",
            "b": "dashboard shows incorrect totals",
            "c": "We need AI to improve agent productivity",
            "d": "Agents cannot call customers after 7 PM",
        }
        ranked = similar.rank("a", docs)
        self.assertEqual(ranked[0][0], "b")
        self.assertGreaterEqual(ranked[0][1], similar.THRESHOLD)
        self.assertNotIn("c", [r[0] for r in ranked])

    def test_empty_and_unknown(self):
        self.assertEqual(similar.rank("x", {}), [])
        self.assertEqual(similar.rank("a", {"a": "the of and"}), [])


class MergeTests(DeskCase):
    def setUp(self):
        super().setUp()
        self.first = self.ready("The collection dashboard is showing incorrect numbers.")
        self.dup = self.desk.create("Collection dashboard shows incorrect numbers", A["requester"])["id"]

    def test_view_lists_similar_requests(self):
        sim = self.desk.view(self.dup)["similar"]
        self.assertEqual(sim[0]["id"], self.first)
        self.assertEqual(set(sim[0]), {"id", "text", "state", "score"})

    def test_merge_closes_duplicate_and_links_target(self):
        r = self.desk.merge(self.dup, A["engineer"], self.first)
        self.assertEqual((r["state"], r["duplicate_of"]), ("closed", self.first))
        self.assertIn(f"Duplicate of {self.first}", r["history"][-1]["data"]["reason"])
        target = self.desk.view(self.first)
        self.assertEqual(target["links"][0]["request_id"], self.dup)
        self.assertEqual(target["state"], "ready")
        self.assertEqual(
            self.desk.list()[[x["id"] for x in self.desk.list()].index(self.dup)]["duplicate_of"], self.first
        )

    def test_merge_guards(self):
        with self.assertRaises(Forbidden):
            self.desk.merge(self.dup, A["approver"], self.first)
        with self.assertRaises(Forbidden):  # a different requester
            self.desk.merge(self.dup, Actor("zoe", "requester"), self.first)
        with self.assertRaises(Precondition):
            self.desk.merge(self.dup, A["engineer"], self.dup)
        self.desk.investigate(self.first, A["engineer"])  # awaiting_approval: no longer mergeable
        with self.assertRaises(InvalidTransition):
            self.desk.merge(self.first, A["engineer"], self.dup)
        self.desk.merge(self.dup, A["requester"], self.first)
        third = self.desk.create("Dashboard numbers are incorrect", A["requester"])["id"]
        with self.assertRaises(Precondition):  # target is itself a duplicate
            self.desk.merge(third, A["engineer"], self.dup)
