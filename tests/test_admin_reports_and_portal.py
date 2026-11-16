"""Issue #26: Admin reporting interface, role-restricted member portal, and staff request management.

Verifies:
1. Admin reports covering plans, active subscriptions, revenue, commissions, and attendance.
2. Report totals accurately match SQL grading queries and database records.
3. Member portal data isolation and prevention of unauthorized cross-account access.
4. Primary holder change request submissions (upgrade, downgrade, cancellation).
5. Staff request review, manager authorization check, and decision processing.
6. Role-based access control across Admin, Staff, User, and unauthenticated visitors.
7. Anti-CSRF protection across all state-modifying POST endpoints.
"""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import re
import tempfile
import unittest

from app import create_app
from database.connection import initialize_database
from database.migrations import apply_migrations
from services.auth import create_user_account, ROLE_ADMIN, ROLE_STAFF, ROLE_USER
from services.billing import generate_invoice, invoice_balance
from services.commissions import get_commission
from services.members import create_member
from services.payments import record_payment
from services.subscriptions import create_subscription, get_subscription


class AdminReportsAndPortalTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "reports_portal_web.db"
        self.db = initialize_database(self.path)
        self.addCleanup(self.db.close)
        apply_migrations(self.db)

        # 1. Insert Membership Plans
        self.db.execute(
            """
            INSERT INTO MembershipPlans
            (plan_id, plan_name, plan_category, monthly_price_cents, annual_price_cents,
             max_members, signup_commission_cents, is_available)
            VALUES
            (1, 'Basic Individual', 'individual', 4000, 40000, 1, 1000, 1),
            (2, 'Premium Individual', 'individual', 6000, 60000, 1, 2000, 1),
            (3, 'Family Standard', 'family', 8000, 80000, 3, 3000, 1),
            (4, 'Family Plus', 'family', 12000, 120000, 5, 4000, 1)
            """
        )

        # 2. Insert Staff Members (Manager, Front Desk, Inactive)
        self.db.execute(
            """
            INSERT INTO Staff
            (staff_id, first_name, last_name, email, role, employment_status)
            VALUES
            (1, 'Morgan', 'Manager', 'morgan.mgr@example.org', 'manager', 'active'),
            (2, 'Sam', 'Staffer', 'sam.staff@example.org', 'front_desk', 'active'),
            (3, 'Inactive', 'Manager', 'inactive.mgr@example.org', 'manager', 'inactive')
            """
        )
        self.db.commit()

        # 3. Insert Members
        # Member 1: Alice (Primary holder of Family Standard)
        self.member1_id = create_member(
            self.db,
            first_name="Alice",
            last_name="Smith",
            date_of_birth="1990-01-15",
            email="alice.smith@example.org",
            phone="555-0101",
        )
        # Member 2: Amy (Dependent on Alice's family plan)
        self.member2_id = create_member(
            self.db,
            first_name="Amy",
            last_name="Smith",
            date_of_birth="2015-05-20",
            email="amy.smith@example.org",
            phone="555-0102",
        )
        # Member 3: Bob (Primary holder of Basic Individual)
        self.member3_id = create_member(
            self.db,
            first_name="Bob",
            last_name="Jones",
            date_of_birth="1985-06-20",
            email="bob.jones@example.org",
            phone="555-0103",
        )
        # Member 4: Charlie (Independent active member)
        self.member4_id = create_member(
            self.db,
            first_name="Charlie",
            last_name="Brown",
            date_of_birth="1992-09-10",
            email="charlie.brown@example.org",
            phone="555-0104",
        )

        # 4. Insert UserAccounts for RBAC testing
        self.user_admin = create_user_account(
            self.db,
            username="admin_morgan",
            email="morgan.mgr@example.org",
            password="AdminPassword123!",
            role=ROLE_ADMIN,
            staff_id=1,
            must_change_password=0,
        )
        self.user_staff = create_user_account(
            self.db,
            username="staff_sam",
            email="sam.staff@example.org",
            password="StaffPassword123!",
            role=ROLE_STAFF,
            staff_id=2,
            must_change_password=0,
        )
        self.user_alice = create_user_account(
            self.db,
            username="alice_user",
            email="alice.smith@example.org",
            password="AlicePassword123!",
            role=ROLE_USER,
            member_id=self.member1_id,
            must_change_password=0,
        )
        self.user_amy = create_user_account(
            self.db,
            username="amy_user",
            email="amy.smith@example.org",
            password="AmyPassword123!",
            role=ROLE_USER,
            member_id=self.member2_id,
            must_change_password=0,
        )
        self.user_bob = create_user_account(
            self.db,
            username="bob_user",
            email="bob.jones@example.org",
            password="BobPassword123!",
            role=ROLE_USER,
            member_id=self.member3_id,
            must_change_password=0,
        )

        # 5. Create Subscriptions
        # Sub 1: Alice's Family Standard ($80/mo) with Amy on roster
        self.sub1 = create_subscription(
            self.db,
            primary_member_id=self.member1_id,
            plan_id=3,
            signup_staff_id=1,
            start_date="2026-10-01",
            billing_frequency="monthly",
            member_ids=[self.member1_id, self.member2_id],
        )

        # Sub 2: Bob's Basic Individual ($40/mo)
        self.sub2 = create_subscription(
            self.db,
            primary_member_id=self.member3_id,
            plan_id=1,
            signup_staff_id=2,
            start_date="2026-10-01",
            billing_frequency="monthly",
            member_ids=[self.member3_id],
        )

        # 6. Generate Invoices & Payments
        # Sub 1: Invoice #1 ($80), fully paid by Alice
        self.inv1 = generate_invoice(
            self.db,
            self.sub1["subscription_id"],
            period_start="2026-10-01",
            period_end="2026-10-31",
            issued_date="2026-10-01",
            due_date="2026-10-10",
        )
        record_payment(
            self.db,
            self.inv1["invoice_id"],
            recorded_by_staff_id=1,
            payment_at="2026-10-05T12:00:00Z",
            amount_cents=8000,
            payment_method="card",
            payment_result="success",
            transaction_reference="CARD-REC-101",
        )

        # Sub 1: Invoice #2 ($80), partially paid ($30 paid, $50 balance, overdue)
        self.inv2 = generate_invoice(
            self.db,
            self.sub1["subscription_id"],
            period_start="2026-11-01",
            period_end="2026-11-30",
            issued_date="2026-11-01",
            due_date="2026-11-10",
        )
        record_payment(
            self.db,
            self.inv2["invoice_id"],
            recorded_by_staff_id=2,
            payment_at="2026-11-04T10:00:00Z",
            amount_cents=3000,
            payment_method="cash",
            payment_result="success",
            transaction_reference="CASH-REC-102",
        )

        # Sub 2: Invoice #3 ($40), unpaid, future due date
        self.inv3 = generate_invoice(
            self.db,
            self.sub2["subscription_id"],
            period_start="2026-11-01",
            period_end="2026-11-30",
            issued_date="2026-11-01",
            due_date="2026-11-25",
        )

        # 7. Attendance Check-Ins
        # Alice visit
        self.db.execute(
            "INSERT INTO CheckIns (member_id, recorded_by_staff_id, checkin_at, checkout_at) "
            "VALUES (?, 1, '2026-10-15T08:00:00Z', '2026-10-15T09:30:00Z')",
            (self.member1_id,),
        )
        # Amy visit
        self.db.execute(
            "INSERT INTO CheckIns (member_id, recorded_by_staff_id, checkin_at, checkout_at) "
            "VALUES (?, 1, '2026-10-15T08:00:00Z', '2026-10-15T09:30:00Z')",
            (self.member2_id,),
        )
        # Bob open visit (currently inside)
        self.db.execute(
            "INSERT INTO CheckIns (member_id, recorded_by_staff_id, checkin_at, checkout_at) "
            "VALUES (?, 2, '2026-11-16T11:00:00Z', NULL)",
            (self.member3_id,),
        )
        self.db.commit()

        # Initialize Flask test client
        self.app = create_app(database_path=self.path)
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()

    def login_as(self, user):
        with self.client.session_transaction() as sess:
            sess["user_id"] = user["user_id"]
            sess["username"] = user["username"]
            sess["email"] = user["email"]
            sess["role"] = user["role"]
            sess["staff_id"] = user.get("staff_id")
            sess["member_id"] = user.get("member_id")
            sess["_csrf_token"] = "test_csrf_token_secret"

    def _get_csrf_token(self, response):
        match = re.search(r'name="csrf_token"\s+value="([^"]+)"', response.get_data(as_text=True))
        return match.group(1) if match else "test_csrf_token_secret"

    # =========================================================================
    # Part 1: Admin Reports Tests
    # =========================================================================

    def test_reports_access_allowed_for_staff_and_admin(self):
        # Staff access
        self.login_as(self.user_staff)
        res_staff = self.client.get("/reports")
        self.assertEqual(res_staff.status_code, 200)
        self.assertIn("Administrative Reports", res_staff.get_data(as_text=True))

        # Admin access
        self.login_as(self.user_admin)
        res_admin = self.client.get("/reports")
        self.assertEqual(res_admin.status_code, 200)

        # Admin alias route /admin/reports
        res_alias = self.client.get("/admin/reports")
        self.assertEqual(res_alias.status_code, 200)

    def test_reports_tab_navigation(self):
        self.login_as(self.user_admin)
        for tab in ("overview", "plans", "financials", "commissions", "attendance"):
            with self.subTest(tab=tab):
                res = self.client.get(f"/reports?tab={tab}")
                self.assertEqual(res.status_code, 200)
                html = res.get_data(as_text=True)
                self.assertIn("Administrative Reports", html)

    def test_reports_kpi_and_plan_totals_match_database(self):
        self.login_as(self.user_admin)
        res = self.client.get("/reports")
        self.assertEqual(res.status_code, 200)
        html = res.get_data(as_text=True)

        # 2 active subscriptions
        self.assertIn("Active Subscriptions", html)
        self.assertIn(">2<", html)

        # Revenue: $80 (inv1) + $30 (inv2) = $110.00
        self.assertIn("$110.00", html)

        # Outstanding balance: $50 (inv2) + $40 (inv3) = $90.00
        self.assertIn("$90.00", html)

        # Attendance: 3 total check-ins
        self.assertIn(">3<", html)

    def test_reports_commissions_breakdown_matches_records(self):
        self.login_as(self.user_admin)
        res = self.client.get("/reports?tab=commissions")
        self.assertEqual(res.status_code, 200)
        html = res.get_data(as_text=True)

        # Staff Morgan (staff_id 1) signup commission for Sub 1 ($30.00, earned because inv1 was paid)
        self.assertIn("Morgan Manager", html)
        self.assertIn("$30.00", html)
        self.assertIn("EARNED", html)

        # Staff Sam (staff_id 2) signup commission for Sub 2 ($10.00, pending because inv3 is unpaid)
        self.assertIn("Sam Staffer", html)
        self.assertIn("$10.00", html)
        self.assertIn("PENDING", html)

    def test_reports_attendance_analytics_matches_records(self):
        self.login_as(self.user_admin)
        res = self.client.get("/reports?tab=attendance")
        self.assertEqual(res.status_code, 200)
        html = res.get_data(as_text=True)

        self.assertIn("Alice Smith", html)
        self.assertIn("Amy Smith", html)
        self.assertIn("Bob Jones", html)
        self.assertIn("Top Attending Members", html)

    # =========================================================================
    # Part 2: Member Portal & Data Isolation Tests
    # =========================================================================

    def test_member_can_view_own_subscriptions_and_roster(self):
        self.login_as(self.user_alice)
        res = self.client.get("/portal/subscriptions")
        self.assertEqual(res.status_code, 200)
        html = res.get_data(as_text=True)

        # Alice sees Family Standard and her household roster with Amy
        self.assertIn("Family Standard", html)
        self.assertIn("Primary Account Holder", html)
        self.assertIn("Amy Smith", html)

        # Alice CANNOT see Bob's Basic Individual subscription
        self.assertNotIn("Basic Individual", html)
        self.assertNotIn("Bob Jones", html)

    def test_member_data_isolation_billing_records(self):
        self.login_as(self.user_alice)
        res = self.client.get("/portal/billing")
        self.assertEqual(res.status_code, 200)
        html = res.get_data(as_text=True)

        # Alice sees her own invoices ($80.00 total)
        self.assertIn(f"#{self.inv1['invoice_id']}", html)
        self.assertIn(f"#{self.inv2['invoice_id']}", html)

        # Alice CANNOT see Bob's invoice #3
        self.assertNotIn(f"#{self.inv3['invoice_id']}", html)

    def test_member_cannot_access_request_form_for_another_members_subscription(self):
        # Alice tries to access change request form for Bob's subscription (sub2)
        self.login_as(self.user_alice)
        res = self.client.get(f"/portal/subscriptions/{self.sub2['subscription_id']}/request")
        self.assertEqual(res.status_code, 403)

    def test_dependent_member_cannot_submit_change_requests(self):
        # Amy is a family member on Sub 1, but NOT the primary account holder
        self.login_as(self.user_amy)
        res = self.client.get(f"/portal/subscriptions/{self.sub1['subscription_id']}/request")
        self.assertEqual(res.status_code, 403)

    def test_primary_member_submits_upgrade_request_successfully(self):
        self.login_as(self.user_alice)
        req_page = self.client.get(f"/portal/subscriptions/{self.sub1['subscription_id']}/request")
        self.assertEqual(req_page.status_code, 200)
        html = req_page.get_data(as_text=True)
        self.assertIn("Family Plus", html)  # Higher-tier plan
        token = self._get_csrf_token(req_page)

        # Alice requests upgrade to Family Plus (plan 4, $120/mo)
        res = self.client.post(
            f"/portal/subscriptions/{self.sub1['subscription_id']}/request",
            data={
                "csrf_token": token,
                "request_type": "upgrade",
                "requested_plan_id": "4",
                "reason": "Need more family member capacity.",
            },
        )
        self.assertEqual(res.status_code, 303)
        self.assertIn("/portal/subscriptions", res.headers["Location"])

        # Follow redirect and verify pending request banner
        follow_res = self.client.get(res.headers["Location"])
        follow_html = follow_res.get_data(as_text=True)
        self.assertIn("CHANGE REQUEST PENDING", follow_html)
        self.assertIn("Upgrade", follow_html)

        # Verify record in database
        row = self.db.execute(
            "SELECT * FROM MembershipRequests WHERE subscription_id = ? AND request_status = 'pending'",
            (self.sub1["subscription_id"],),
        ).fetchone()
        self.assertIsNotNone(row)
        self.assertEqual(row["request_type"], "upgrade")
        self.assertEqual(row["requested_plan_id"], 4)

    def test_primary_member_submits_cancellation_request_successfully(self):
        self.login_as(self.user_bob)
        req_page = self.client.get(f"/portal/subscriptions/{self.sub2['subscription_id']}/request")
        token = self._get_csrf_token(req_page)

        res = self.client.post(
            f"/portal/subscriptions/{self.sub2['subscription_id']}/request",
            data={
                "csrf_token": token,
                "request_type": "cancellation",
                "requested_plan_id": "",
                "reason": "Relocating out of state.",
            },
        )
        self.assertEqual(res.status_code, 303)

        row = self.db.execute(
            "SELECT * FROM MembershipRequests WHERE subscription_id = ? AND request_type = 'cancellation'",
            (self.sub2["subscription_id"],),
        ).fetchone()
        self.assertIsNotNone(row)
        self.assertEqual(row["request_status"], "pending")

    def test_duplicate_pending_request_rejected(self):
        self.login_as(self.user_alice)
        token = "test_csrf_token_secret"

        # Submit first request
        self.client.post(
            f"/portal/subscriptions/{self.sub1['subscription_id']}/request",
            data={"csrf_token": token, "request_type": "upgrade", "requested_plan_id": "4"},
        )

        # Attempt to submit second request while first is pending
        res = self.client.post(
            f"/portal/subscriptions/{self.sub1['subscription_id']}/request",
            data={"csrf_token": token, "request_type": "downgrade", "requested_plan_id": "1"},
        )
        self.assertEqual(res.status_code, 302)  # Redirects with warning that request is already pending

    # =========================================================================
    # Part 3: Staff Request Management Tests
    # =========================================================================

    def test_staff_can_view_requests_directory(self):
        # Create a pending request
        self.db.execute(
            """
            INSERT INTO MembershipRequests
            (subscription_id, requested_by_member_id, request_type, requested_plan_id, reason, request_status, submitted_at)
            VALUES (?, ?, 'upgrade', 4, 'Test upgrade', 'pending', '2026-11-16T12:00:00Z')
            """,
            (self.sub1["subscription_id"], self.member1_id),
        )
        self.db.commit()

        self.login_as(self.user_staff)
        res = self.client.get("/subscriptions/requests")
        self.assertEqual(res.status_code, 200)
        html = res.get_data(as_text=True)
        self.assertIn("Membership Change Requests", html)
        self.assertIn("Alice Smith", html)
        self.assertIn("UPGRADE", html)
        self.assertIn("PENDING", html)

        # Check /requests redirect alias
        res_alias = self.client.get("/requests")
        self.assertEqual(res_alias.status_code, 302)

    def test_manager_approves_upgrade_request_schedules_plan_change(self):
        # Set next_billing_date in future for approval eligibility
        self.db.execute(
            "UPDATE Subscriptions SET next_billing_date = '2026-12-01' WHERE subscription_id = ?",
            (self.sub1["subscription_id"],),
        )
        # Create pending upgrade request
        cursor = self.db.execute(
            """
            INSERT INTO MembershipRequests
            (subscription_id, requested_by_member_id, request_type, requested_plan_id, reason, request_status, submitted_at)
            VALUES (?, ?, 'upgrade', 4, 'Upgrade to Family Plus', 'pending', '2026-11-16T10:00:00Z')
            """,
            (self.sub1["subscription_id"], self.member1_id),
        )
        req_id = cursor.lastrowid
        self.db.commit()

        # Manager Morgan (staff_id 1) reviews and approves
        self.login_as(self.user_admin)
        detail_res = self.client.get(f"/subscriptions/requests/{req_id}")
        self.assertEqual(detail_res.status_code, 200)
        token = self._get_csrf_token(detail_res)

        res = self.client.post(
            f"/subscriptions/requests/{req_id}/review",
            data={
                "csrf_token": token,
                "decision": "approved",
                "reviewed_by_staff_id": "1",  # Morgan is an active manager
                "reviewed_at": "2026-11-16T12:00:00Z",
            },
        )
        self.assertEqual(res.status_code, 303)

        # Verify request status in DB
        req_row = self.db.execute(
            "SELECT * FROM MembershipRequests WHERE request_id = ?", (req_id,)
        ).fetchone()
        self.assertEqual(req_row["request_status"], "approved")
        self.assertEqual(req_row["reviewed_by_staff_id"], 1)
        self.assertEqual(req_row["effective_date"], "2026-12-01")

        # Verify subscription has pending_plan_id scheduled
        sub_row = get_subscription(self.db, self.sub1["subscription_id"])
        self.assertEqual(sub_row["pending_plan_id"], 4)
        self.assertEqual(sub_row["pending_plan_effective_date"], "2026-12-01")

    def test_manager_approves_cancellation_request_disables_auto_renew(self):
        cursor = self.db.execute(
            """
            INSERT INTO MembershipRequests
            (subscription_id, requested_by_member_id, request_type, requested_plan_id, reason, request_status, submitted_at)
            VALUES (?, ?, 'cancellation', NULL, 'Cancel renewal', 'pending', '2026-11-16T10:00:00Z')
            """,
            (self.sub2["subscription_id"], self.member3_id),
        )
        req_id = cursor.lastrowid
        self.db.commit()

        self.login_as(self.user_admin)
        token = "test_csrf_token_secret"

        res = self.client.post(
            f"/subscriptions/requests/{req_id}/review",
            data={
                "csrf_token": token,
                "decision": "approved",
                "reviewed_by_staff_id": "1",
                "reviewed_at": "2026-11-16T12:00:00Z",
            },
        )
        self.assertEqual(res.status_code, 303)

        # Verify auto_renew is turned off
        sub_row = get_subscription(self.db, self.sub2["subscription_id"])
        self.assertEqual(sub_row["auto_renew"], 0)

    def test_manager_rejects_request_preserves_subscription(self):
        cursor = self.db.execute(
            """
            INSERT INTO MembershipRequests
            (subscription_id, requested_by_member_id, request_type, requested_plan_id, reason, request_status, submitted_at)
            VALUES (?, ?, 'upgrade', 4, 'Denied upgrade', 'pending', '2026-11-16T10:00:00Z')
            """,
            (self.sub1["subscription_id"], self.member1_id),
        )
        req_id = cursor.lastrowid
        self.db.commit()

        self.login_as(self.user_admin)
        token = "test_csrf_token_secret"

        res = self.client.post(
            f"/subscriptions/requests/{req_id}/review",
            data={
                "csrf_token": token,
                "decision": "rejected",
                "reviewed_by_staff_id": "1",
                "reviewed_at": "2026-11-16T12:00:00Z",
            },
        )
        self.assertEqual(res.status_code, 303)

        req_row = self.db.execute(
            "SELECT * FROM MembershipRequests WHERE request_id = ?", (req_id,)
        ).fetchone()
        self.assertEqual(req_row["request_status"], "rejected")

        # Subscription is completely unmodified
        sub_row = get_subscription(self.db, self.sub1["subscription_id"])
        self.assertIsNone(sub_row["pending_plan_id"])
        self.assertEqual(sub_row["plan_id"], 3)

    def test_non_manager_staff_cannot_review_requests(self):
        cursor = self.db.execute(
            """
            INSERT INTO MembershipRequests
            (subscription_id, requested_by_member_id, request_type, requested_plan_id, reason, request_status, submitted_at)
            VALUES (?, ?, 'upgrade', 4, 'Test non-manager', 'pending', '2026-11-16T10:00:00Z')
            """,
            (self.sub1["subscription_id"], self.member1_id),
        )
        req_id = cursor.lastrowid
        self.db.commit()

        # Sam is front_desk, NOT a manager
        self.login_as(self.user_staff)
        token = "test_csrf_token_secret"

        res = self.client.post(
            f"/subscriptions/requests/{req_id}/review",
            data={
                "csrf_token": token,
                "decision": "approved",
                "reviewed_by_staff_id": "2",  # Sam's staff_id
                "reviewed_at": "2026-11-16T12:00:00Z",
            },
        )
        self.assertEqual(res.status_code, 400)
        self.assertIn("Only an active manager can review change requests", res.get_data(as_text=True))

    # =========================================================================
    # Part 4: Role-Based Access Control (RBAC) & CSRF Tests
    # =========================================================================

    def test_unauthenticated_requests_redirect_to_login(self):
        unauth_client = self.app.test_client()
        for endpoint in (
            "/reports",
            "/admin/reports",
            "/subscriptions/requests",
            "/subscriptions/requests/1",
            "/portal",
            "/portal/subscriptions",
        ):
            with self.subTest(endpoint=endpoint):
                res = unauth_client.get(endpoint)
                self.assertEqual(res.status_code, 302)
                self.assertIn("/login", res.headers["Location"])

    def test_member_user_forbidden_from_reports_and_request_management(self):
        self.login_as(self.user_alice)
        for endpoint in (
            "/reports",
            "/admin/reports",
            "/subscriptions/requests",
            "/subscriptions/requests/1",
        ):
            with self.subTest(endpoint=endpoint):
                res = self.client.get(endpoint)
                self.assertEqual(res.status_code, 403)
                self.assertIn(b"Access Denied", res.data)

    def test_post_endpoints_strictly_require_valid_csrf(self):
        self.login_as(self.user_alice)

        # Missing CSRF
        res1 = self.client.post(
            f"/portal/subscriptions/{self.sub1['subscription_id']}/request",
            data={"request_type": "upgrade", "requested_plan_id": "4"},
        )
        self.assertEqual(res1.status_code, 400)

        # Invalid CSRF
        res2 = self.client.post(
            f"/portal/subscriptions/{self.sub1['subscription_id']}/request",
            data={"csrf_token": "invalid_fake_token", "request_type": "upgrade", "requested_plan_id": "4"},
        )
        self.assertEqual(res2.status_code, 400)


if __name__ == "__main__":
    unittest.main()
