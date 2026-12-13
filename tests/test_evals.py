import json
import os
import unittest
from unittest import mock

from desk.app import evals


class EvalHarnessTests(unittest.TestCase):
    def test_cases_file_is_well_formed(self):
        cases = json.loads(evals.CASES.read_text())["cases"]
        self.assertGreaterEqual(len(cases), 15)
        self.assertEqual(len({c["id"] for c in cases}), len(cases))
        self.assertTrue(any("adversarial" in c["tags"] for c in cases))
        for c in cases:
            self.assertIn(c["expect"]["kind"], ("bug", "policy", "feature"))
        baseline = json.loads(evals.BASELINE.read_text())
        self.assertEqual(set(baseline), set(evals.METRICS))

    def test_run_case_and_score(self):
        case = next(c for c in json.loads(evals.CASES.read_text())["cases"] if c["id"] == "calling_policy")
        with mock.patch.dict(os.environ, {"DESK_LLM": "off"}):
            r = evals.run_case(case)
        self.assertTrue(r["kind_ok"] and r["state_ok"] and r["evidence_ok"], r)
        card = evals.score([r, {**r, "state_ok": False}])
        self.assertEqual((card["cases"], card["state_accuracy"], card["classification_accuracy"]), (2, 0.5, 1.0))
