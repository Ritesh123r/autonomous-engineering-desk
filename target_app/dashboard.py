"""Collections dashboard aggregates (the system the desk investigates)."""
import sqlite3


def collection_total(db_path, portfolio=None):
    """Total outstanding amount shown on the collections dashboard."""
    conn = sqlite3.connect(db_path)
    try:
        sql = "SELECT COALESCE(SUM(amount), 0) FROM accounts"
        args = []
        if portfolio:
            sql += " WHERE portfolio = ?"
            args.append(portfolio)
        return conn.execute(sql, args).fetchone()[0]
    finally:
        conn.close()


def accounts_by_portfolio(db_path):
    conn = sqlite3.connect(db_path)
    try:
        rows = conn.execute("SELECT portfolio, COUNT(*) FROM accounts GROUP BY portfolio ORDER BY portfolio")
        return dict(rows.fetchall())
    finally:
        conn.close()
