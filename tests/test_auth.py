"""Automated tests for authentication, password hashing, session management, and CSRF."""

from pathlib import Path
import tempfile
import unittest

from app import create_app
from auth_routes import is_safe_redirect_url
from database.connection import connect_database, initialize_database
from database.migrations import apply_migrations
from services.auth import (
    AccountDeactivatedError,
    InvalidCredentialsError,
    ValidationError,
    authenticate_user,
    create_user_account,
    hash_password,
    verify_password,
)


class AuthCoreTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        self.db_path = Path(self.tempdir.name) / "test_auth.db"
        self.db = initialize_database(self.db_path)
        apply_migrations(self.db)
        self.addCleanup(self.db.close)

    def test_password_hashing_and_verification(self):
        hashed = hash_password("SecurePassword2026!")
        self.assertNotEqual(hashed, "SecurePassword2026!")
        self.assertTrue(hashed.startswith("scrypt:"))
        self.assertTrue(verify_password(hashed, "SecurePassword2026!"))
        self.assertFalse(verify_password(hashed, "WrongPassword"))
        self.assertFalse(verify_password(hashed, ""))

    def test_short_password_rejected(self):
        with self.assertRaises(ValidationError):
            hash_password("short")

    def test_user_creation_and_authentication(self):
        user = create_user_account(
            self.db,
            username="testuser",
            email="testuser@example.com",
            password="MySecretPassword123!",
            role="staff",
        )
        self.assertEqual(user["username"], "testuser")
        self.assertEqual(user["email"], "testuser@example.com")
        self.assertEqual(user["role"], "staff")

        # Authenticate by username
        auth1 = authenticate_user(self.db, "testuser", "MySecretPassword123!")
        self.assertEqual(auth1["user_id"], user["user_id"])
        self.assertIsNotNone(auth1["last_login_at"])

        # Authenticate by email (case-insensitive)
        auth2 = authenticate_user(self.db, "TESTUSER@EXAMPLE.COM", "MySecretPassword123!")
        self.assertEqual(auth2["user_id"], user["user_id"])

        # Wrong password raises error
        with self.assertRaises(InvalidCredentialsError):
            authenticate_user(self.db, "testuser", "IncorrectPassword!")

        # Nonexistent user raises error
        with self.assertRaises(InvalidCredentialsError):
            authenticate_user(self.db, "nobody", "MySecretPassword123!")

    def test_deactivated_account_login_rejected(self):
        create_user_account(
            self.db,
            username="deactivated_user",
            email="deact@example.com",
            password="Password123!",
            role="staff",
            is_active=0,
        )
        with self.assertRaises(AccountDeactivatedError):
            authenticate_user(self.db, "deactivated_user", "Password123!")

    def test_safe_redirect_url_validation(self):
        # Valid relative paths
        self.assertTrue(is_safe_redirect_url("/members"))
        self.assertTrue(is_safe_redirect_url("/portal/profile"))
        self.assertTrue(is_safe_redirect_url("/?tab=recent"))

        # Dangerous URLs (open redirect attacks)
        self.assertFalse(is_safe_redirect_url("http://evil.com"))
        self.assertFalse(is_safe_redirect_url("https://evil.com/phish"))
        self.assertFalse(is_safe_redirect_url("//evil.com"))
        self.assertFalse(is_safe_redirect_url("/\\evil.com"))
        self.assertFalse(is_safe_redirect_url("javascript:alert(1)"))
        self.assertFalse(is_safe_redirect_url(""))
        self.assertFalse(is_safe_redirect_url(None))


class AuthFlaskTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        self.db_path = Path(self.tempdir.name) / "test_flask_auth.db"
        self.db = initialize_database(self.db_path)
        apply_migrations(self.db)

        # Seed staff record and staff user
        self.db.execute(
            "INSERT INTO Staff (staff_id, first_name, last_name, email, role, employment_status) "
            "VALUES (1, 'Admin', 'User', 'admin@example.com', 'manager', 'active')"
        )
        self.db.commit()
        self.addCleanup(self.db.close)

        create_user_account(
            self.db,
            username="webadmin",
            email="admin@prestige.example",
            password="AdminPassword2026!",
            role="admin",
            staff_id=1,
            must_change_password=0,
        )

        self.app = create_app(database_path=self.db_path)
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()

    def get_csrf_token(self):
        res = self.client.get("/login")
        self.assertEqual(res.status_code, 200)
        with self.client.session_transaction() as sess:
            return sess.get("_csrf_token")

    def test_login_success_and_session_population(self):
        csrf = self.get_csrf_token()
        res = self.client.post(
            "/login",
            data={
                "identifier": "webadmin",
                "password": "AdminPassword2026!",
                "csrf_token": csrf,
            },
        )
        self.assertEqual(res.status_code, 303)
        self.assertEqual(res.headers["Location"], "/")

        with self.client.session_transaction() as sess:
            self.assertEqual(sess["username"], "webadmin")
            self.assertEqual(sess["role"], "admin")
            self.assertIn("user_id", sess)

    def test_login_invalid_credentials_returns_error(self):
        csrf = self.get_csrf_token()
        res = self.client.post(
            "/login",
            data={
                "identifier": "webadmin",
                "password": "WrongPassword!",
                "csrf_token": csrf,
            },
        )
        self.assertEqual(res.status_code, 200)
        self.assertIn(b"Invalid email/username or password", res.data)

    def test_logout_clears_session(self):
        csrf = self.get_csrf_token()
        self.client.post(
            "/login",
            data={
                "identifier": "webadmin",
                "password": "AdminPassword2026!",
                "csrf_token": csrf,
            },
        )
        # Verify logged in and obtain fresh session CSRF token
        with self.client.session_transaction() as sess:
            self.assertIn("user_id", sess)
            auth_csrf = sess.get("_csrf_token")

        # Log out using the authenticated session's CSRF token
        res = self.client.post("/logout", data={"csrf_token": auth_csrf})
        self.assertEqual(res.status_code, 303)
        self.assertIn("/login", res.headers["Location"])

        # Verify session cleared
        with self.client.session_transaction() as sess:
            self.assertNotIn("user_id", sess)

    def test_csrf_protection_on_state_changing_requests(self):
        # Missing CSRF token
        res = self.client.post(
            "/login",
            data={"identifier": "webadmin", "password": "AdminPassword2026!"},
        )
        self.assertEqual(res.status_code, 400)
        self.assertIn(b"invalid CSRF token", res.data)

        # Invalid CSRF token
        res2 = self.client.post(
            "/login",
            data={
                "identifier": "webadmin",
                "password": "AdminPassword2026!",
                "csrf_token": "fake_token_value",
            },
        )
        self.assertEqual(res2.status_code, 400)
        self.assertIn(b"invalid CSRF token", res2.data)

    def test_session_cookie_security_attributes(self):
        res = self.client.get("/login")
        cookies = res.headers.getlist("Set-Cookie")
        self.assertTrue(any("prestige_session=" in c for c in cookies))
        session_cookie = next(c for c in cookies if "prestige_session=" in c)
        self.assertIn("HttpOnly", session_cookie)
        self.assertIn("SameSite=Lax", session_cookie)


if __name__ == "__main__":
    unittest.main()
