"""Issue #25: browser attendance lookup, check-in, and check-out tests."""
from pathlib import Path
import re
import tempfile
import unittest

from app import create_app
from database.connection import initialize_database
from services.members import create_member
from services.billing import generate_invoice
from services.payments import record_payment
from services.subscriptions import create_subscription, update_lifecycle


class AttendanceInterfaceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "attendance_web.db"
        self.db = initialize_database(self.path)

        self.db.execute(
            "INSERT INTO MembershipPlans "
            "(plan_id,plan_name,plan_category,monthly_price_cents,"
            "annual_price_cents,max_members,signup_commission_cents,is_available) "
            "VALUES (1,'Basic','individual',5000,50000,1,2000,1)"
        )
        self.db.execute(
            "INSERT INTO Staff "
            "(staff_id,first_name,last_name,email,role,employment_status) "
            "VALUES (1,'Alex','Staff','alex@example.org','front_desk','active')"
        )
        self.db.commit()

        self.member_id = create_member(
            self.db,
            first_name="Taylor",
            last_name="Member",
            date_of_birth="1992-05-01",
            email="taylor@example.org",
        )

        self.subscription_id = create_subscription(
            self.db,
            plan_id=1,
            primary_member_id=self.member_id,
            signup_staff_id=1,
            start_date="2026-11-01",
            billing_frequency="monthly",
            member_ids=[self.member_id],
        )["subscription_id"]

        invoice_id = generate_invoice(
            self.db,
            self.subscription_id,
            period_start="2026-11-01",
            period_end="2026-11-30",
            issued_date="2026-11-01",
            due_date="2026-11-10",
        )["invoice_id"]

        record_payment(
            self.db,
            invoice_id,
            recorded_by_staff_id=1,
            payment_at="2026-11-02T10:00:00Z",
            amount_cents=5000,
            payment_method="cash",
            payment_result="success",
        )

        update_lifecycle(self.db, self.subscription_id, status="active")
        self.db.execute(
            "UPDATE Subscriptions SET paid_through_date='2026-11-30' "
            "WHERE subscription_id=?",
            (self.subscription_id,),
        )
        self.db.commit()

        self.addCleanup(self.db.close)
        self.app = create_app(database_path=self.path)
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()
        self.login(self.client)

    def login(self, client, role="staff"):
        with client.session_transaction() as sess:
            sess["user_id"] = 1
            sess["username"] = "staff_demo"
            sess["role"] = role
            sess["staff_id"] = 1

    def token(self):
        response = self.client.get(
    f"/attendance?member_id={self.member_id}"
)
        self.assertEqual(response.status_code, 200)
        match = re.search(
            rb'name="csrf_token" value="([a-f0-9]+)"',
            response.data,
        )
        self.assertIsNotNone(match)
        return match.group(1).decode()

    def test_attendance_page_loads(self):
        response = self.client.get("/attendance")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Find a member", response.data)

    def test_member_search_and_history_page(self):
        response = self.client.get("/attendance?q=Taylor")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Taylor Member", response.data)

        selected = self.client.get(
            f"/attendance?member_id={self.member_id}&q=Taylor"
        )
        self.assertEqual(selected.status_code, 200)
        self.assertIn(b"Member attendance", selected.data)
        self.assertIn(
            f"/attendance?member_id={self.member_id}&amp;q=Taylor&amp;page=1#member-attendance".encode(),
            response.data,
        )

    def test_successful_checkin_and_checkout(self):
        token = self.token()
        checked_in = self.client.post(
            "/attendance/checkin",
            data={
                "csrf_token": token,
                "member_id": str(self.member_id),
                "staff_id": "1",
                "q": "Taylor",
            },
        )
        self.assertEqual(checked_in.status_code, 303)

        visit = self.db.execute(
            "SELECT checkin_id, checkout_at FROM CheckIns WHERE member_id=?",
            (self.member_id,),
        ).fetchone()
        self.assertIsNotNone(visit)
        self.assertIsNone(visit["checkout_at"])

        checked_out = self.client.post(
            "/attendance/checkout",
            data={
                "csrf_token": token,
                "member_id": str(self.member_id),
                "checkin_id": str(visit["checkin_id"]),
                "staff_id": "1",
                "q": "Taylor",
            },
        )
        self.assertEqual(checked_out.status_code, 303)

        saved = self.db.execute(
            "SELECT checkout_at FROM CheckIns WHERE checkin_id=?",
            (visit["checkin_id"],),
        ).fetchone()
        self.assertIsNotNone(saved["checkout_at"])

    def test_ineligible_staff_is_rejected_without_checkin(self):
        response = self.client.post(
            "/attendance/checkin",
            data={
                "csrf_token": self.token(),
                "member_id": str(self.member_id),
                "staff_id": "9999",
                "q": "Taylor",
            },
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            self.db.execute("SELECT COUNT(*) FROM CheckIns").fetchone()[0],
            0,
        )

    def test_missing_csrf_token_is_rejected(self):
        response = self.client.post(
            "/attendance/checkin",
            data={
                "member_id": str(self.member_id),
                "staff_id": "1",
            },
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            self.db.execute("SELECT COUNT(*) FROM CheckIns").fetchone()[0],
            0,
        )

    def test_unknown_member_returns_404(self):
        response = self.client.get("/attendance?member_id=9999")
        self.assertEqual(response.status_code, 404)

    def test_admin_nav_on_attendance_includes_admin_links(self):
        admin_client = self.app.test_client()
        self.login(admin_client, role="admin")
        response = admin_client.get("/attendance")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"User Management", response.data)
        self.assertIn(b'href="/admin/users"', response.data)
        self.assertIn(b"Admin Settings", response.data)
        self.assertIn(b'href="/admin/settings"', response.data)


if __name__ == "__main__":
    unittest.main()
