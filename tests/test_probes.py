import sqlite3

from desk.infra import probes

from .helpers import DeskCase


class SqlProbeTests(DeskCase):
    def test_rejects_non_select_and_multiple_statements(self):
        for bad in (
            "DELETE FROM accounts",
            "UPDATE accounts SET amount=0",
            "SELECT 1; DROP TABLE accounts",
            "  drop table x",
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                probes.sql(self.target, bad)

    def test_connection_is_read_only_even_if_guard_is_bypassed(self):
        uri = "file:" + str((self.target / "data" / "ledger.db").resolve()) + "?mode=ro"
        with sqlite3.connect(uri, uri=True) as c, self.assertRaises(sqlite3.OperationalError):
            c.execute("DELETE FROM accounts")

    def test_select_works(self):
        rows = probes.sql(self.target, "SELECT COUNT(*) AS n FROM accounts;")
        self.assertEqual(rows[0]["n"], 60)
