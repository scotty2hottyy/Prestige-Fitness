"""Issue #11: isolated SQLite integrity and grading-query regression tests.

All fixtures are created in a TemporaryDirectory. No application DB is opened.
"""
import sqlite3
import tempfile
import unittest
from pathlib import Path

from database.connection import connect_database, transaction
from database.seed_demo import COUNTS, make_demo
from test_grading_queries import load_queries


class DatabaseRegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.path = Path(cls.temp.name) / "regression.db"
        make_demo(cls.path, seed=4402)
        cls.db = connect_database(cls.path)
        cls.queries = load_queries()

    @classmethod
    def tearDownClass(cls):
        cls.db.close()
        cls.temp.cleanup()

    def test_fixture_integrity_and_complete_schema(self):
        db = self.db
        self.assertEqual(db.execute("PRAGMA foreign_keys").fetchone()[0], 1)
        self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
        for table, expected in COUNTS.items():
            with self.subTest(table=table):
                self.assertEqual(db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0],
                                 expected)
        self.assertEqual(sum(
            len(db.execute(f"PRAGMA foreign_key_list({table})").fetchall())
            for table in COUNTS
        ), 17)

    def test_primary_member_and_family_capacity_invariants(self):
        db = self.db
        self.assertEqual(db.execute(
            "SELECT COUNT(*) FROM Subscriptions s "
            "WHERE NOT EXISTS (SELECT 1 FROM SubscriptionMembers sm "
            "WHERE sm.subscription_id=s.subscription_id "
            "AND sm.member_id=s.primary_member_id AND sm.left_date IS NULL)"
        ).fetchone()[0], 0)
        self.assertEqual(db.execute(
            "SELECT COUNT(*) FROM (SELECT s.subscription_id FROM Subscriptions s "
            "JOIN MembershipPlans p ON p.plan_id=s.plan_id "
            "JOIN SubscriptionMembers sm ON sm.subscription_id=s.subscription_id "
            "WHERE sm.left_date IS NULL GROUP BY s.subscription_id "
            "HAVING COUNT(*) > MAX(p.max_members))"
        ).fetchone()[0], 0)
        self.assertEqual(db.execute(
            "SELECT COUNT(*) FROM (SELECT member_id FROM SubscriptionMembers "
            "WHERE left_date IS NULL GROUP BY member_id HAVING COUNT(*) > 1)"
        ).fetchone()[0], 0)

    def test_fk_uniqueness_and_check_constraint_rejections(self):
        db = self.db
        # Mutations are guaranteed not to persist, including failed inserts.
        with self.assertRaises(RuntimeError):
            with transaction(db):
                with self.assertRaises(sqlite3.IntegrityError):
                    db.execute(
                        "INSERT INTO CheckIns(member_id,recorded_by_staff_id,checkin_at) "
                        "VALUES (99999,1,'2026-09-15T12:00:00Z')"
                    )
                with self.assertRaises(sqlite3.IntegrityError):
                    db.execute(
                        "INSERT INTO Members(first_name,last_name,date_of_birth,email,"
                        "registered_at,profile_status) "
                        "VALUES ('Demo','Duplicate','1990-01-01',"
                        "'MEMBER001@PRESTIGE.EXAMPLE','2026-07-01T10:00:00Z','active')"
                    )
                with self.assertRaises(sqlite3.IntegrityError):
                    db.execute("UPDATE MembershipPlans SET monthly_price_cents=-1 WHERE plan_id=1")
                with self.assertRaises(sqlite3.IntegrityError):
                    db.execute("UPDATE Payments SET payment_result='invalid' WHERE payment_id=1")
                raise RuntimeError("rollback deliberate test writes")
        self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_invoice_status_aggregations_reconcile(self):
        db = self.db
        rows = db.execute(self.queries[2]).fetchall()
        self.assertEqual(len(rows), 50)
        self.assertEqual(len({r["invoice_id"] for r in rows}), 50)
        self.assertEqual(sum(r["balance_cents"] for r in rows), sum(
            r["total_cents"] - r["paid_cents"] for r in rows
        ))
        self.assertTrue(all(r["invoice_status"] == "overdue" for r in rows))
        self.assertTrue(all(r["past_grace_period"] == 1 for r in rows))
        failures = db.execute(
            "SELECT COUNT(*) FROM Payments WHERE payment_result='failure'"
        ).fetchone()[0]
        self.assertEqual(failures, 15)
        self.assertEqual(db.execute(
            "SELECT COUNT(*) FROM Invoices WHERE is_voided=1"
        ).fetchone()[0], 0)

    def test_revenue_and_attendance_reconcile_independently(self):
        db = self.db
        revenue_rows = db.execute(self.queries[3]).fetchall()
        attendance_rows = db.execute(self.queries[4]).fetchall()
        self.assertEqual(len(revenue_rows), 4)
        self.assertEqual(sum(r["invoice_count"] for r in revenue_rows), 300)
        self.assertEqual(sum(r["revenue_cents"] for r in revenue_rows), db.execute(
            "SELECT COALESCE(SUM(amount_cents),0) FROM Payments "
            "WHERE payment_result='success'"
        ).fetchone()[0])
        self.assertEqual(len(attendance_rows), 150)
        self.assertEqual(sum(r["visit_count"] for r in attendance_rows), db.execute(
            "SELECT COUNT(*) FROM CheckIns"
        ).fetchone()[0])
        self.assertEqual(sum(r["visit_count"] for r in attendance_rows), 1000)

    def test_queries_reflect_changes_without_persisting_mutations(self):
        db = self.db
        before = [db.execute(query).fetchall() for query in self.queries]
        try:
            with transaction(db):
                # One active subscription is no longer shown in Q1.
                active_id = before[0][0]["subscription_id"]
                db.execute(
                    "UPDATE Subscriptions SET subscription_status='pending' "
                    "WHERE subscription_id=?", (active_id,)
                )
                self.assertEqual(len(db.execute(self.queries[0]).fetchall()),
                                 len(before[0]) - 1)

                # Mark an additional family member as departed before the
                # snapshot to ensure the family roster query respects dates.
                family_member = next(r for r in before[1]
                                     if r["account_role"] == "additional")
                db.execute(
                    "UPDATE SubscriptionMembers SET left_date='2026-10-01' "
                    "WHERE subscription_id=? AND member_id=?",
                    (family_member["subscription_id"], family_member["member_id"])
                )
                self.assertEqual(len(db.execute(self.queries[1]).fetchall()),
                                 len(before[1]) - 1)

                # Converting a failed attempt to success eliminates exactly
                # one outstanding invoice and increases successful revenue.
                failed = db.execute(
                    "SELECT p.payment_id,p.amount_cents FROM Payments p "
                    "WHERE p.payment_result='failure' "
                    "AND NOT EXISTS (SELECT 1 FROM Payments q "
                    "WHERE q.invoice_id=p.invoice_id AND q.payment_result='success') "
                    "ORDER BY p.payment_id LIMIT 1"
                ).fetchone()
                self.assertIsNotNone(failed)
                db.execute(
                    "UPDATE Payments SET payment_result='success' WHERE payment_id=?",
                    (failed["payment_id"],)
                )
                self.assertEqual(len(db.execute(self.queries[2]).fetchall()),
                                 len(before[2]) - 1)
                self.assertEqual(
                    sum(row["revenue_cents"] for row in db.execute(self.queries[3])),
                    sum(row["revenue_cents"] for row in before[3])
                    + failed["amount_cents"]
                )

                # A completed new visit is counted in Q5.
                db.execute(
                    "INSERT INTO CheckIns(member_id,recorded_by_staff_id,"
                    "checkin_at,checkout_at) "
                    "VALUES (1,3,'2026-09-29T10:00:00Z','2026-09-29T11:00:00Z')"
                )
                self.assertEqual(
                    sum(row["visit_count"] for row in db.execute(self.queries[4])),
                    1001
                )
                raise RuntimeError("rollback intentional regression mutations")
        except RuntimeError as exc:
            self.assertEqual(str(exc), "rollback intentional regression mutations")
        for i, query in enumerate(self.queries):
            with self.subTest(query=i + 1):
                self.assertEqual(db.execute(query).fetchall(), before[i])
        self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])


if __name__ == "__main__":
    unittest.main()
