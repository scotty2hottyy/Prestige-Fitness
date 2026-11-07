"""Issue #9: deterministic, isolated synthetic seed verification."""
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from database.connection import DEFAULT_DB_PATH, connect_database
from database.seed_demo import COUNTS, SEED, make_demo


def snapshot(path):
    """Compare logical contents instead of platform-dependent SQLite file bytes."""
    db = connect_database(path)
    try:
        all_data = []
        for table in COUNTS:
            rows = db.execute(f"SELECT * FROM {table} ORDER BY 1").fetchall()
            all_data.append((table, [tuple(row) for row in rows]))
        return hashlib.sha256(
            json.dumps(all_data, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
    finally:
        db.close()


class DemoSeedTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "demo.db"

    def seed(self):
        self.assertEqual(make_demo(self.path), COUNTS)
        db = connect_database(self.path)
        self.addCleanup(db.close)
        return db

    def test_exact_counts_and_integrity(self):
        db = self.seed()
        self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
        self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        self.assertEqual(db.execute(
            "SELECT COUNT(*) FROM sqlite_master "
            "WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        ).fetchone()[0], 10)
        self.assertEqual(db.execute("PRAGMA foreign_keys").fetchone()[0], 1)

    def test_reproducible_and_seed_sensitive(self):
        self.seed()
        first = snapshot(self.path)
        second_path = Path(self.temp.name) / "second.db"
        self.assertEqual(make_demo(second_path), COUNTS)
        self.assertEqual(snapshot(second_path), first)
        third_path = Path(self.temp.name) / "third.db"
        self.assertEqual(make_demo(third_path, SEED + 1), COUNTS)
        self.assertNotEqual(snapshot(third_path), first)

    def test_family_capacity_rosters_and_no_overlaps(self):
        db = self.seed()
        rows = db.execute(
            "SELECT s.subscription_id, p.max_members, COUNT(sm.member_id) "
            "FROM Subscriptions s "
            "JOIN MembershipPlans p ON p.plan_id=s.plan_id "
            "JOIN SubscriptionMembers sm ON sm.subscription_id=s.subscription_id "
            "WHERE sm.left_date IS NULL "
            "GROUP BY s.subscription_id"
        ).fetchall()
        self.assertEqual(len(rows), 100)
        self.assertTrue(all(1 <= row[2] <= row[1] for row in rows))
        self.assertEqual(db.execute(
            "SELECT COUNT(*) FROM Subscriptions s "
            "LEFT JOIN SubscriptionMembers sm ON sm.subscription_id=s.subscription_id "
            "AND sm.member_id=s.primary_member_id AND sm.left_date IS NULL "
            "WHERE sm.member_id IS NULL"
        ).fetchone()[0], 0)
        self.assertEqual(db.execute(
            "SELECT COUNT(*) FROM ("
            "SELECT member_id FROM SubscriptionMembers WHERE left_date IS NULL "
            "GROUP BY member_id HAVING COUNT(*) > 1)"
        ).fetchone()[0], 0)

    def test_payment_cases_invoices_and_commissions(self):
        db = self.seed()
        self.assertEqual(db.execute(
            "SELECT COUNT(*) FROM Invoices WHERE total_cents < 0"
        ).fetchone()[0], 0)
        self.assertEqual(db.execute(
            "SELECT COUNT(*) FROM Payments WHERE payment_result='failure'"
        ).fetchone()[0], 15)
        self.assertEqual(db.execute(
            "SELECT COUNT(*) FROM Payments WHERE payment_result='success'"
        ).fetchone()[0], 280)
        self.assertEqual(db.execute(
            "SELECT COUNT(*) FROM Commissions c JOIN Subscriptions s "
            "ON c.subscription_id=s.subscription_id "
            "WHERE c.staff_id <> s.signup_staff_id"
        ).fetchone()[0], 0)
        self.assertEqual(db.execute(
            "SELECT COUNT(*) FROM Commissions WHERE commission_status='pending'"
        ).fetchone()[0], db.execute(
            "SELECT COUNT(*) FROM Subscriptions s WHERE NOT EXISTS ("
            "SELECT 1 FROM Invoices i JOIN Payments p ON p.invoice_id=i.invoice_id "
            "WHERE i.subscription_id=s.subscription_id AND p.payment_result='success')"
        ).fetchone()[0])
        self.assertEqual(db.execute(
            "SELECT COUNT(*) FROM ("
            "SELECT invoice_id FROM Payments WHERE payment_result='success' "
            "GROUP BY invoice_id HAVING SUM(amount_cents) > "
            "(SELECT total_cents FROM Invoices WHERE Invoices.invoice_id=Payments.invoice_id))"
        ).fetchone()[0], 0)
        self.assertEqual(db.execute(
            "SELECT COUNT(*) FROM Invoices i WHERE EXISTS "
            "(SELECT 1 FROM Payments p WHERE p.invoice_id=i.invoice_id AND "
            "p.payment_result='success' AND p.amount_cents < i.total_cents)"
        ).fetchone()[0] > 0, True)
        self.assertEqual(db.execute(
            "SELECT COUNT(*) FROM MembershipRequests WHERE request_status='approved'"
        ).fetchone()[0], 5)

    def test_visits_inside_paid_period_and_chronological(self):
        db = self.seed()
        self.assertEqual(db.execute(
            "SELECT COUNT(*) FROM CheckIns WHERE checkout_at <= checkin_at"
        ).fetchone()[0], 0)
        self.assertEqual(db.execute(
            "SELECT COUNT(*) FROM CheckIns c WHERE NOT EXISTS ("
            "SELECT 1 FROM SubscriptionMembers sm "
            "JOIN Subscriptions s ON s.subscription_id=sm.subscription_id "
            "WHERE sm.member_id=c.member_id "
            "AND substr(c.checkin_at,1,10) BETWEEN s.start_date AND s.paid_through_date)"
        ).fetchone()[0], 0)

    def test_never_overwrites_live_or_existing_file(self):
        self.seed()
        before = snapshot(self.path)
        with self.assertRaises(FileExistsError):
            make_demo(self.path)
        self.assertEqual(snapshot(self.path), before)
        with self.assertRaises(ValueError):
            make_demo(DEFAULT_DB_PATH)
        existing = Path(self.temp.name) / "other.db"
        existing.write_text("do not overwrite", encoding="utf-8")
        with self.assertRaises(FileExistsError):
            make_demo(existing)
        self.assertEqual(existing.read_text(encoding="utf-8"), "do not overwrite")


if __name__ == "__main__":
    unittest.main()
