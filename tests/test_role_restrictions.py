"""Automated tests for role-based authorization restrictions.

Tests access enforcement across the three roles:
1. Admin (full access, user management, administrative settings)
2. Staff (members, subscriptions, billing, attendance; forbidden from admin)
3. User  (gym member portal only; forbidden from staff & admin)
4. Unauthenticated (redirected to login)
"""

from pathlib import Path
import tempfile
import unittest

from app import create_app
from database.connection import initialize_database
from database.migrations import apply_migrations
from services.auth import (
    ROLE_ADMIN,
    ROLE_STAFF,
    ROLE_USER,
    create_user_account,
)
from services.members import create_member


class RoleRestrictionsTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        self.db_path = Path(self.tempdir.name) / "test_roles.db"
        self.db = initialize_database(self.db_path)
        apply_migrations(self.db)

        # Seed staff record
        self.db.execute(
            "INSERT INTO Staff (staff_id, first_name, last_name, email, role, employment_status) "
            "VALUES (1, 'Admin', 'One', 'admin@example.org', 'manager', 'active'), "
            "       (2, 'Staff', 'Two', 'staff@example.org', 'front_desk', 'active')"
        )
        self.db.commit()
        # Seed member record
        self.member_id = create_member(
            self.db,
            first_name="Member",
            last_name="Three",
            date_of_birth="1995-03-15",
            email="member@example.org",
        )
        self.db.commit()
        self.addCleanup(self.db.close)

        # Create user accounts for each role
        self.admin_user = create_user_account(
            self.db,
            username="admin_user",
            email="admin@prestige.example",
            password="AdminPassword123!",
            role=ROLE_ADMIN,
            staff_id=1,
            must_change_password=0,
        )
        self.staff_user = create_user_account(
            self.db,
            username="staff_user",
            email="staff@prestige.example",
            password="StaffPassword123!",
            role=ROLE_STAFF,
            staff_id=2,
            must_change_password=0,
        )
        self.member_user = create_user_account(
            self.db,
            username="member_user",
            email="member@prestige.example",
            password="MemberPassword123!",
            role=ROLE_USER,
            member_id=self.member_id,
            must_change_password=0,
        )

        self.app = create_app(database_path=self.db_path)
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()

    def login_as(self, user_dict):
        with self.client.session_transaction() as sess:
            sess["user_id"] = user_dict["user_id"]
            sess["username"] = user_dict["username"]
            sess["email"] = user_dict["email"]
            sess["role"] = user_dict["role"]
            sess["staff_id"] = user_dict.get("staff_id")
            sess["member_id"] = user_dict.get("member_id")
            sess["_csrf_token"] = "test_csrf_token"

    def logout(self):
        with self.client.session_transaction() as sess:
            sess.clear()

    # 1. Unauthenticated redirects
    def test_unauthenticated_requests_redirect_to_login(self):
        protected_routes = [
            "/",
            "/members",
            "/members/new",
            f"/members/{self.member_id}",
            "/subscriptions",
            "/billing",
            "/attendance",
            "/admin/users",
            "/admin/settings",
            "/portal",
            "/portal/profile",
            "/portal/subscriptions",
            "/portal/billing",
            "/portal/attendance",
        ]
        for route in protected_routes:
            with self.subTest(route=route):
                res = self.client.get(route)
                self.assertEqual(
                    res.status_code,
                    302,
                    f"Route {route} did not redirect unauthenticated visitor to login",
                )
                self.assertIn("/login", res.headers["Location"])

    # 2. Member (role user) restrictions
    def test_member_user_can_access_portal(self):
        self.login_as(self.member_user)
        for route in ("/portal", "/portal/profile", "/portal/subscriptions", "/portal/billing", "/portal/attendance"):
            with self.subTest(route=route):
                res = self.client.get(route)
                self.assertEqual(res.status_code, 200, f"Member could not access portal route: {route}")

    def test_member_user_forbidden_from_staff_and_admin_routes(self):
        self.login_as(self.member_user)
        staff_and_admin_routes = [
            "/",
            "/members",
            "/members/new",
            f"/members/{self.member_id}",
            "/subscriptions",
            "/billing",
            "/attendance",
            "/admin/users",
            "/admin/settings",
        ]
        for route in staff_and_admin_routes:
            with self.subTest(route=route):
                res = self.client.get(route)
                self.assertEqual(
                    res.status_code,
                    403,
                    f"Member was not forbidden (403) from accessing {route}",
                )
                self.assertIn(b"Access Denied", res.data)

    # 3. Staff restrictions
    def test_staff_can_access_staff_routes(self):
        self.login_as(self.staff_user)
        for route in ("/", "/members", "/subscriptions", "/billing", "/attendance"):
            with self.subTest(route=route):
                res = self.client.get(route)
                self.assertEqual(res.status_code, 200, f"Staff could not access {route}")

    def test_staff_forbidden_from_admin_routes(self):
        self.login_as(self.staff_user)
        admin_routes = ["/admin/users", "/admin/users/new", "/admin/settings"]
        for route in admin_routes:
            with self.subTest(route=route):
                res = self.client.get(route)
                self.assertEqual(
                    res.status_code,
                    403,
                    f"Staff was not forbidden (403) from accessing admin route {route}",
                )
                self.assertIn(b"Access Denied", res.data)

    # 4. Admin full access
    def test_admin_has_full_access(self):
        self.login_as(self.admin_user)
        all_routes = [
            "/",
            "/members",
            "/subscriptions",
            "/billing",
            "/attendance",
            "/admin/users",
            "/admin/users/new",
            "/admin/settings",
        ]
        for route in all_routes:
            with self.subTest(route=route):
                res = self.client.get(route)
                self.assertEqual(res.status_code, 200, f"Admin could not access {route}")

    def test_admin_can_create_new_staff_account(self):
        self.login_as(self.admin_user)
        res = self.client.post(
            "/admin/users/new",
            data={
                "csrf_token": "test_csrf_token",
                "username": "new_staff_member",
                "email": "newstaff@prestige.example",
                "password": "SecurePassword2026!",
                "role": "staff",
                "staff_id": "2",
            },
        )
        self.assertEqual(res.status_code, 303)
        self.assertIn("/admin/users", res.headers["Location"])

        # Verify user created in DB
        user = self.db.execute(
            "SELECT user_id, username, role FROM UserAccounts WHERE username='new_staff_member'"
        ).fetchone()
        self.assertIsNotNone(user)
        self.assertEqual(user["role"], "staff")

    def test_admin_cannot_deactivate_own_account(self):
        self.login_as(self.admin_user)
        res = self.client.post(
            f"/admin/users/{self.admin_user['user_id']}/toggle-status",
            data={"csrf_token": "test_csrf_token"},
        )
        self.assertEqual(res.status_code, 303)
        # Should redirect with error notice
        self.assertIn("error=", res.headers["Location"])
        # Verify status is still active (1)
        status = self.db.execute(
            "SELECT is_active FROM UserAccounts WHERE user_id=?",
            (self.admin_user["user_id"],),
        ).fetchone()[0]
        self.assertEqual(status, 1)


if __name__ == "__main__":
    unittest.main()
