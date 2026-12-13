import os
import sqlite3
import unittest
from unittest import mock

from desk.app.demos import ACTORS as A
from desk.domain import policy
from desk.domain.models import Forbidden
from desk.infra.events import EventStore

from .helpers import DeskCase

GOOD = {
    "actor_name": "jordan",
    "actor_role": "approver",
    "requester": "alex",
    "kind": "bug",
    "priority": "P3",
    "hypothesis_id": "H1",
    "supporting_probes": ["sql", "runtime", "code"],
    "repro_failed": True,
    "changed_lines": 12,
    "paths": ["dashboard.py", "test_repro_x.py"],
}


class PolicyTableTests(unittest.TestCase):
    def test_rules(self):
        cases = [
            ({}, True, None),
            ({"actor_role": "engineer"}, False, "approver-role"),
            ({"actor_name": "alex"}, False, "separation-of-duties"),
            ({"hypothesis_id": None}, False, "confirmed-hypothesis"),
            ({"supporting_probes": ["sql", "sql"]}, False, "evidence-count"),
            ({"supporting_probes": ["sql"]}, False, "evidence-count"),
            ({"repro_failed": False}, False, "reproduction"),
            ({"changed_lines": 81}, False, "max-diff-size"),
            ({"paths": ["config/dialer.json"]}, False, "protected-paths"),
        ]
        for override, allow, failing in cases:
            with self.subTest(override=override):
                out = policy.evaluate({**GOOD, **override})
                self.assertEqual(out["allow"], allow)
                self.assertEqual(len(out["results"]), len(policy.RULES))
                if failing:
                    self.assertEqual([r["rule"] for r in out["results"] if not r["passed"]], [failing])


class ApprovalProvenanceTests(DeskCase):
    def test_approval_records_policy_and_provenance(self):
        rid = self.bug_awaiting_approval()
        r = self.desk.approve(rid, A["approver"])
        ev = r["policy_evaluations"][-1]
        self.assertTrue(ev["allow"])
        self.assertEqual(ev["policy_version"], policy.POLICY_VERSION)
        prov = r["approvals"][-1]["provenance"]
        p = r["proposals"][-1]
        self.assertEqual(prov["proposal_id"], p["proposal_id"])
        self.assertEqual(prov["fingerprint"], p["fingerprint"])
        self.assertEqual(prov["hypothesis_id"], r["hypotheses"][0]["id"])
        self.assertEqual(prov["base"], p["base"])
        self.assertEqual(prov["test_run_seq"], r["test_runs"][0]["seq"])
        self.assertEqual(p["files_changed"][0]["path"], "dashboard.py")

    def test_policy_denial_is_logged(self):
        rid = self.bug_awaiting_approval()
        rules = [{**r, "max": 1} if r["id"] == "max-diff-size" else r for r in policy.RULES]
        with mock.patch.object(policy, "RULES", rules), self.assertRaises(Forbidden) as cm:
            self.desk.approve(rid, A["approver"])
        self.assertIn("max-diff-size", str(cm.exception))
        r = self.desk.view(rid)
        self.assertFalse(r["policy_evaluations"][-1]["allow"])
        self.assertEqual(r["approvals"], [])

    def test_approval_invalid_if_bound_test_changes(self):
        rid = self.bug_awaiting_approval()
        self.desk.approve(rid, A["approver"])
        r = self.desk.get(rid)
        rerun = {**r.test_runs[0]}
        rerun.pop("seq"), rerun.pop("ts")
        self.desk.store.append(rid, "sam:engineer", [("test_run", rerun)], expected_version=r.version)
        with self.assertRaises(Forbidden):
            self.desk.execute(rid, A["engineer"])

    def test_approval_invalid_if_hypothesis_changes(self):
        rid = self.bug_awaiting_approval()
        self.desk.approve(rid, A["approver"])
        r = self.desk.get(rid)
        h = {k: v for k, v in r.hypotheses[0].items() if k != "ts"}
        self.desk.store.append(
            rid,
            "sam:engineer",
            [("hypothesis_recorded", {**h, "id": "H1", "status": "rejected"})],
            expected_version=r.version,
        )
        # H1 is now recorded twice; the latest record (rejected) must be what counts
        with self.assertRaises(Forbidden):
            self.desk.execute(rid, A["engineer"])


class HashChainTests(DeskCase):
    def test_chain_verifies_and_detects_tampering(self):
        rid = self.bug_awaiting_approval()
        ok = self.desk.verify()
        self.assertEqual((ok["ok"], ok["broken_at"]), (True, None))
        self.assertEqual(ok["events"], len(self.desk.store.load(rid)))
        with sqlite3.connect(self.tmp / "desk.db") as c:
            c.execute("DROP TRIGGER events_no_update")
            seq = c.execute("SELECT seq FROM events WHERE type='evidence_added' ORDER BY seq LIMIT 1").fetchone()[0]
            c.execute("UPDATE events SET data=replace(data, 'active', 'ACTIVE') WHERE seq=?", (seq,))
        bad = self.desk.verify()
        self.assertEqual((bad["ok"], bad["broken_at"]), (False, seq))

    def test_deleted_row_breaks_chain(self):
        self.bug_awaiting_approval()
        with sqlite3.connect(self.tmp / "desk.db") as c:
            c.execute("DROP TRIGGER events_no_delete")
            c.execute("DELETE FROM events WHERE seq=3")
        self.assertEqual(self.desk.verify()["broken_at"], 4)

    def test_legacy_database_is_migrated_and_backfilled(self):
        db = self.tmp / "legacy.db"
        with sqlite3.connect(db) as c:
            c.execute(
                "CREATE TABLE events (seq INTEGER PRIMARY KEY AUTOINCREMENT, request_id TEXT NOT NULL, "
                "type TEXT NOT NULL, actor TEXT NOT NULL, data TEXT NOT NULL, ts TEXT NOT NULL)"
            )
            c.execute(
                "CREATE TRIGGER events_no_update BEFORE UPDATE ON events "
                "BEGIN SELECT RAISE(ABORT, 'events are append-only'); END"
            )
            c.execute(
                "INSERT INTO events(request_id, type, actor, data, ts) VALUES "
                "('REQ-1', 'request_created', 'alex:requester', "
                '\'{"text": "x", "requester": "alex", "state": "clarifying"}\', '
                "'2026-12-01T00:00:00+00:00')"
            )
        store = EventStore(db)
        self.assertEqual(store.verify(), {"ok": True, "events": 1, "broken_at": None})
        store.append("REQ-1", "alex:requester", [("fact_captured", {"key": "k", "value": "v"})], expected_version=1)
        self.assertTrue(store.verify()["ok"])
        with sqlite3.connect(db) as c, self.assertRaises(sqlite3.DatabaseError):
            c.execute("UPDATE events SET data='{}'")  # trigger restored after backfill


class LlmTests(DeskCase):
    def response(self, payload):
        import io
        import json

        res = mock.MagicMock()
        res.__enter__.return_value = io.BytesIO(json.dumps(payload).encode())
        return res

    def test_disabled_without_key_never_calls_network(self):
        from desk.infra import llm

        with (
            mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "", "DESK_LLM": ""}),
            mock.patch("urllib.request.urlopen") as op,
        ):
            self.assertFalse(llm.enabled())
            r = self.desk.create("The collection dashboard is showing incorrect numbers.", A["requester"])
            op.assert_not_called()
        self.assertEqual(r["classifications"][0]["source"], "rules")

    def test_llm_classification_and_phrasing_used_when_available(self):
        from desk.infra import llm

        def fake(req, timeout):
            import json

            body = json.loads(req.data)
            self.assertEqual(req.get_header("X-api-key"), "k")
            self.assertEqual(req.get_header("Anthropic-version"), "2023-06-01")
            self.assertEqual(body["model"], "claude-sonnet-5-5")
            self.assertEqual(timeout, llm.TIMEOUT_S)
            name = body["tools"][0]["name"]
            out = (
                {"kind": "bug", "confidence": 0.9, "rationale": "Numbers are wrong."}
                if name == "classify_request"
                else {"text": "Which total did you expect, and on which screen?"}
            )
            return self.response({"content": [{"type": "tool_use", "name": name, "input": out}]})

        with (
            mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "k", "DESK_LLM": "on"}),
            mock.patch("urllib.request.urlopen", side_effect=fake),
        ):
            r = self.desk.create("Totals look odd on the board", A["requester"])
        self.assertEqual((r["kind"], r["classifications"][0]["source"]), ("bug", "llm"))
        self.assertEqual(r["next_question"]["source"], "llm")

    def test_llm_errors_fall_back_to_rules(self):
        for side_effect in (
            OSError("timeout"),
            lambda req, timeout: self.response({"content": [{"type": "text"}]}),
            lambda req, timeout: self.response(
                {"content": [{"type": "tool_use", "input": {"kind": "rm -rf", "confidence": 1, "rationale": ""}}]}
            ),
        ):
            with (
                mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "k", "DESK_LLM": "on"}),
                mock.patch("urllib.request.urlopen", side_effect=side_effect),
            ):
                r = self.desk.create("The collection dashboard is showing incorrect numbers.", A["requester"])
            self.assertEqual((r["kind"], r["classifications"][0]["source"]), ("bug", "rules"))
            self.assertEqual(r["next_question"]["source"], "rules")
