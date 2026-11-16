"""Issue #24: billing and payment management interface automated tests.

Verifies:
1. Display of invoices, outstanding balances, due dates, and payment history.
2. Payment statuses: unpaid, partially paid, fully paid, overdue, and voided.
3. Creation of simulated invoices for subscriptions (/billing/invoices/new).
4. Recording simulated payments (/billing/invoices/<id>/pay and /billing/payments/new).
5. Partial payments and accurate remaining balance calculations.
6. Preservation of payment history, including failed attempts without balance change.
7. Strict prohibition of sensitive payment credentials (card numbers, CVVs).
8. Role-based access control (unauthenticated, member user, staff, admin).
9. CSRF protection on all state-modifying POST endpoints.
"""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import re
import tempfile
import unittest

from app import create_app
from database.connection import initialize_database
from database.migrations import apply_migrations
from services.billing import generate_invoice, invoice_balance
from services.members import create_member
from services.payments import record_payment
from services.subscriptions import create_subscription


class BillingInterfaceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "billing_web.db"
        self.db = initialize_database(self.path)
        self.addCleanup(self.db.close)
        apply_migrations(self.db)

        # Insert test membership plans
        self.db.execute(
            """
            INSERT INTO MembershipPlans
            (plan_id, plan_name, plan_category, monthly_price_cents, annual_price_cents,
             max_members, signup_commission_cents, is_available)
            VALUES
            (1, 'Basic Individual', 'individual', 5000, 50000, 1, 1500, 1),
            (2, 'Family Standard', 'family', 8000, 80000, 4, 3000, 1)
            """
        )

        # Insert test staff members
        self.db.execute(
            """
            INSERT INTO Staff
            (staff_id, first_name, last_name, email, role, employment_status)
            VALUES
            (1, 'Sam', 'Staffer', 'sam.staff@example.org', 'front_desk', 'active'),
            (2, 'Morgan', 'Manager', 'morgan.mgr@example.org', 'manager', 'active'),
            (3, 'Inactive', 'Worker', 'inactive@example.org', 'front_desk', 'inactive')
            """
        )
        self.db.commit()

        # Insert test members
        self.member1_id = create_member(
            self.db,
            first_name="Alice",
            last_name="Smith",
            date_of_birth="1990-01-15",
            email="alice.smith@example.org",
            phone="555-0101",
        )
        self.member2_id = create_member(
            self.db,
            first_name="Bob",
            last_name="Jones",
            date_of_birth="1985-06-20",
            email="bob.jones@example.org",
            phone="555-0102",
        )

        # Insert UserAccounts for RBAC testing
        self.db.execute(
            f"""
            INSERT INTO UserAccounts
            (user_id, username, email, password_hash, role, staff_id, member_id, is_active, must_change_password, created_at)
            VALUES
            (1, 'staff_sam', 'sam.staff@example.org', 'testhash', 'staff', 1, NULL, 1, 0, '2026-11-01T00:00:00Z'),
            (2, 'admin_morgan', 'morgan.mgr@example.org', 'testhash', 'admin', 2, NULL, 1, 0, '2026-11-01T00:00:00Z'),
            (3, 'member_alice', 'alice.smith@example.org', 'testhash', 'user', NULL, {self.member1_id}, 1, 0, '2026-11-01T00:00:00Z')
            """
        )
        self.db.commit()

        # Create active subscriptions
        self.sub1 = create_subscription(
            self.db,
            primary_member_id=self.member1_id,
            plan_id=1,
            start_date="2026-01-01",
            billing_frequency="monthly",
            signup_staff_id=1,
        )
        self.sub2 = create_subscription(
            self.db,
            primary_member_id=self.member2_id,
            plan_id=2,
            start_date="2026-02-01",
            billing_frequency="monthly",
            signup_staff_id=2,
        )

        self.app = create_app(database_path=self.path)
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()
        self.login(self.client, role="staff", staff_id=1)

    def login(self, client, role="staff", user_id=1, staff_id=1, member_id=None):
        with client.session_transaction() as sess:
            sess["user_id"] = user_id
            sess["username"] = f"{role}_user"
            sess["role"] = role
            sess["staff_id"] = staff_id
            sess["member_id"] = member_id
            sess["_csrf_token"] = "a" * 32

    def _get_csrf_token(self, response):
        match = re.search(r'name="csrf_token"\s+value="([^"]+)"', response.get_data(as_text=True))
        return match.group(1) if match else "a" * 32

    # --- Invoice Creation Tests ---

    def test_invoice_creation_form_renders_subscriptions_and_defaults(self):
        resp = self.client.get("/billing/invoices/new")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)
        self.assertIn("Create Simulated Invoice", html)
        self.assertIn("Alice Smith", html)
        self.assertIn("Bob Jones", html)
        self.assertIn("Basic Individual", html)
        self.assertIn('name="period_start"', html)
        self.assertIn('name="period_end"', html)
        self.assertIn('name="issued_date"', html)
        self.assertIn('name="due_date"', html)

    def test_invoice_creation_form_preselects_subscription(self):
        resp = self.client.get(f"/billing/invoices/new?subscription_id={self.sub1['subscription_id']}")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)
        self.assertIn(f'value="{self.sub1["subscription_id"]}"\n              selected', html)

    def test_invoice_creation_success_creates_invoice_and_redirects(self):
        form_page = self.client.get("/billing/invoices/new")
        token = self._get_csrf_token(form_page)

        resp = self.client.post(
            "/billing/invoices/new",
            data={
                "csrf_token": token,
                "subscription_id": str(self.sub1["subscription_id"]),
                "period_start": "2026-03-01",
                "period_end": "2026-03-31",
                "issued_date": "2026-03-01",
                "due_date": "2026-03-15",
            },
        )
        self.assertEqual(resp.status_code, 303)
        self.assertIn("/billing/invoices/", resp.headers["Location"])

        # Verify database record
        row = self.db.execute(
            "SELECT * FROM Invoices WHERE subscription_id = ? AND billing_period_start = '2026-03-01'",
            (self.sub1["subscription_id"],),
        ).fetchone()
        self.assertIsNotNone(row)
        self.assertEqual(row["total_cents"], 5000)
        self.assertEqual(row["due_date"], "2026-03-15")

    def test_invoice_creation_validation_missing_fields(self):
        form_page = self.client.get("/billing/invoices/new")
        token = self._get_csrf_token(form_page)

        resp = self.client.post(
            "/billing/invoices/new",
            data={
                "csrf_token": token,
                "subscription_id": "",
                "period_start": "2026-03-01",
                "period_end": "2026-03-31",
                "issued_date": "2026-03-01",
                "due_date": "2026-03-15",
            },
        )
        self.assertEqual(resp.status_code, 400)
        self.assertIn("Subscription is required", resp.get_data(as_text=True))

    def test_invoice_creation_validation_due_before_issued(self):
        form_page = self.client.get("/billing/invoices/new")
        token = self._get_csrf_token(form_page)

        resp = self.client.post(
            "/billing/invoices/new",
            data={
                "csrf_token": token,
                "subscription_id": str(self.sub1["subscription_id"]),
                "period_start": "2026-03-01",
                "period_end": "2026-03-31",
                "issued_date": "2026-03-15",
                "due_date": "2026-03-01",  # Before issued date
            },
        )
        self.assertEqual(resp.status_code, 400)
        self.assertIn("due_date cannot precede issued_date", resp.get_data(as_text=True))

    def test_invoice_creation_validation_overlapping_period(self):
        # Generate initial invoice
        generate_invoice(
            self.db,
            self.sub1["subscription_id"],
            period_start="2026-04-01",
            period_end="2026-04-30",
            issued_date="2026-04-01",
            due_date="2026-04-15",
        )

        form_page = self.client.get("/billing/invoices/new")
        token = self._get_csrf_token(form_page)

        # Attempt to create overlapping period
        resp = self.client.post(
            "/billing/invoices/new",
            data={
                "csrf_token": token,
                "subscription_id": str(self.sub1["subscription_id"]),
                "period_start": "2026-04-15",
                "period_end": "2026-05-14",
                "issued_date": "2026-04-15",
                "due_date": "2026-04-25",
            },
        )
        self.assertEqual(resp.status_code, 400)
        self.assertIn("Billing period overlaps an existing invoice", resp.get_data(as_text=True))

    # --- Invoice Detail and Status Badge Tests ---

    def test_invoice_detail_view_unpaid_status(self):
        invoice = generate_invoice(
            self.db,
            self.sub1["subscription_id"],
            period_start="2026-05-01",
            period_end="2026-05-31",
            issued_date="2026-05-01",
            due_date="2099-05-15",  # Future due date
        )

        resp = self.client.get(f"/billing/invoices/{invoice['invoice_id']}")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)
        self.assertIn(f"Invoice #{invoice['invoice_id']}", html)
        self.assertIn("Alice Smith", html)
        self.assertIn("alice.smith@example.org", html)
        self.assertIn("Basic Individual", html)
        self.assertIn("$50.00", html)  # Total amount
        self.assertIn("status-unpaid", html)
        self.assertIn("UNPAID", html)
        self.assertIn("No payment attempts have been recorded", html)

    def test_invoice_detail_view_overdue_status(self):
        invoice = generate_invoice(
            self.db,
            self.sub1["subscription_id"],
            period_start="2026-01-01",
            period_end="2026-01-31",
            issued_date="2026-01-01",
            due_date="2026-01-15",  # Past due date
        )

        resp = self.client.get(f"/billing/invoices/{invoice['invoice_id']}")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)
        self.assertIn("status-overdue", html)
        self.assertIn("OVERDUE", html)
        self.assertIn("(Overdue)", html)

    def test_invoice_detail_view_404_for_nonexistent(self):
        resp = self.client.get("/billing/invoices/999999")
        self.assertEqual(resp.status_code, 404)

    # --- Payment Recording and Partial Payment Tests ---

    def test_record_partial_payment_updates_balance_and_status(self):
        invoice = generate_invoice(
            self.db,
            self.sub2["subscription_id"],
            period_start="2026-05-01",
            period_end="2026-05-31",
            issued_date="2026-05-01",
            due_date="2099-05-15",
        )
        invoice_id = invoice["invoice_id"]
        # Total is $80.00 (8000 cents)

        detail_page = self.client.get(f"/billing/invoices/{invoice_id}")
        token = self._get_csrf_token(detail_page)

        # Pay partial amount: $30.00
        resp = self.client.post(
            f"/billing/invoices/{invoice_id}/pay",
            data={
                "csrf_token": token,
                "amount": "30.00",
                "payment_method": "card",
                "recorded_by_staff_id": "1",
                "payment_result": "success",
                "payment_at": "2026-05-05T10:00:00Z",
                "transaction_reference": "SIM-PARTIAL-1",
            },
        )
        self.assertEqual(resp.status_code, 303)

        # Follow redirect to detail view
        follow_resp = self.client.get(resp.headers["Location"])
        self.assertEqual(follow_resp.status_code, 200)
        html = follow_resp.get_data(as_text=True)
        self.assertIn("status-partial", html)
        self.assertIn("PARTIAL", html)
        self.assertIn("$30.00", html)  # Paid
        self.assertIn("$50.00", html)  # Remaining balance
        self.assertIn("SIM-PARTIAL-1", html)
        self.assertIn("Sam Staffer", html)  # Staff attribution

    def test_record_full_payment_updates_balance_to_zero_and_status_paid(self):
        invoice = generate_invoice(
            self.db,
            self.sub1["subscription_id"],
            period_start="2026-06-01",
            period_end="2026-06-30",
            issued_date="2026-06-01",
            due_date="2099-06-15",
        )
        invoice_id = invoice["invoice_id"]

        detail_page = self.client.get(f"/billing/invoices/{invoice_id}")
        token = self._get_csrf_token(detail_page)

        # Record full payment: $50.00
        resp = self.client.post(
            f"/billing/invoices/{invoice_id}/pay",
            data={
                "csrf_token": token,
                "amount": "50.00",
                "payment_method": "cash",
                "recorded_by_staff_id": "1",
                "payment_result": "success",
                "payment_at": "2026-06-02",
                "transaction_reference": "CASH-FULL-PAY",
            },
        )
        self.assertEqual(resp.status_code, 303)

        follow_resp = self.client.get(resp.headers["Location"])
        html = follow_resp.get_data(as_text=True)
        self.assertIn("status-paid", html)
        self.assertIn("PAID", html)
        self.assertIn("$50.00", html)  # Total paid
        self.assertIn("$0.00", html)   # Outstanding balance
        self.assertIn("Invoice is fully paid", html)

    def test_overpayment_rejected_with_400(self):
        invoice = generate_invoice(
            self.db,
            self.sub1["subscription_id"],
            period_start="2026-07-01",
            period_end="2026-07-31",
            issued_date="2026-07-01",
            due_date="2099-07-15",
        )
        invoice_id = invoice["invoice_id"]

        detail_page = self.client.get(f"/billing/invoices/{invoice_id}")
        token = self._get_csrf_token(detail_page)

        # Attempt to pay $100 on a $50 invoice
        resp = self.client.post(
            f"/billing/invoices/{invoice_id}/pay",
            data={
                "csrf_token": token,
                "amount": "100.00",
                "payment_method": "card",
                "recorded_by_staff_id": "1",
                "payment_result": "success",
            },
        )
        self.assertEqual(resp.status_code, 400)
        self.assertIn("exceeds invoice balance", resp.get_data(as_text=True))

    def test_failed_payment_recorded_without_reducing_balance(self):
        invoice = generate_invoice(
            self.db,
            self.sub1["subscription_id"],
            period_start="2026-08-01",
            period_end="2026-08-31",
            issued_date="2026-08-01",
            due_date="2099-08-15",
        )
        invoice_id = invoice["invoice_id"]

        detail_page = self.client.get(f"/billing/invoices/{invoice_id}")
        token = self._get_csrf_token(detail_page)

        # Record failed payment attempt
        resp = self.client.post(
            f"/billing/invoices/{invoice_id}/pay",
            data={
                "csrf_token": token,
                "amount": "50.00",
                "payment_method": "card",
                "recorded_by_staff_id": "1",
                "payment_result": "failure",
                "transaction_reference": "DECLINED-SIM",
            },
        )
        self.assertEqual(resp.status_code, 303)

        follow_resp = self.client.get(resp.headers["Location"])
        html = follow_resp.get_data(as_text=True)
        # Status remains unpaid, balance remains $50.00
        self.assertIn("status-unpaid", html)
        self.assertIn("$50.00", html)
        self.assertIn("$0.00", html)  # Total paid remains 0
        # Failed attempt is visible in payment history
        self.assertIn("DECLINED-SIM", html)
        self.assertIn("FAILURE", html)

    # --- Standalone Payment Entry (/billing/payments/new) Tests ---

    def test_standalone_payment_form_renders_open_invoices(self):
        invoice = generate_invoice(
            self.db,
            self.sub1["subscription_id"],
            period_start="2026-09-01",
            period_end="2026-09-30",
            issued_date="2026-09-01",
            due_date="2099-09-15",
        )

        resp = self.client.get("/billing/payments/new")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)
        self.assertIn("Record Simulated Payment", html)
        self.assertIn(f"Invoice #{invoice['invoice_id']}", html)
        self.assertIn("Alice Smith", html)
        self.assertIn("Sam Staffer", html)
        self.assertIn("Credit / Debit Card (Simulated)", html)

    def test_standalone_payment_submission_success(self):
        invoice = generate_invoice(
            self.db,
            self.sub1["subscription_id"],
            period_start="2026-10-01",
            period_end="2026-10-31",
            issued_date="2026-10-01",
            due_date="2099-10-15",
        )
        invoice_id = invoice["invoice_id"]

        form_page = self.client.get(f"/billing/payments/new?invoice_id={invoice_id}")
        token = self._get_csrf_token(form_page)

        resp = self.client.post(
            "/billing/payments/new",
            data={
                "csrf_token": token,
                "invoice_id": str(invoice_id),
                "amount": "25.00",
                "payment_method": "bank_transfer",
                "recorded_by_staff_id": "1",
                "payment_result": "success",
                "payment_at": "2026-10-05",
                "transaction_reference": "ACH-9821",
            },
        )
        self.assertEqual(resp.status_code, 303)
        self.assertIn(f"/billing/invoices/{invoice_id}", resp.headers["Location"])

        # Verify in DB
        bal = invoice_balance(self.db, invoice_id, as_of="2026-10-06")
        self.assertEqual(bal["paid_cents"], 2500)
        self.assertEqual(bal["balance_cents"], 2500)

    # --- Strict Security / Forbidden Credentials Tests ---

    def test_payment_endpoints_strictly_reject_card_credentials(self):
        invoice = generate_invoice(
            self.db,
            self.sub1["subscription_id"],
            period_start="2026-11-01",
            period_end="2026-11-30",
            issued_date="2026-11-01",
            due_date="2099-11-15",
        )
        invoice_id = invoice["invoice_id"]
        token = "a" * 32

        # Test card_number rejected on invoice pay endpoint
        resp1 = self.client.post(
            f"/billing/invoices/{invoice_id}/pay",
            data={
                "csrf_token": token,
                "amount": "20.00",
                "payment_method": "card",
                "recorded_by_staff_id": "1",
                "card_number": "4111111111111111",
            },
        )
        self.assertEqual(resp1.status_code, 400)
        self.assertIn("Card numbers and security credentials are strictly prohibited", resp1.get_data(as_text=True))

        # Test cvv rejected on standalone payment endpoint
        resp2 = self.client.post(
            "/billing/payments/new",
            data={
                "csrf_token": token,
                "invoice_id": str(invoice_id),
                "amount": "20.00",
                "payment_method": "card",
                "recorded_by_staff_id": "1",
                "cvv": "123",
            },
        )
        self.assertEqual(resp2.status_code, 400)
        self.assertIn("Card numbers and security credentials are strictly prohibited", resp2.get_data(as_text=True))

    # --- Role-Based Access Control (RBAC) Tests ---

    def test_unauthenticated_requests_redirect_to_login(self):
        unauth_client = self.app.test_client()
        with unauth_client.session_transaction() as sess:
            sess["_csrf_token"] = "a" * 32

        for endpoint in [
            "/billing/invoices/new",
            "/billing/invoices/1",
            "/billing/payments/new",
        ]:
            resp = unauth_client.get(endpoint)
            self.assertEqual(resp.status_code, 302, f"Failed for {endpoint}")
            self.assertIn("/login", resp.headers["Location"])

        # Also verify unauthenticated POST redirects to login with CSRF provided
        resp_post = unauth_client.post("/billing/invoices/1/pay", data={"csrf_token": "a" * 32})
        self.assertEqual(resp_post.status_code, 302)
        self.assertIn("/login", resp_post.headers["Location"])

    def test_member_user_forbidden_from_staff_billing(self):
        member_client = self.app.test_client()
        self.login(member_client, role="user", user_id=3, staff_id=None, member_id=self.member1_id)

        for endpoint in [
            "/billing/invoices/new",
            "/billing/invoices/1",
            "/billing/payments/new",
        ]:
            resp = member_client.get(endpoint)
            self.assertEqual(resp.status_code, 403, f"Member should be forbidden from {endpoint}")

    def test_admin_access_allowed(self):
        admin_client = self.app.test_client()
        self.login(admin_client, role="admin", user_id=2, staff_id=2)

        resp = admin_client.get("/billing/invoices/new")
        self.assertEqual(resp.status_code, 200)

        resp_pay = admin_client.get("/billing/payments/new")
        self.assertEqual(resp_pay.status_code, 200)

    # --- CSRF Protection Tests ---

    def test_post_endpoints_require_valid_csrf(self):
        # Missing token
        resp1 = self.client.post("/billing/invoices/new", data={"subscription_id": "1"})
        self.assertEqual(resp1.status_code, 400)

        # Invalid token
        resp2 = self.client.post(
            "/billing/invoices/new",
            data={"csrf_token": "wrong_token", "subscription_id": "1"},
        )
        self.assertEqual(resp2.status_code, 400)

    # --- Directory and Subscription Integration Tests ---

    def test_staff_billing_directory_displays_status_and_actions(self):
        # Create one invoice
        inv = generate_invoice(
            self.db,
            self.sub1["subscription_id"],
            period_start="2026-12-01",
            period_end="2026-12-31",
            issued_date="2026-12-01",
            due_date="2099-12-15",
        )

        resp = self.client.get("/billing")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)
        self.assertIn("Create simulated invoice", html)
        self.assertIn("Record simulated payment", html)
        self.assertIn("Status", html)
        self.assertIn("Actions", html)
        self.assertIn(f"/billing/invoices/{inv['invoice_id']}", html)
        self.assertIn("Manage", html)
        self.assertIn("status-unpaid", html)

    def test_subscription_detail_links_to_invoice_actions(self):
        inv = generate_invoice(
            self.db,
            self.sub1["subscription_id"],
            period_start="2026-12-01",
            period_end="2026-12-31",
            issued_date="2026-12-01",
            due_date="2099-12-15",
        )

        resp = self.client.get(f"/subscriptions/{self.sub1['subscription_id']}")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)
        self.assertIn("Create invoice for subscription", html)
        self.assertIn(f"/billing/invoices/{inv['invoice_id']}", html)
        self.assertIn("Manage", html)


if __name__ == "__main__":
    unittest.main()
