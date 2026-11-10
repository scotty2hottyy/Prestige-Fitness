"""Automated tests for member data isolation and prevention of cross-account data access."""

from pathlib import Path
import tempfile
import unittest

from app import create_app
from database.connection import initialize_database
from database.migrations import apply_migrations
from services.auth import ROLE_USER, create_user_account
from services.billing import generate_invoice
from services.members import create_member, get_member
from services.subscriptions import create_subscription


class MemberIsolationTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        self.db_path = Path(self.tempdir.name) / "test_isolation.db"
        self.db = initialize_database(self.db_path)
        apply_migrations(self.db)

        # Seed staff & plan
        self.db.execute(
            "INSERT INTO Staff (staff_id, first_name, last_name, email, role, employment_status) "
            "VALUES (1, 'Front', 'Desk', 'front@example.org', 'front_desk', 'active')"
        )
        self.db.execute(
            "INSERT INTO MembershipPlans "
            "(plan_id, plan_name, plan_category, monthly_price_cents, annual_price_cents, max_members, signup_commission_cents, is_available) "
            "VALUES (1, 'Basic Individual', 'individual', 5000, 50000, 1, 1000, 1), "
            "       (2, 'Family Plus', 'family', 10000, 100000, 4, 3000, 1)"
        )
        self.db.commit()

        # Create two separate members: Member A and Member B
        self.member_a_id = create_member(
            self.db,
            first_name="Alice",
            last_name="Anderson",
            date_of_birth="1990-01-01",
            email="alice@example.org",
            phone="555-0101",
            street_address="100 Alice Way",
        )
        self.member_b_id = create_member(
            self.db,
            first_name="Bob",
            last_name="Baker",
            date_of_birth="1992-02-02",
            email="bob@example.org",
            phone="555-0202",
            street_address="200 Bob Blvd",
        )

        # Subscriptions for A and B
        self.sub_a = create_subscription(
            self.db,
            plan_id=1,
            primary_member_id=self.member_a_id,
            signup_staff_id=1,
            start_date="2026-11-01",
            billing_frequency="monthly",
            member_ids=[self.member_a_id],
        )
        self.sub_b = create_subscription(
            self.db,
            plan_id=2,
            primary_member_id=self.member_b_id,
            signup_staff_id=1,
            start_date="2026-11-01",
            billing_frequency="monthly",
            member_ids=[self.member_b_id],
        )

        # Invoices for A and B
        self.inv_a = generate_invoice(
            self.db,
            self.sub_a["subscription_id"],
            period_start="2026-11-01",
            period_end="2026-11-30",
            issued_date="2026-11-01",
            due_date="2026-11-10",
        )
        self.inv_b = generate_invoice(
            self.db,
            self.sub_b["subscription_id"],
            period_start="2026-11-01",
            period_end="2026-11-30",
            issued_date="2026-11-01",
            due_date="2026-11-10",
        )

        # Check-in for B only
        self.db.execute(
            "INSERT INTO CheckIns (member_id, recorded_by_staff_id, checkin_at, checkout_at) "
            "VALUES (?, 1, '2026-11-05T09:00:00Z', '2026-11-05T10:30:00Z')",
            (self.member_b_id,),
        )
        self.db.commit()
        self.addCleanup(self.db.close)

        # Create user accounts
        self.user_a = create_user_account(
            self.db,
            username="alice_user",
            email="alice@example.org",
            password="PasswordAlice2026!",
            role=ROLE_USER,
            member_id=self.member_a_id,
            must_change_password=0,
        )
        self.user_b = create_user_account(
            self.db,
            username="bob_user",
            email="bob@example.org",
            password="PasswordBob2026!",
            role=ROLE_USER,
            member_id=self.member_b_id,
            must_change_password=0,
        )

        self.app = create_app(database_path=self.db_path)
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()

    def login_as(self, user):
        with self.client.session_transaction() as sess:
            sess["user_id"] = user["user_id"]
            sess["username"] = user["username"]
            sess["email"] = user["email"]
            sess["role"] = user["role"]
            sess["member_id"] = user["member_id"]
            sess["_csrf_token"] = "csrf_secret"

    def test_member_a_cannot_see_member_b_profile(self):
        self.login_as(self.user_a)
        res = self.client.get("/portal/profile")
        self.assertEqual(res.status_code, 200)
        self.assertIn(b"Alice Anderson", res.data)
        self.assertIn(b"100 Alice Way", res.data)
        self.assertNotIn(b"Bob Baker", res.data)
        self.assertNotIn(b"200 Bob Blvd", res.data)

    def test_member_a_cannot_see_member_b_subscriptions(self):
        self.login_as(self.user_a)
        res = self.client.get("/portal/subscriptions")
        self.assertEqual(res.status_code, 200)
        # Alice is on Basic Individual (#sub_a)
        self.assertIn(b"Basic Individual", res.data)
        # Bob is on Family Plus (#sub_b)
        self.assertNotIn(b"Family Plus", res.data)
        self.assertNotIn(b"Bob Baker", res.data)

    def test_member_a_cannot_see_member_b_billing(self):
        self.login_as(self.user_a)
        res = self.client.get("/portal/billing")
        self.assertEqual(res.status_code, 200)
        self.assertIn(f"#{self.inv_a['invoice_id']}".encode(), res.data)
        self.assertNotIn(f"#{self.inv_b['invoice_id']}".encode(), res.data)

    def test_member_a_cannot_see_member_b_attendance(self):
        self.login_as(self.user_a)
        res = self.client.get("/portal/attendance")
        self.assertEqual(res.status_code, 200)
        # Alice has 0 visits
        self.assertIn(b"No attendance records found", res.data)
        self.assertNotIn(b"2026-11-05T09:00:00Z", res.data)

    def test_member_a_profile_edit_does_not_modify_member_b(self):
        self.login_as(self.user_a)
        res = self.client.post(
            "/portal/profile/edit",
            data={
                "csrf_token": "csrf_secret",
                "phone": "555-9999",
                "street_address": "999 Updated Lane",
                "city": "Metropolis",
                "state": "LA",
                "postal_code": "70803",
                "emergency_contact_name": "Emergency Contact A",
                "emergency_contact_phone": "555-8888",
            },
        )
        self.assertEqual(res.status_code, 302)

        # Verify Alice updated
        alice = get_member(self.db, self.member_a_id)
        self.assertEqual(alice["phone"], "555-9999")
        self.assertEqual(alice["street_address"], "999 Updated Lane")

        # Verify Bob remains completely unchanged
        bob = get_member(self.db, self.member_b_id)
        self.assertEqual(bob["phone"], "555-0202")
        self.assertEqual(bob["street_address"], "200 Bob Blvd")


if __name__ == "__main__":
    unittest.main()
