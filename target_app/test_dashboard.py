import unittest

import dashboard

DB = "data/ledger.db"


class DashboardTests(unittest.TestCase):
    def test_total_is_non_negative(self):
        self.assertGreaterEqual(dashboard.collection_total(DB), 0)

    def test_portfolio_filter_narrows_total(self):
        self.assertLessEqual(dashboard.collection_total(DB, "north"), dashboard.collection_total(DB))

    def test_portfolios_are_listed(self):
        self.assertEqual(set(dashboard.accounts_by_portfolio(DB)), {"north", "south", "west"})


if __name__ == "__main__":
    unittest.main()
