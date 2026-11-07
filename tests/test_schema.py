"""SQLite schema-only tests for Issue #7. No Flask or external DB."""
import sqlite3
import unittest
from pathlib import Path

SCHEMA = Path(__file__).resolve().parents[1] / "database" / "schema.sql"


class SchemaTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.executescript(SCHEMA.read_text())
        self.db.execute("INSERT INTO Members(first_name,last_name,date_of_birth,email,registered_at,profile_status) VALUES ('A','Member','2000-01-01','a@example.com','2026-11-07T00:00:00Z','active')")
        self.db.execute("INSERT INTO Staff(first_name,last_name,email,role,employment_status) VALUES ('B','Staff','b@example.com','manager','active')")
        self.db.execute("INSERT INTO MembershipPlans(plan_name,plan_category,monthly_price_cents,annual_price_cents,max_members,signup_commission_cents,is_available) VALUES ('Basic','individual',1000,12000,1,1000,1)")
        self.db.execute("INSERT INTO Subscriptions(plan_id,primary_member_id,signup_staff_id,start_date,billing_frequency,agreed_price_cents,subscription_status,auto_renew,created_at) VALUES (1,1,1,'2026-11-01','monthly',1000,'active',1,'2026-11-01T00:00:00Z')")

    def tearDown(self):
        self.db.close()

    def test_ten_tables_and_seventeen_fks(self):
        names = [r[0] for r in self.db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
        self.assertEqual(len(names), 10)
        self.assertEqual(sum(len(self.db.execute(f'PRAGMA foreign_key_list({n})').fetchall()) for n in names), 17)
        self.assertEqual(self.db.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_invalid_fk(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("INSERT INTO CheckIns(member_id,recorded_by_staff_id,checkin_at) VALUES (999,1,'2026-11-07T10:00:00Z')")

    def test_unique_email_case_insensitive(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("INSERT INTO Members(first_name,last_name,date_of_birth,email,registered_at,profile_status) VALUES ('X','Y','1990-01-01','A@EXAMPLE.COM','2026-11-07T00:00:00Z','active')")

    def test_invalid_plan_values(self):
        for category, amount in [('individual', -1), ('invalid', 1000)]:
            with self.assertRaises(sqlite3.IntegrityError):
                self.db.execute("INSERT INTO MembershipPlans(plan_name,plan_category,monthly_price_cents,annual_price_cents,max_members,signup_commission_cents,is_available) VALUES (?,?,?,?,?,?,?)", ('Other',category,amount,12000,1,1000,1))

    def test_pending_plan_fields_paired(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("UPDATE Subscriptions SET pending_plan_effective_date='2026-12-01' WHERE subscription_id=1")

    def test_unique_open_roster(self):
        self.db.execute("INSERT INTO SubscriptionMembers(subscription_id,member_id,joined_date) VALUES (1,1,'2026-11-01')")
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("INSERT INTO SubscriptionMembers(subscription_id,member_id,joined_date) VALUES (1,1,'2026-11-02')")
        self.db.execute("UPDATE SubscriptionMembers SET left_date='2026-11-05' WHERE subscription_member_id=1")
        self.db.execute("INSERT INTO SubscriptionMembers(subscription_id,member_id,joined_date) VALUES (1,1,'2026-11-06')")

    def test_one_commission_per_subscription(self):
        self.db.execute("INSERT INTO Commissions(subscription_id,staff_id,amount_cents,commission_status,created_at) VALUES (1,1,1000,'pending','2026-11-01T00:00:00Z')")
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("INSERT INTO Commissions(subscription_id,staff_id,amount_cents,commission_status,created_at) VALUES (1,1,1000,'pending','2026-11-01T00:00:00Z')")

    def test_unique_invoice_and_money_check(self):
        insert = "INSERT INTO Invoices(subscription_id,billing_period_start,billing_period_end,issued_date,due_date,total_cents,is_voided,created_at) VALUES (1,'2026-11-01','2026-11-30','2026-11-01','2026-11-10',?,0,'2026-11-01T00:00:00Z')"
        self.db.execute(insert, (1000,))
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute(insert, (1000,))
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("UPDATE Invoices SET total_cents=-1 WHERE invoice_id=1")

    def test_request_requires_plan_for_upgrade(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("INSERT INTO MembershipRequests(subscription_id,requested_by_member_id,request_type,request_status,submitted_at) VALUES (1,1,'upgrade','pending','2026-11-07T00:00:00Z')")

    def test_only_one_open_checkin(self):
        self.db.execute("INSERT INTO CheckIns(member_id,recorded_by_staff_id,checkin_at) VALUES (1,1,'2026-11-07T12:00:00Z')")
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("INSERT INTO CheckIns(member_id,recorded_by_staff_id,checkin_at) VALUES (1,1,'2026-11-07T13:00:00Z')")
        self.db.execute("UPDATE CheckIns SET checkout_at='2026-11-07T12:30:00Z' WHERE checkin_id=1")
        self.db.execute("INSERT INTO CheckIns(member_id,recorded_by_staff_id,checkin_at) VALUES (1,1,'2026-11-07T13:00:00Z')")


if __name__ == "__main__":
    unittest.main()
