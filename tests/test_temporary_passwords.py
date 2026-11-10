"""Automated test suite for temporary passwords and mandatory password changes.

Covers:
1. Migration and database schema invariants for must_change_password.
2. User account creation with temporary password (default).
3. First-login redirection and feature lockdown until password change.
4. Navigation lockdown when password change is required.
5. Password change validations:
   - Current password mismatch.
   - New password mismatch (confirmation).
   - Minimum password length (< 8 characters).
   - Requirement 7: New password must differ from temporary password.
6. Successful password change clearing the restriction in database and session.
7. Admin password reset to a temporary password forcing another mandatory change.
8. Role-based restrictions on admin reset endpoints (Staff and User accounts blocked).
9. Preservation of existing accounts with must_change_password=0.
"""

from pathlib import Path
import sqlite3
import tempfile
import unittest

from app import create_app
from database.connection import connect_database, initialize_database
from database.migrations import apply_migrations
from services.auth import (
    ROLE_ADMIN,
    ROLE_STAFF,
    ROLE_USER,
    InvalidCredentialsError,
    ValidationError,
    authenticate_user,
    change_user_password,
    create_user_account,
    get_user_by_id,
    reset_user_temporary_password,
    verify_password,
)


class TemporaryPasswordCoreTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        self.db_path = Path(self.tempdir.name) / "test_temp_pw_core.db"
        self.db = initialize_database(self.db_path)
        apply_migrations(self.db)
        self.addCleanup(self.db.close)

    def test_schema_has_must_change_password_column(self):
        cursor = self.db.execute("PRAGMA table_info(UserAccounts)")
        columns = {row["name"]: row for row in cursor.fetchall()}
        self.assertIn("must_change_password", columns)
        col = columns["must_change_password"]
        self.assertEqual(col["type"].upper(), "INTEGER")
        self.assertEqual(col["notnull"], 1)
        self.assertEqual(str(col["dflt_value"]), "0")

    def test_create_user_account_defaults_to_must_change_password(self):
        user = create_user_account(
            self.db,
            username="tempuser1",
            email="temp1@example.com",
            password="InitialTempPass123!",
            role=ROLE_USER,
        )
        self.assertEqual(user["must_change_password"], 1)

        db_user = get_user_by_id(self.db, user["user_id"])
        self.assertEqual(db_user["must_change_password"], 1)

    def test_create_user_account_with_explicit_must_change_password_zero(self):
        user = create_user_account(
            self.db,
            username="permuser1",
            email="perm1@example.com",
            password="PermanentPass123!",
            role=ROLE_USER,
            must_change_password=0,
        )
        self.assertEqual(user["must_change_password"], 0)

        db_user = get_user_by_id(self.db, user["user_id"])
        self.assertEqual(db_user["must_change_password"], 0)

    def test_authenticate_user_returns_must_change_password_flag(self):
        create_user_account(
            self.db,
            username="tempuser2",
            email="temp2@example.com",
            password="InitialTempPass123!",
            role=ROLE_STAFF,
            must_change_password=1,
        )
        auth = authenticate_user(self.db, "tempuser2", "InitialTempPass123!")
        self.assertEqual(auth["must_change_password"], 1)

    def test_change_user_password_rejects_identical_password(self):
        user = create_user_account(
            self.db,
            username="samepwuser",
            email="samepw@example.com",
            password="TemporaryPassword123!",
            role=ROLE_USER,
            must_change_password=1,
        )

        with self.assertRaises(ValidationError) as ctx:
            change_user_password(
                self.db,
                user_id=user["user_id"],
                current_password="TemporaryPassword123!",
                new_password="TemporaryPassword123!",
                confirm_password="TemporaryPassword123!",
            )
        self.assertIn("different from the temporary password", str(ctx.exception))

    def test_change_user_password_rejects_incorrect_current_password(self):
        user = create_user_account(
            self.db,
            username="wrongcurrent",
            email="wrongcurrent@example.com",
            password="TemporaryPassword123!",
            role=ROLE_USER,
            must_change_password=1,
        )

        with self.assertRaises(InvalidCredentialsError) as ctx:
            change_user_password(
                self.db,
                user_id=user["user_id"],
                current_password="WrongPassword123!",
                new_password="BrandNewPassword456!",
                confirm_password="BrandNewPassword456!",
            )
        self.assertIn("Current password is incorrect", str(ctx.exception))

    def test_change_user_password_rejects_mismatched_confirmation(self):
        user = create_user_account(
            self.db,
            username="mismatch",
            email="mismatch@example.com",
            password="TemporaryPassword123!",
            role=ROLE_USER,
            must_change_password=1,
        )

        with self.assertRaises(ValidationError) as ctx:
            change_user_password(
                self.db,
                user_id=user["user_id"],
                current_password="TemporaryPassword123!",
                new_password="BrandNewPassword456!",
                confirm_password="DifferentConfirmation789!",
            )
        self.assertIn("do not match", str(ctx.exception))

    def test_change_user_password_rejects_short_password(self):
        user = create_user_account(
            self.db,
            username="shortpw",
            email="shortpw@example.com",
            password="TemporaryPassword123!",
            role=ROLE_USER,
            must_change_password=1,
        )

        with self.assertRaises(ValidationError) as ctx:
            change_user_password(
                self.db,
                user_id=user["user_id"],
                current_password="TemporaryPassword123!",
                new_password="short",
                confirm_password="short",
            )
        self.assertIn("at least 8 characters", str(ctx.exception))

    def test_change_user_password_success_clears_flag(self):
        user = create_user_account(
            self.db,
            username="successuser",
            email="success@example.com",
            password="TemporaryPassword123!",
            role=ROLE_USER,
            must_change_password=1,
        )

        change_user_password(
            self.db,
            user_id=user["user_id"],
            current_password="TemporaryPassword123!",
            new_password="NewPermanentPassword456!",
            confirm_password="NewPermanentPassword456!",
        )

        # Flag must now be 0 in DB
        db_user = get_user_by_id(self.db, user["user_id"])
        self.assertEqual(db_user["must_change_password"], 0)

        # Can authenticate with new password
        auth_new = authenticate_user(self.db, "successuser", "NewPermanentPassword456!")
        self.assertEqual(auth_new["must_change_password"], 0)

        # Old password no longer works
        with self.assertRaises(InvalidCredentialsError):
            authenticate_user(self.db, "successuser", "TemporaryPassword123!")

    def test_reset_user_temporary_password_sets_flag(self):
        user = create_user_account(
            self.db,
            username="resetuser",
            email="reset@example.com",
            password="InitialPermanent123!",
            role=ROLE_STAFF,
            must_change_password=0,
        )
        self.assertEqual(user["must_change_password"], 0)

        # Admin resets password to temporary password
        updated = reset_user_temporary_password(self.db, user["user_id"], "ResetTemporaryPass123!")
        self.assertEqual(updated["must_change_password"], 1)

        # DB must have flag = 1
        db_user = get_user_by_id(self.db, user["user_id"])
        self.assertEqual(db_user["must_change_password"], 1)

        # Authentication with temporary password returns must_change_password = 1
        auth = authenticate_user(self.db, "resetuser", "ResetTemporaryPass123!")
        self.assertEqual(auth["must_change_password"], 1)


class TemporaryPasswordFlaskWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        self.db_path = Path(self.tempdir.name) / "test_temp_pw_flask.db"
        self.db = initialize_database(self.db_path)
        apply_migrations(self.db)

        # Insert Staff and Member records for role linkage
        self.db.execute(
            "INSERT INTO Staff (staff_id, first_name, last_name, email, role, employment_status) "
            "VALUES (1, 'Admin', 'Officer', 'admin@prestige.example', 'manager', 'active'), "
            "       (2, 'Staff', 'Coach', 'coach@prestige.example', 'front_desk', 'active')"
        )
        self.db.execute(
            "INSERT INTO Members (member_id, first_name, last_name, date_of_birth, email, registered_at, profile_status) "
            "VALUES (1, 'Jane', 'Member', '1992-05-15', 'jane@prestige.example', '2026-01-01T00:00:00Z', 'active')"
        )
        self.db.commit()
        self.addCleanup(self.db.close)

        # Admin user (established, no password change required)
        self.admin = create_user_account(
            self.db,
            username="testadmin",
            email="admin@prestige.example",
            password="AdminPermanentPass123!",
            role=ROLE_ADMIN,
            staff_id=1,
            must_change_password=0,
        )

        # New Staff user with temporary password
        self.temp_staff = create_user_account(
            self.db,
            username="tempstaff",
            email="tempstaff@prestige.example",
            password="TemporaryStaffPass123!",
            role=ROLE_STAFF,
            staff_id=2,
            must_change_password=1,
        )

        # New Member user with temporary password
        self.temp_member = create_user_account(
            self.db,
            username="tempmember",
            email="tempmember@prestige.example",
            password="TemporaryMemberPass123!",
            role=ROLE_USER,
            member_id=1,
            must_change_password=1,
        )

        self.app = create_app(database_path=self.db_path)
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()

    def get_csrf(self, url="/login"):
        res = self.client.get(url)
        with self.client.session_transaction() as sess:
            return sess.get("_csrf_token")

    def login(self, username, password):
        csrf = self.get_csrf("/login")
        return self.client.post(
            "/login",
            data={
                "identifier": username,
                "password": password,
                "csrf_token": csrf,
            },
        )

    def test_login_with_must_change_password_redirects_to_change_password(self):
        res = self.login("tempstaff", "TemporaryStaffPass123!")
        self.assertEqual(res.status_code, 303)
        self.assertEqual(res.headers["Location"], "/change-password")

        with self.client.session_transaction() as sess:
            self.assertEqual(sess["username"], "tempstaff")
            self.assertTrue(sess.get("must_change_password"))

    def test_feature_lockdown_redirects_all_pages_to_change_password(self):
        # Log in with temporary password
        self.login("tempstaff", "TemporaryStaffPass123!")

        # Attempting to access various features must redirect to /change-password
        protected_urls = ["/", "/members", "/subscriptions", "/billing", "/attendance"]
        for url in protected_urls:
            res = self.client.get(url)
            self.assertEqual(
                res.status_code,
                302,
                f"URL '{url}' was not redirected for user requiring password change",
            )
            self.assertEqual(res.headers["Location"], "/change-password")

    def test_feature_lockdown_blocks_state_changing_post_requests(self):
        self.login("tempstaff", "TemporaryStaffPass123!")

        with self.client.session_transaction() as sess:
            auth_csrf = sess.get("_csrf_token")

        # Attempt to perform a state change (e.g. check-in or add member)
        res = self.client.post(
            "/attendance/checkin",
            data={"member_id": 1, "csrf_token": auth_csrf},
        )
        self.assertEqual(res.status_code, 302)
        self.assertEqual(res.headers["Location"], "/change-password")

    def test_allowed_endpoints_during_lockdown(self):
        self.login("tempstaff", "TemporaryStaffPass123!")

        # 1. /change-password GET is allowed (200)
        res_cp = self.client.get("/change-password")
        self.assertEqual(res_cp.status_code, 200)
        self.assertIn(b"Password Change Required", res_cp.data)
        self.assertIn(b"Update Password", res_cp.data)

        # 2. Static CSS is allowed
        res_css = self.client.get("/static/style.css")
        self.assertEqual(res_css.status_code, 200)

        # 3. /logout is allowed
        with self.client.session_transaction() as sess:
            auth_csrf = sess.get("_csrf_token")
        res_logout = self.client.post("/logout", data={"csrf_token": auth_csrf})
        self.assertEqual(res_logout.status_code, 303)
        self.assertIn("/login", res_logout.headers["Location"])

    def test_password_change_form_validation_on_web(self):
        self.login("tempstaff", "TemporaryStaffPass123!")

        with self.client.session_transaction() as sess:
            auth_csrf = sess.get("_csrf_token")

        # 1. Try to set same password as temporary password
        res_same = self.client.post(
            "/change-password",
            data={
                "current_password": "TemporaryStaffPass123!",
                "new_password": "TemporaryStaffPass123!",
                "confirm_password": "TemporaryStaffPass123!",
                "csrf_token": auth_csrf,
            },
        )
        self.assertEqual(res_same.status_code, 200)
        self.assertIn(b"New password must be different from the temporary password", res_same.data)

        # 2. Try wrong current password
        res_wrong = self.client.post(
            "/change-password",
            data={
                "current_password": "WrongTemporaryPassword123!",
                "new_password": "BrandNewPermanentPass123!",
                "confirm_password": "BrandNewPermanentPass123!",
                "csrf_token": auth_csrf,
            },
        )
        self.assertEqual(res_wrong.status_code, 200)
        self.assertIn(b"Current password is incorrect", res_wrong.data)

        # 3. Try mismatched confirmation
        res_mismatch = self.client.post(
            "/change-password",
            data={
                "current_password": "TemporaryStaffPass123!",
                "new_password": "BrandNewPermanentPass123!",
                "confirm_password": "DifferentConfirmation456!",
                "csrf_token": auth_csrf,
            },
        )
        self.assertEqual(res_mismatch.status_code, 200)
        self.assertIn(b"New passwords do not match", res_mismatch.data)

    def test_successful_password_change_restores_full_access(self):
        self.login("tempstaff", "TemporaryStaffPass123!")

        with self.client.session_transaction() as sess:
            auth_csrf = sess.get("_csrf_token")

        # Successfully change password
        res = self.client.post(
            "/change-password",
            data={
                "current_password": "TemporaryStaffPass123!",
                "new_password": "PermanentStaffPass456!",
                "confirm_password": "PermanentStaffPass456!",
                "csrf_token": auth_csrf,
            },
        )
        self.assertEqual(res.status_code, 303)
        self.assertEqual(res.headers["Location"], "/")  # Staff home

        # Session flag cleared
        with self.client.session_transaction() as sess:
            self.assertFalse(sess.get("must_change_password"))

        # Access to application features is now granted
        res_members = self.client.get("/members")
        self.assertEqual(res_members.status_code, 200)

        # Log out and log back in with new permanent password
        with self.client.session_transaction() as sess:
            new_csrf = sess.get("_csrf_token")
        self.client.post("/logout", data={"csrf_token": new_csrf})

        login_res = self.login("tempstaff", "PermanentStaffPass456!")
        self.assertEqual(login_res.status_code, 303)
        self.assertEqual(login_res.headers["Location"], "/")  # Directly to overview, no redirect to /change-password

    def test_admin_create_user_with_temporary_password(self):
        # Log in as admin
        self.login("testadmin", "AdminPermanentPass123!")

        with self.client.session_transaction() as sess:
            csrf = sess.get("_csrf_token")

        # Create new user via admin interface with must_change_password=1
        res = self.client.post(
            "/admin/users/new",
            data={
                "username": "newuser_temp",
                "email": "newtemp@example.com",
                "password": "InitialTempPassword123!",
                "role": ROLE_STAFF,
                "must_change_password": "1",
                "csrf_token": csrf,
            },
        )
        self.assertEqual(res.status_code, 303)

        # Verify in DB
        row = self.db.execute(
            "SELECT must_change_password FROM UserAccounts WHERE username='newuser_temp'"
        ).fetchone()
        self.assertIsNotNone(row)
        self.assertEqual(row["must_change_password"], 1)

    def test_admin_create_user_unchecking_temporary_password(self):
        # Log in as admin
        self.login("testadmin", "AdminPermanentPass123!")

        with self.client.session_transaction() as sess:
            csrf = sess.get("_csrf_token")

        # Create new user without must_change_password (checkbox unchecked)
        res = self.client.post(
            "/admin/users/new",
            data={
                "username": "newuser_perm",
                "email": "newperm@example.com",
                "password": "PermanentPassword123!",
                "role": ROLE_USER,
                "csrf_token": csrf,
            },
        )
        self.assertEqual(res.status_code, 303)

        row = self.db.execute(
            "SELECT must_change_password FROM UserAccounts WHERE username='newuser_perm'"
        ).fetchone()
        self.assertIsNotNone(row)
        self.assertEqual(row["must_change_password"], 0)

    def test_admin_reset_existing_user_password(self):
        # Create an active user with must_change_password=0
        established_user = create_user_account(
            self.db,
            username="established_staff",
            email="established@prestige.example",
            password="OldPermanentPass123!",
            role=ROLE_STAFF,
            must_change_password=0,
        )

        # Log in as admin
        self.login("testadmin", "AdminPermanentPass123!")

        with self.client.session_transaction() as sess:
            csrf = sess.get("_csrf_token")

        # Admin resets password to a temporary password
        user_id = established_user["user_id"]
        res = self.client.post(
            f"/admin/users/{user_id}/reset-password",
            data={
                "temporary_password": "NewResetTempPass123!",
                "csrf_token": csrf,
            },
        )
        self.assertEqual(res.status_code, 303)
        self.assertIn("/admin/users", res.headers["Location"])

        # In DB, must_change_password is now 1
        db_user = get_user_by_id(self.db, user_id)
        self.assertEqual(db_user["must_change_password"], 1)

        # Established user logs in with temporary password and is redirected to /change-password
        with self.client.session_transaction() as sess:
            auth_csrf = sess.get("_csrf_token")
        self.client.post("/logout", data={"csrf_token": auth_csrf})

        login_res = self.login("established_staff", "NewResetTempPass123!")
        self.assertEqual(login_res.status_code, 303)
        self.assertEqual(login_res.headers["Location"], "/change-password")

    def test_non_admin_cannot_access_reset_password_endpoint(self):
        # Create established staff user with must_change_password=0
        create_user_account(
            self.db,
            username="regularstaff",
            email="regstaff@prestige.example",
            password="RegularStaffPass123!",
            role=ROLE_STAFF,
            must_change_password=0,
        )

        self.login("regularstaff", "RegularStaffPass123!")
        with self.client.session_transaction() as sess:
            csrf = sess.get("_csrf_token")

        # Attempt to access admin reset-password GET
        res_get = self.client.get(f"/admin/users/{self.temp_member['user_id']}/reset-password")
        self.assertEqual(res_get.status_code, 403)

        # Attempt to access admin reset-password POST
        res_post = self.client.post(
            f"/admin/users/{self.temp_member['user_id']}/reset-password",
            data={"temporary_password": "HackedPassword123!", "csrf_token": csrf},
        )
        self.assertEqual(res_post.status_code, 403)


if __name__ == "__main__":
    unittest.main()
