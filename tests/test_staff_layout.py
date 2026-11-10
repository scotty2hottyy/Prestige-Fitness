"""Issue #21: five staff pages, shared layout, read-only SQL and validation."""
from pathlib import Path
import re
import tempfile
import unittest

from app import create_app
from database.connection import initialize_database
from services.members import create_member


class StaffLayoutTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "ui.db"
        self.db = initialize_database(self.path)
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

    def test_all_five_pages_accessible_with_navigation(self):
        for endpoint, label in (
            ("/", "Overview"), ("/members", "Members"),
            ("/subscriptions", "Subscriptions"), ("/billing", "Billing"),
            ("/attendance", "Attendance"),
        ):
            with self.subTest(endpoint=endpoint):
                response = self.client.get(endpoint)
                self.assertEqual(response.status_code, 200)
                self.assertIn(b"Prestige", response.data)
                self.assertIn(label.encode(), response.data)
                for link in (b'href="/"', b'href="/members"',
                             b'href="/subscriptions"', b'href="/billing"',
                             b'href="/attendance"'):
                    self.assertIn(link, response.data)

    def test_shared_styling_and_accessibility(self):
        body = self.client.get("/members").data
        self.assertIn(b'aria-label="Application navigation"', body)
        self.assertIn(b'aria-current="page"', body)
        self.assertIn(b'role="search"', body)
        self.assertIn(b'<main id="main-content"', body)
        css = self.client.get("/static/style.css")
        self.assertEqual(css.status_code, 200)
        self.assertIn(b".panel", css.data)
        self.assertIn(b"@media", css.data)

    def test_members_search_uses_existing_safe_service(self):
        member = create_member(
            self.db, first_name="Alpha", last_name="Smith",
            email="alpha@example.org", date_of_birth="1990-01-01",
        )
        create_member(
            self.db, first_name="Beta", last_name="Jones",
            email="beta@example.org", date_of_birth="1990-01-01",
        )
        body = self.client.get("/members?q=Alpha").data
        self.assertIn(b"Alpha Smith", body)
        self.assertNotIn(b"Beta Jones", body)
        self.assertIn(str(member).encode(), body)

    def test_member_search_does_not_execute_sql_input(self):
        create_member(
            self.db, first_name="Safe", last_name="Person",
            email="safe@example.org", date_of_birth="1990-01-01",
        )
        response = self.client.get("/members", query_string={
            "q": "' OR 1=1 --"
        })
        self.assertEqual(response.status_code, 200)
        self.assertNotIn(b"Safe Person", response.data)
        self.assertEqual(self.db.execute(
            "SELECT COUNT(*) FROM Members"
        ).fetchone()[0], 1)

    def test_oversized_search_returns_useful_validation_error(self):
        response = self.client.get("/members", query_string={"q": "x" * 101})
        self.assertEqual(response.status_code, 400)
        self.assertIn(b"100 characters or fewer", response.data)
        self.assertIn(b'role="alert"', response.data)

    def test_html_escapes_dynamic_member_names_and_query(self):
        create_member(
            self.db, first_name="<script>", last_name="Example",
            email="escape@example.org", date_of_birth="1990-01-01",
        )
        response = self.client.get("/members")
        self.assertNotIn(b"<script>", response.data)
        self.assertIn(b"&lt;script&gt;", response.data)
        query = self.client.get("/members", query_string={"q": "<img src=x>"})
        self.assertNotIn(b"<img src=x>", query.data)

    def test_missing_database_does_not_create_file(self):
        missing = Path(self.temp.name) / "never-created.db"
        client = create_app(database_path=missing).test_client()
        self.login(client)
        response = client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"No application database found", response.data)
        self.assertFalse(missing.exists())

    def test_uninitialized_database_returns_safe_error(self):
        empty = Path(self.temp.name) / "empty.db"
        empty.touch()
        client = create_app(database_path=empty).test_client()
        self.login(client)
        response = client.get("/members")
        self.assertEqual(response.status_code, 503)
        self.assertIn(b"database could not be read", response.data)
        self.assertNotIn(str(empty).encode(), response.data)

    def test_pages_are_read_only(self):
        first = self.db.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type='table'"
        ).fetchone()[0]
        for route in ("/", "/members", "/subscriptions", "/billing", "/attendance"):
            self.client.get(route)
            self.assertEqual(self.client.post(route).status_code, 405)
        after = self.db.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type='table'"
        ).fetchone()[0]
        self.assertEqual(first, after)
        self.assertEqual(self.db.execute(
            "SELECT COUNT(*) FROM Members"
        ).fetchone()[0], 0)

    def test_billing_readout_only_counts_successful_payments(self):
        self.db.execute(
            "INSERT INTO MembershipPlans(plan_id,plan_name,plan_category,"
            "monthly_price_cents,annual_price_cents,max_members,"
            "signup_commission_cents,is_available) "
            "VALUES (1,'Basic','individual',8000,80000,1,1000,1)"
        )
        self.db.execute(
            "INSERT INTO Staff(staff_id,first_name,last_name,email,role,"
            "employment_status) VALUES "
            "(1,'Demo','Staff','staff@example.org','front_desk','active')"
        )
        self.db.commit()
        from services.subscriptions import create_subscription
        from services.billing import generate_invoice
        m = create_member(
            self.db, first_name="One", last_name="Member",
            email="one@example.org", date_of_birth="1990-01-01",
        )
        s = create_subscription(
            self.db, plan_id=1, primary_member_id=m, signup_staff_id=1,
            start_date="2026-10-01", billing_frequency="monthly",
        )
        i = generate_invoice(
            self.db, s["subscription_id"], period_start="2026-10-01",
            period_end="2026-10-31", issued_date="2026-10-01",
            due_date="2026-10-05",
        )
        self.db.execute(
            "INSERT INTO Payments(invoice_id,recorded_by_staff_id,"
            "payment_at,amount_cents,payment_method,payment_result) "
            "VALUES (?,1,'2026-10-02T10:00:00Z',3000,'cash','success')",
            (i["invoice_id"],),
        )
        self.db.execute(
            "INSERT INTO Payments(invoice_id,recorded_by_staff_id,"
            "payment_at,amount_cents,payment_method,payment_result) "
            "VALUES (?,1,'2026-10-03T10:00:00Z',5000,'card','failure')",
            (i["invoice_id"],),
        )
        self.db.commit()
        response = self.client.get("/billing")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"8000", response.data)
        self.assertIn(b"3000", response.data)
        self.assertIn(b"5000", response.data)

    def test_admin_retains_admin_nav_on_attendance_and_member_pages(self):
        admin_client = self.app.test_client()
        self.login(admin_client, role="admin")

        member_id = create_member(
            self.db, first_name="Admin", last_name="Tester",
            email="admintester@example.org", date_of_birth="1990-01-01",
        )

        for endpoint in (
            "/",
            "/members",
            "/members/new",
            f"/members/{member_id}",
            f"/members/{member_id}/edit",
            "/subscriptions",
            "/billing",
            "/attendance",
        ):
            with self.subTest(endpoint=endpoint):
                res = admin_client.get(endpoint)
                self.assertEqual(res.status_code, 200)
                self.assertIn(b"User Management", res.data)
                self.assertIn(b'href="/admin/users"', res.data)
                self.assertIn(b"Admin Settings", res.data)
                self.assertIn(b'href="/admin/settings"', res.data)
                self.assertIn(b'href="/attendance"', res.data)

    def test_staff_nav_does_not_contain_admin_links_on_attendance_or_member_pages(self):
        staff_client = self.app.test_client()
        self.login(staff_client, role="staff")

        for endpoint in ("/attendance", "/members/new", "/members"):
            with self.subTest(endpoint=endpoint):
                res = staff_client.get(endpoint)
                self.assertEqual(res.status_code, 200)
                self.assertNotIn(b"User Management", res.data)
                self.assertNotIn(b'href="/admin/users"', res.data)
                self.assertNotIn(b"Admin Settings", res.data)
                self.assertNotIn(b'href="/admin/settings"', res.data)
                self.assertIn(b'href="/attendance"', res.data)

    def test_sidebar_sticky_and_logout_positioning_css(self):
        res = self.client.get("/static/style.css")
        self.assertEqual(res.status_code, 200)
        css = res.data.decode("utf-8")
        res.close()

        # Verify sidebar has position: sticky, top: 0, height: 100vh, overflow-y: auto
        self.assertIn("position: sticky", css)
        self.assertIn("top: 0", css)
        self.assertIn("height: 100vh", css)
        self.assertIn("overflow-y: auto", css)

        # Verify .sidebar-auth-actions does NOT have margin-top: auto
        # Find .sidebar-auth-actions rule block
        auth_action_match = re.search(r"\.sidebar-auth-actions\s*\{([^}]+)\}", css)
        self.assertIsNotNone(auth_action_match)
        self.assertNotIn("margin-top: auto", auth_action_match.group(1))

        # Verify mobile media query resets sidebar positioning
        media_section = css[css.find("@media (max-width: 720px)"):css.find("/* Issue #22")]
        self.assertIn(".sidebar { position: static; height: auto; overflow-y: visible;", media_section)


if __name__ == "__main__":
    unittest.main()
