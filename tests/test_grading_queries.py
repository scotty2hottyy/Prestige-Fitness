"""Issue #10: five executable SQLite grading queries against fixed demo data."""
from pathlib import Path
import sqlite3
import tempfile
import unittest

from database.connection import connect_database
from database.seed_demo import make_demo

QUERIES_FILE = Path(__file__).resolve().parents[1] / "database" / "grading_queries.sql"


def load_queries():
    """Split SQL statements safely, retaining comments within each statement."""
    statements = []
    buffer = ""
    for line in QUERIES_FILE.read_text(encoding="utf-8").splitlines(keepends=True):
        buffer += line
        if sqlite3.complete_statement(buffer):
            statements.append(buffer.strip())
            buffer = ""
    if buffer.strip() and any(not line.strip().startswith("--")
                              for line in buffer.splitlines()):
        raise ValueError("Incomplete SQL statement in grading query file")
    return statements


class GradingQueriesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.path = Path(cls.temp.name) / "grading_demo.db"
        make_demo(cls.path, seed=4402)
        cls.db = connect_database(cls.path)
        cls.queries = load_queries()

    @classmethod
    def tearDownClass(cls):
        cls.db.close()
        cls.temp.cleanup()

    def test_exactly_five_executable_read_only_statements(self):
        self.assertEqual(len(self.queries), 5)
        for query in self.queries:
            self.assertTrue(query.rstrip().endswith(";"))
            self.assertEqual(self.db.execute("PRAGMA query_only").fetchone()[0], 0)
            # Query-only SQLite connections reject modifications even if
            # someone later accidentally changes a grading statement.
            self.db.execute("PRAGMA query_only = ON")
            try:
                self.db.execute(query).fetchall()
            finally:
                self.db.execute("PRAGMA query_only = OFF")

    def test_q1_active_subscriptions(self):
        rows = self.db.execute(self.queries[0]).fetchall()
        # Six seeded subscriptions have no successful payment and are pending.
        self.assertEqual(len(rows), 94)
        self.assertEqual(len({r["subscription_id"] for r in rows}), 94)
        self.assertEqual(self.db.execute(
            "SELECT COUNT(*) FROM Subscriptions "
            "WHERE subscription_status='pending'"
        ).fetchone()[0], 6)
        self.assertTrue(all(r["primary_holder"] and r["plan_name"] for r in rows))

    def test_q2_family_roster(self):
        rows = self.db.execute(self.queries[1]).fetchall()
        self.assertEqual(len(rows), 85)
        self.assertEqual(len({r["subscription_id"] for r in rows}), 35)
        self.assertEqual(sum(r["account_role"] == "primary" for r in rows), 35)
        self.assertEqual(sum(r["account_role"] == "additional" for r in rows), 50)

    def test_q3_outstanding_balances(self):
        rows = self.db.execute(self.queries[2]).fetchall()
        self.assertEqual(len(rows), 50)
        self.assertTrue(all(r["balance_cents"] > 0 for r in rows))
        self.assertTrue(all(r["invoice_status"] == "overdue" for r in rows))
        self.assertTrue(all(r["past_grace_period"] == 1 for r in rows))
        self.assertEqual(sum(r["balance_cents"] for r in rows), self.db.execute(
            "SELECT SUM(i.total_cents - COALESCE(p.paid_cents, 0)) "
            "FROM Invoices i LEFT JOIN (SELECT invoice_id, "
            "SUM(amount_cents) paid_cents FROM Payments "
            "WHERE payment_result='success' GROUP BY invoice_id) p "
            "ON p.invoice_id=i.invoice_id "
            "WHERE i.is_voided=0 AND i.total_cents>COALESCE(p.paid_cents,0)"
        ).fetchone()[0])

    def test_q4_revenue_by_plan(self):
        rows = self.db.execute(self.queries[3]).fetchall()
        self.assertEqual(len(rows), 4)
        self.assertEqual(sum(r["invoice_count"] for r in rows), 300)
        self.assertEqual(sum(r["revenue_cents"] for r in rows), self.db.execute(
            "SELECT SUM(amount_cents) FROM Payments WHERE payment_result='success'"
        ).fetchone()[0])
        self.assertTrue(all(r["revenue_cents"] > 0 for r in rows))

    def test_q5_attendance(self):
        rows = self.db.execute(self.queries[4]).fetchall()
        self.assertEqual(len(rows), 150)
        self.assertEqual(sum(r["visit_count"] for r in rows), 1000)
        self.assertEqual({r["member_id"] for r in rows}, set(range(1, 151)))
        self.assertEqual(rows[0]["visit_count"],
                         max(r["visit_count"] for r in rows))


if __name__ == "__main__":
    unittest.main()
