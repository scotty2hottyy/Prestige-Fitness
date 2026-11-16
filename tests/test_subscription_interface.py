"""Issue #23: subscription creation, family roster management, and lifecycle tests.

Verifies:
1. Subscription creation with plan selection and staff attribution.
2. Display of primary holder, signup employee, plan, billing frequency, status.
3. Family roster additions and departures (with history preserved).
4. Family limit enforcement through business logic.
5. Authorized staff changes to subscription status and lifecycle.
6. Role-based access control and CSRF protection.
"""
from datetime import datetime, timezone
from pathlib import Path
import re
import tempfile
import unittest

from app import create_app
from database.connection import initialize_database
from database.migrations import apply_migrations
from services.billing import generate_invoice
from services.members import create_member, get_member
from services.payments import record_payment
from services.subscriptions import (
    create_subscription,
    get_roster,
    get_subscription,
)


class SubscriptionInterfaceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "subscriptions_web.db"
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
            (1, 'Basic Individual', 'individual', 3000, 30000, 1, 1000, 1),
            (2, 'Family Standard', 'family', 7000, 70000, 3, 3500, 1),
            (3, 'Family Duo', 'family', 5000, 50000, 2, 2500, 1)
            """
        )

        # Insert test staff
        self.db.execute(
            """
            INSERT INTO Staff
            (staff_id, first_name, last_name, email, role, employment_status)
            VALUES
            (1, 'Alex', 'Staffer', 'alex.staff@example.org', 'front_desk', 'active'),
            (2, 'Morgan', 'Manager', 'morgan.mgr@example.org', 'manager', 'active')
            """
        )
        self.db.commit()

        # Create test members
        self.members = [
            create_member(
                self.db,
                first_name=f"Member{i}",
                last_name="Prestige",
                date_of_birth="1992-05-01",
                email=f"member{i}@example.org",
                phone=f"555-010{i}",
            )
            for i in range(1, 6)
        ]

        # Insert UserAccounts for auth
        self.db.execute(
            f"""
            INSERT INTO UserAccounts
            (user_id, username, email, password_hash, role, staff_id, member_id, is_active, must_change_password, created_at)
            VALUES
            (1, 'staff_alex', 'alex.staff@example.org', 'testhash', 'staff', 1, NULL, 1, 0, '2026-11-01T00:00:00Z'),
            (2, 'admin_morgan', 'morgan.mgr@example.org', 'testhash', 'admin', 2, NULL, 1, 0, '2026-11-01T00:00:00Z'),
            (3, 'member_user', 'member1@example.org', 'testhash', 'user', NULL, {self.members[0]}, 1, 0, '2026-11-01T00:00:00Z')
            """
        )
        self.db.commit()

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
            sess["must_change_password"] = False
            sess["_csrf_token"] = "a1b2c3d4e5f60718293a4b5c6d7e8f90"

    def token(self, url):
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200, f"Could not GET {url} to fetch CSRF token")
        match = re.search(rb'name="csrf_token" value="([^"]+)"', response.data)
        self.assertIsNotNone(match, f"No csrf_token found in response from {url}")
        return match.group(1).decode()

    # =========================================================================
    # 1. SUBSCRIPTION CREATION & PLAN SELECTION
    # =========================================================================

    def test_new_subscription_page_renders_form_with_plans_staff_and_members(self):
        res = self.client.get("/subscriptions/new")
        self.assertEqual(res.status_code, 200)
        body = res.data.decode("utf-8")

        self.assertIn("Create Subscription", body)
        self.assertIn("Basic Individual", body)
        self.assertIn("Family Standard", body)
        self.assertIn("Alex Staffer", body)
        self.assertIn("Member1 Prestige", body)
        self.assertIn('name="plan_id"', body)
        self.assertIn('name="primary_member_id"', body)
        self.assertIn('name="signup_staff_id"', body)
        self.assertIn('name="billing_frequency"', body)
        self.assertIn('name="start_date"', body)

    def test_new_subscription_preselects_member_from_query_parameter(self):
        res = self.client.get(f"/subscriptions/new?member_id={self.members[1]}")
        self.assertEqual(res.status_code, 200)
        body = res.data.decode("utf-8")
        self.assertIn(f'value="{self.members[1]}"\n              selected', body)

    def test_create_individual_subscription_success(self):
        csrf = self.token("/subscriptions/new")
        res = self.client.post(
            "/subscriptions/new",
            data={
                "csrf_token": csrf,
                "plan_id": 1,
                "primary_member_id": self.members[0],
                "signup_staff_id": 1,
                "billing_frequency": "monthly",
                "start_date": "2026-11-01",
                "auto_renew": "1",
            },
        )
        self.assertEqual(res.status_code, 303)
        location = res.headers["Location"]
        self.assertIn("/subscriptions/", location)

        sub_id = int(location.split("/subscriptions/")[1].split("?")[0])
        sub = get_subscription(self.db, sub_id)
        self.assertEqual(sub["plan_id"], 1)
        self.assertEqual(sub["primary_member_id"], self.members[0])
        self.assertEqual(sub["signup_staff_id"], 1)
        self.assertEqual(sub["agreed_price_cents"], 3000)
        self.assertEqual(sub["subscription_status"], "pending")
        self.assertEqual(sub["auto_renew"], 1)

        roster = get_roster(self.db, sub_id)
        self.assertEqual(len(roster), 1)
        self.assertEqual(roster[0]["member_id"], self.members[0])
        self.assertEqual(roster[0]["family_relationship"], "self")

        comm = self.db.execute(
            "SELECT staff_id, amount_cents, commission_status FROM Commissions WHERE subscription_id=?",
            (sub_id,),
        ).fetchone()
        self.assertEqual(tuple(comm), (1, 1000, "pending"))

    def test_create_family_subscription_with_initial_roster(self):
        csrf = self.token("/subscriptions/new")
        res = self.client.post(
            "/subscriptions/new",
            data={
                "csrf_token": csrf,
                "plan_id": 2,  # Family Standard: max 3 members
                "primary_member_id": self.members[0],
                "signup_staff_id": 2,
                "billing_frequency": "annual",
                "start_date": "2026-11-01",
                "auto_renew": "1",
                "additional_member_ids": [self.members[1], self.members[2]],
            },
        )
        self.assertEqual(res.status_code, 303)
        sub_id = int(res.headers["Location"].split("/subscriptions/")[1].split("?")[0])

        sub = get_subscription(self.db, sub_id)
        self.assertEqual(sub["agreed_price_cents"], 70000)
        roster = get_roster(self.db, sub_id)
        self.assertEqual(len(roster), 3)
        self.assertEqual(
            {r["member_id"] for r in roster},
            {self.members[0], self.members[1], self.members[2]},
        )

    def test_create_subscription_capacity_exceeded_returns_400(self):
        csrf = self.token("/subscriptions/new")
        res = self.client.post(
            "/subscriptions/new",
            data={
                "csrf_token": csrf,
                "plan_id": 3,  # Family Duo: max 2 members
                "primary_member_id": self.members[0],
                "signup_staff_id": 1,
                "billing_frequency": "monthly",
                "start_date": "2026-11-01",
                "additional_member_ids": [self.members[1], self.members[2]],  # Total 3 > max 2
            },
        )
        self.assertEqual(res.status_code, 400)
        self.assertIn(b"Plan member capacity exceeded", res.data)

    def test_create_subscription_individual_with_multiple_members_returns_400(self):
        csrf = self.token("/subscriptions/new")
        res = self.client.post(
            "/subscriptions/new",
            data={
                "csrf_token": csrf,
                "plan_id": 1,  # Individual plan (max 1)
                "primary_member_id": self.members[0],
                "signup_staff_id": 1,
                "billing_frequency": "monthly",
                "start_date": "2026-11-01",
                "additional_member_ids": [self.members[1]],
            },
        )
        self.assertEqual(res.status_code, 400)
        self.assertTrue(
            b"Plan member capacity exceeded" in res.data
            or b"Individual plan requires exactly one member" in res.data
        )

    def test_create_subscription_missing_required_fields_returns_400(self):
        csrf = self.token("/subscriptions/new")
        res = self.client.post(
            "/subscriptions/new",
            data={
                "csrf_token": csrf,
                "plan_id": "",
                "primary_member_id": self.members[0],
                "signup_staff_id": 1,
            },
        )
        self.assertEqual(res.status_code, 400)
        self.assertIn(b"required", res.data.lower())

    # =========================================================================
    # 2. SUBSCRIPTION DETAIL & INTERFACE DISPLAY
    # =========================================================================

    def test_subscription_detail_displays_primary_holder_staff_plan_and_status(self):
        sub = create_subscription(
            self.db,
            plan_id=2,
            primary_member_id=self.members[0],
            signup_staff_id=1,
            start_date="2026-11-01",
            billing_frequency="monthly",
            member_ids=[self.members[0], self.members[1]],
        )
        sub_id = sub["subscription_id"]

        res = self.client.get(f"/subscriptions/{sub_id}")
        self.assertEqual(res.status_code, 200)
        body = res.data.decode("utf-8")

        # Primary holder
        self.assertIn("Member1 Prestige", body)
        self.assertIn(f"Member #{self.members[0]}", body)
        self.assertIn("member1@example.org", body)

        # Signup employee
        self.assertIn("Alex Staffer", body)
        self.assertIn("Staff #1", body)

        # Plan
        self.assertIn("Family Standard", body)
        self.assertIn("3 members max", body)

        # Billing frequency and price
        self.assertIn("Monthly", body)
        self.assertIn("$70.00", body)

        # Status
        self.assertIn("Pending", body)

        # Household roster
        self.assertIn("Member2 Prestige", body)
        self.assertIn("2 of 3", body)

    def test_subscription_detail_404_on_invalid_id(self):
        res = self.client.get("/subscriptions/99999")
        self.assertEqual(res.status_code, 404)

        res_zero = self.client.get("/subscriptions/0")
        self.assertEqual(res_zero.status_code, 404)

    def test_subscriptions_directory_has_create_button_and_manage_links(self):
        sub = create_subscription(
            self.db,
            plan_id=1,
            primary_member_id=self.members[0],
            signup_staff_id=1,
            start_date="2026-11-01",
            billing_frequency="monthly",
        )
        res = self.client.get("/subscriptions")
        self.assertEqual(res.status_code, 200)
        body = res.data.decode("utf-8")

        self.assertIn('href="/subscriptions/new"', body)
        self.assertIn("Create new subscription", body)
        self.assertIn(f'href="/subscriptions/{sub["subscription_id"]}"', body)
        self.assertIn("Manage", body)

    # =========================================================================
    # 3. FAMILY ROSTER MANAGEMENT (ADD & REMOVE)
    # =========================================================================

    def test_add_family_member_to_roster_success(self):
        sub = create_subscription(
            self.db,
            plan_id=2,  # Family Standard: max 3
            primary_member_id=self.members[0],
            signup_staff_id=1,
            start_date="2026-11-01",
            billing_frequency="monthly",
        )
        sub_id = sub["subscription_id"]

        csrf = self.token(f"/subscriptions/{sub_id}")
        res = self.client.post(
            f"/subscriptions/{sub_id}/roster/add",
            data={
                "csrf_token": csrf,
                "member_id": self.members[1],
                "relationship": "spouse",
                "joined_date": "2026-11-02",
            },
        )
        self.assertEqual(res.status_code, 303)
        self.assertIn(f"/subscriptions/{sub_id}", res.headers["Location"])

        roster = get_roster(self.db, sub_id)
        self.assertEqual(len(roster), 2)
        added = next(r for r in roster if r["member_id"] == self.members[1])
        self.assertEqual(added["family_relationship"], "spouse")
        self.assertEqual(added["joined_date"], "2026-11-02")
        self.assertIsNone(added["left_date"])

    def test_remove_family_member_from_roster_preserves_history(self):
        sub = create_subscription(
            self.db,
            plan_id=2,
            primary_member_id=self.members[0],
            signup_staff_id=1,
            start_date="2026-11-01",
            billing_frequency="monthly",
            member_ids=[self.members[0], self.members[1]],
        )
        sub_id = sub["subscription_id"]

        csrf = self.token(f"/subscriptions/{sub_id}")
        res = self.client.post(
            f"/subscriptions/{sub_id}/roster/remove",
            data={
                "csrf_token": csrf,
                "member_id": self.members[1],
                "left_date": "2026-11-15",
            },
        )
        self.assertEqual(res.status_code, 303)

        roster = get_roster(self.db, sub_id)
        self.assertEqual(len(roster), 2)
        departed = next(r for r in roster if r["member_id"] == self.members[1])
        self.assertEqual(departed["left_date"], "2026-11-15")

        # In HTML detail view, departed member is shown as Left
        detail_res = self.client.get(f"/subscriptions/{sub_id}")
        self.assertIn(b"2026-11-15", detail_res.data)
        self.assertIn(b"Left", detail_res.data)

    def test_cannot_remove_subscription_primary_holder(self):
        sub = create_subscription(
            self.db,
            plan_id=2,
            primary_member_id=self.members[0],
            signup_staff_id=1,
            start_date="2026-11-01",
            billing_frequency="monthly",
        )
        sub_id = sub["subscription_id"]

        csrf = self.token(f"/subscriptions/{sub_id}")
        res = self.client.post(
            f"/subscriptions/{sub_id}/roster/remove",
            data={
                "csrf_token": csrf,
                "member_id": self.members[0],
                "left_date": "2026-11-15",
            },
        )
        self.assertEqual(res.status_code, 400)
        self.assertIn(b"Cannot remove a subscription primary holder", res.data)

    # =========================================================================
    # 4. ENFORCING FAMILY-SIZE LIMITS
    # =========================================================================

    def test_family_capacity_limit_enforced_on_roster_add(self):
        # Plan 3 (Family Duo) max_members = 2
        sub = create_subscription(
            self.db,
            plan_id=3,
            primary_member_id=self.members[0],
            signup_staff_id=1,
            start_date="2026-11-01",
            billing_frequency="monthly",
            member_ids=[self.members[0], self.members[1]],
        )
        sub_id = sub["subscription_id"]

        # Attempt to add a 3rd member -> exceeds capacity
        csrf = self.token(f"/subscriptions/{sub_id}")
        res = self.client.post(
            f"/subscriptions/{sub_id}/roster/add",
            data={
                "csrf_token": csrf,
                "member_id": self.members[2],
                "relationship": "child",
                "joined_date": "2026-11-02",
            },
        )
        self.assertEqual(res.status_code, 400)
        self.assertIn(b"Plan capacity exceeded", res.data)

        # Roster size remains 2
        self.assertEqual(len(get_roster(self.db, sub_id)), 2)

    def test_cannot_add_family_member_to_individual_plan(self):
        sub = create_subscription(
            self.db,
            plan_id=1,  # Individual
            primary_member_id=self.members[0],
            signup_staff_id=1,
            start_date="2026-11-01",
            billing_frequency="monthly",
        )
        sub_id = sub["subscription_id"]

        csrf = self.token(f"/subscriptions/{sub_id}")
        res = self.client.post(
            f"/subscriptions/{sub_id}/roster/add",
            data={
                "csrf_token": csrf,
                "member_id": self.members[1],
                "relationship": "spouse",
                "joined_date": "2026-11-02",
            },
        )
        self.assertEqual(res.status_code, 400)
        self.assertIn(b"Roster additions require a family plan", res.data)

    def test_cannot_add_member_to_terminal_subscription(self):
        sub = create_subscription(
            self.db,
            plan_id=2,
            primary_member_id=self.members[0],
            signup_staff_id=1,
            start_date="2026-11-01",
            billing_frequency="monthly",
        )
        sub_id = sub["subscription_id"]
        self.db.execute(
            "UPDATE Subscriptions SET subscription_status='canceled', auto_renew=0 WHERE subscription_id=?",
            (sub_id,),
        )
        self.db.commit()

        csrf = self.token(f"/subscriptions/{sub_id}")
        res = self.client.post(
            f"/subscriptions/{sub_id}/roster/add",
            data={
                "csrf_token": csrf,
                "member_id": self.members[1],
                "relationship": "spouse",
                "joined_date": "2026-11-02",
            },
        )
        self.assertEqual(res.status_code, 400)
        self.assertIn(b"Cannot add to a terminal subscription", res.data)

    # =========================================================================
    # 5. AUTHORIZED STAFF CHANGES TO STATUS & LIFECYCLE
    # =========================================================================

    def test_activate_pending_subscription_requires_recorded_payment(self):
        sub = create_subscription(
            self.db,
            plan_id=1,
            primary_member_id=self.members[0],
            signup_staff_id=1,
            start_date="2026-11-01",
            billing_frequency="monthly",
        )
        sub_id = sub["subscription_id"]

        csrf = self.token(f"/subscriptions/{sub_id}")
        res = self.client.post(
            f"/subscriptions/{sub_id}/status",
            data={
                "csrf_token": csrf,
                "status": "active",
            },
        )
        self.assertEqual(res.status_code, 400)
        self.assertIn(b"Cannot activate without a successful payment", res.data)

    def test_activate_pending_subscription_succeeds_with_payment(self):
        sub = create_subscription(
            self.db,
            plan_id=1,
            primary_member_id=self.members[0],
            signup_staff_id=1,
            start_date="2026-11-01",
            billing_frequency="monthly",
        )
        sub_id = sub["subscription_id"]

        inv = generate_invoice(
            self.db,
            sub_id,
            period_start="2026-11-01",
            period_end="2026-11-30",
            issued_date="2026-11-01",
            due_date="2026-11-10",
        )
        record_payment(
            self.db,
            inv["invoice_id"],
            recorded_by_staff_id=1,
            payment_at="2026-11-02T10:00:00Z",
            amount_cents=3000,
            payment_method="card",
            payment_result="success",
        )

        csrf = self.token(f"/subscriptions/{sub_id}")
        res = self.client.post(
            f"/subscriptions/{sub_id}/status",
            data={
                "csrf_token": csrf,
                "status": "active",
            },
        )
        self.assertEqual(res.status_code, 303)
        self.assertEqual(get_subscription(self.db, sub_id)["subscription_status"], "active")

    def test_cancel_pending_subscription_updates_status_and_voids_commission(self):
        sub = create_subscription(
            self.db,
            plan_id=1,
            primary_member_id=self.members[0],
            signup_staff_id=1,
            start_date="2026-11-01",
            billing_frequency="monthly",
        )
        sub_id = sub["subscription_id"]

        csrf = self.token(f"/subscriptions/{sub_id}")
        res = self.client.post(
            f"/subscriptions/{sub_id}/status",
            data={
                "csrf_token": csrf,
                "status": "canceled",
                "auto_renew": "0",
            },
        )
        self.assertEqual(res.status_code, 303)
        canceled_sub = get_subscription(self.db, sub_id)
        self.assertEqual(canceled_sub["subscription_status"], "canceled")
        self.assertEqual(canceled_sub["auto_renew"], 0)

        comm = self.db.execute(
            "SELECT commission_status FROM Commissions WHERE subscription_id=?",
            (sub_id,),
        ).fetchone()[0]
        self.assertEqual(comm, "voided")

    def test_update_lifecycle_end_date_and_auto_renew(self):
        sub = create_subscription(
            self.db,
            plan_id=1,
            primary_member_id=self.members[0],
            signup_staff_id=1,
            start_date="2026-11-01",
            billing_frequency="monthly",
        )
        sub_id = sub["subscription_id"]

        csrf = self.token(f"/subscriptions/{sub_id}")
        res = self.client.post(
            f"/subscriptions/{sub_id}/status",
            data={
                "csrf_token": csrf,
                "auto_renew": "0",
                "end_date": "2026-12-31",
            },
        )
        self.assertEqual(res.status_code, 303)
        updated = get_subscription(self.db, sub_id)
        self.assertEqual(updated["auto_renew"], 0)
        self.assertEqual(updated["end_date"], "2026-12-31")

    # =========================================================================
    # 6. ROLE-BASED ACCESS CONTROL & SECURITY
    # =========================================================================

    def test_unauthenticated_requests_redirect_to_login(self):
        unauth_client = self.app.test_client()
        for endpoint in ("/subscriptions/new", "/subscriptions/1"):
            with self.subTest(endpoint=endpoint):
                res = unauth_client.get(endpoint)
                self.assertEqual(res.status_code, 302)
                self.assertIn("/login", res.headers["Location"])

    def test_member_role_forbidden_from_subscription_management(self):
        member_client = self.app.test_client()
        self.login(member_client, role="user", user_id=3, member_id=1)

        endpoints = [
            "/subscriptions/new",
            "/subscriptions/1",
        ]
        for endpoint in endpoints:
            with self.subTest(endpoint=endpoint):
                res = member_client.get(endpoint)
                self.assertEqual(res.status_code, 403)
                self.assertIn(b"Access Denied", res.data)

        # POST also returns 403
        res_post = member_client.post(
            "/subscriptions/1/roster/add",
            data={"csrf_token": "a1b2c3d4e5f60718293a4b5c6d7e8f90", "member_id": 2},
        )
        self.assertEqual(res_post.status_code, 403)

    def test_admin_has_full_access_to_subscription_management(self):
        admin_client = self.app.test_client()
        self.login(admin_client, role="admin", user_id=2, staff_id=2)

        res = admin_client.get("/subscriptions/new")
        self.assertEqual(res.status_code, 200)

    def test_post_without_csrf_token_returns_400(self):
        res = self.client.post(
            "/subscriptions/new",
            data={
                "plan_id": 1,
                "primary_member_id": self.members[0],
                "signup_staff_id": 1,
            },
        )
        self.assertEqual(res.status_code, 400)


if __name__ == "__main__":
    unittest.main()
