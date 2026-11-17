"""Issues #10 & #28: five executable SQLite grading queries against fixed demo data."""
from pathlib import Path
import sqlite3
import tempfile
import unittest

from database.connection import DEFAULT_DB_PATH, connect_database
from database.seed_demo import make_demo

QUERIES_FILE = Path(__file__).resolve().parents[1] / "database" / "grading_queries.sql"
DEMO_DB_PATH = Path(__file__).resolve().parents[1] / "database" / "demo.db"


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

    def test_query_result_columns(self):
        """Verify each query returns exact expected reporting column names."""
        expected_columns = [
            ["subscription_id", "primary_holder", "plan_name", "billing_frequency",
             "agreed_price_cents", "paid_through_date", "auto_renew"],
            ["subscription_id", "plan_name", "member_id", "member_name",
             "account_role", "family_relationship", "joined_date"],
            ["invoice_id", "subscription_id", "due_date", "total_cents",
             "paid_cents", "balance_cents", "invoice_status", "past_grace_period"],
            ["plan_id", "plan_name", "invoice_count", "revenue_cents"],
            ["member_id", "member_name", "visit_count", "first_visit_date", "last_visit_date"],
        ]
        for idx, (query, expected_cols) in enumerate(zip(self.queries, expected_columns), 1):
            cur = self.db.execute(query)
            actual_cols = [desc[0] for desc in cur.description]
            self.assertEqual(actual_cols, expected_cols, f"Column mismatch in Query {idx}")

    def test_query_result_ordering(self):
        """Verify deterministic ordering requirements for each query."""
        # Q1: ORDER BY s.subscription_id ASC
        r1 = self.db.execute(self.queries[0]).fetchall()
        sub_ids = [r["subscription_id"] for r in r1]
        self.assertEqual(sub_ids, sorted(sub_ids))

        # Q2: ORDER BY s.subscription_id, primary first, sm.member_id ASC
        r2 = self.db.execute(self.queries[1]).fetchall()
        seen_subs = []
        for r in r2:
            sid = r["subscription_id"]
            if not seen_subs or seen_subs[-1] != sid:
                seen_subs.append(sid)
                self.assertEqual(r["account_role"], "primary",
                                 f"First member in subscription {sid} must be primary")
        self.assertEqual(seen_subs, sorted(seen_subs))

        # Q3: ORDER BY i.due_date, i.invoice_id ASC
        r3 = self.db.execute(self.queries[2]).fetchall()
        due_pairs = [(r["due_date"], r["invoice_id"]) for r in r3]
        self.assertEqual(due_pairs, sorted(due_pairs))

        # Q4: ORDER BY p.plan_id ASC
        r4 = self.db.execute(self.queries[3]).fetchall()
        plan_ids = [r["plan_id"] for r in r4]
        self.assertEqual(plan_ids, sorted(plan_ids))

        # Q5: ORDER BY visit_count DESC, m.member_id ASC
        r5 = self.db.execute(self.queries[4]).fetchall()
        visit_sort_keys = [(-r["visit_count"], r["member_id"]) for r in r5]
        self.assertEqual(visit_sort_keys, sorted(visit_sort_keys))

    def test_queries_execute_independently_in_reverse_order(self):
        """Confirm each query runs independently in reverse order with query_only=ON."""
        isolated_conn = connect_database(self.path)
        isolated_conn.execute("PRAGMA query_only = ON")
        try:
            for query in reversed(self.queries):
                rows = isolated_conn.execute(query).fetchall()
                self.assertGreater(len(rows), 0)
        finally:
            isolated_conn.execute("PRAGMA query_only = OFF")
            isolated_conn.close()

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
        # Verify approved cancellations (IDs 1, 2, 3) retain active access through Oct 31 with auto_renew=0
        for sub_id in (1, 2, 3):
            matching = [r for r in rows if r["subscription_id"] == sub_id]
            self.assertEqual(len(matching), 1)
            self.assertEqual(matching[0]["auto_renew"], 0)
            self.assertEqual(matching[0]["paid_through_date"], "2026-10-31")

    def test_q2_family_roster(self):
        rows = self.db.execute(self.queries[1]).fetchall()
        self.assertEqual(len(rows), 85)
        self.assertEqual(len({r["subscription_id"] for r in rows}), 35)
        self.assertEqual(sum(r["account_role"] == "primary" for r in rows), 35)
        self.assertEqual(sum(r["account_role"] == "additional" for r in rows), 50)
        # All members must belong to family plans (Family or Family Plus)
        self.assertTrue(all(r["plan_name"] in ("Family", "Family Plus") for r in rows))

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
        # Verify total unpaid balance matches expected: 50 invoices
        total_balance = sum(r["balance_cents"] for r in rows)
        self.assertEqual(total_balance, 850340)

    def test_q4_revenue_by_plan(self):
        rows = self.db.execute(self.queries[3]).fetchall()
        self.assertEqual(len(rows), 4)
        self.assertEqual(sum(r["invoice_count"] for r in rows), 300)
        total_revenue = sum(r["revenue_cents"] for r in rows)
        self.assertEqual(total_revenue, self.db.execute(
            "SELECT SUM(amount_cents) FROM Payments WHERE payment_result='success'"
        ).fetchone()[0])
        self.assertEqual(total_revenue, 1544660)
        # Verify per-plan breakdown
        plan_dict = {r["plan_name"]: (r["invoice_count"], r["revenue_cents"]) for r in rows}
        self.assertEqual(plan_dict["Basic"], (125, 334000))
        self.assertEqual(plan_dict["Premium"], (90, 386662))
        self.assertEqual(plan_dict["Family"], (60, 363999))
        self.assertEqual(plan_dict["Family Plus"], (25, 459999))

    def test_q5_attendance(self):
        rows = self.db.execute(self.queries[4]).fetchall()
        self.assertEqual(len(rows), 150)
        self.assertEqual(sum(r["visit_count"] for r in rows), 1000)
        self.assertEqual({r["member_id"] for r in rows}, set(range(1, 151)))
        self.assertEqual(rows[0]["visit_count"],
                          max(r["visit_count"] for r in rows))
        # 21 members have zero visits (either on unpaid subscriptions or dependent members on them)
        zero_visit_count = sum(1 for r in rows if r["visit_count"] == 0)
        self.assertEqual(zero_visit_count, 21)
        # For members with zero visits, visit dates must be None
        for r in rows:
            if r["visit_count"] == 0:
                self.assertIsNone(r["first_visit_date"])
                self.assertIsNone(r["last_visit_date"])
            else:
                self.assertIsNotNone(r["first_visit_date"])
                self.assertIsNotNone(r["last_visit_date"])

    def test_demo_db_matches_seed_fixture(self):
        """If database/demo.db exists, verify its query results match the test fixture."""
        if not DEMO_DB_PATH.exists():
            self.skipTest("database/demo.db not found")
        demo_conn = connect_database(DEMO_DB_PATH)
        try:
            for idx, query in enumerate(self.queries):
                fixture_rows = self.db.execute(query).fetchall()
                demo_rows = demo_conn.execute(query).fetchall()
                self.assertEqual(len(demo_rows), len(fixture_rows),
                                 f"Row count mismatch for Query {idx + 1} against demo.db")
                self.assertEqual([dict(r) for r in demo_rows],
                                 [dict(r) for r in fixture_rows],
                                 f"Data mismatch for Query {idx + 1} against demo.db")
        finally:
            demo_conn.close()


if __name__ == "__main__":
    unittest.main()
