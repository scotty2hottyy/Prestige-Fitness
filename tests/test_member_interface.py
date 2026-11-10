"""Issue #22: browser member register/edit/search/deactivate and validation."""
from pathlib import Path
import re
import tempfile
import unittest

from app import create_app
from database.connection import initialize_database
from services.members import create_member, get_member


class MemberInterfaceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "web_members.db"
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

    def token(self, url):
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        match = re.search(rb'name="csrf_token" value="([a-f0-9]+)"', response.data)
        self.assertIsNotNone(match)
        return match.group(1).decode()

    def registration(self, **changes):
        values = dict(
            first_name="Taylor", last_name="Member",
            date_of_birth="1992-05-01", email="taylor@example.org",
            phone="555-0100", emergency_contact_name="Alex",
        )
        values.update(changes)
        values["csrf_token"] = self.token("/members/new")
        return self.client.post("/members/new", data=values)

    def existing(self):
        return create_member(
            self.db, first_name="Demo", last_name="Example",
            date_of_birth="1988-02-01", email="demo@example.org",
            phone="555-0101",
        )

    def test_form_has_all_profile_fields_and_navigation(self):
        body = self.client.get("/members/new").data
        for field in (
            b'first_name', b'last_name', b'date_of_birth', b'email', b'phone',
            b'street_address', b'city', b'state', b'postal_code',
            b'emergency_contact_name', b'emergency_contact_phone',
        ):
            self.assertIn(b'name="' + field + b'"', body)
        self.assertIn(b'aria-label="Application navigation"', body)
        self.assertIn(b"Register member", body)

    def test_register_search_profile_then_edit(self):
        response = self.registration()
        self.assertEqual(response.status_code, 303)
        target = response.headers["Location"]
        self.assertRegex(target, r"/members/\d+$")
        member_id = int(target.rsplit("/", 1)[1])
        self.assertEqual(get_member(self.db, member_id)["email"], "taylor@example.org")
        directory = self.client.get("/members?q=Taylor")
        self.assertIn(b"Taylor Member", directory.data)
        self.assertIn(target.encode(), directory.data)
        profile = self.client.get(target)
        self.assertEqual(profile.status_code, 200)
        self.assertIn(b"555-0100", profile.data)
        edited = self.client.post(
            f"{target}/edit", data=dict(
                first_name="Taylor", last_name="Revised",
                date_of_birth="1992-05-01", email="revised@example.org",
                city="Baton Rouge", emergency_contact_name="Alex",
                csrf_token=self.token(f"{target}/edit"),
            ),
        )
        self.assertEqual(edited.status_code, 303)
        saved = get_member(self.db, member_id)
        self.assertEqual(saved["last_name"], "Revised")
        self.assertEqual(saved["city"], "Baton Rouge")
        self.assertEqual(saved["email"], "revised@example.org")
        self.assertEqual(saved["phone"], None)

    def test_registration_missing_required_field_returns_400_and_no_write(self):
        response = self.registration(first_name="")
        self.assertEqual(response.status_code, 400)
        self.assertIn(b"First name is required", response.data)
        self.assertEqual(self.db.execute(
            "SELECT COUNT(*) FROM Members"
        ).fetchone()[0], 0)

    def test_bad_birthdate_and_email_show_validation_errors(self):
        for invalid in (
            {"date_of_birth": "2026-02-30"},
            {"email": "not-an-email"},
        ):
            with self.subTest(invalid=invalid):
                response = self.registration(**invalid)
                self.assertEqual(response.status_code, 400)
                self.assertIn(b'role="alert"', response.data)
        self.assertEqual(self.db.execute(
            "SELECT COUNT(*) FROM Members"
        ).fetchone()[0], 0)

    def test_duplicate_email_does_not_overwrite_existing_member(self):
        member_id = self.existing()
        response = self.registration(email="DEMO@example.org")
        self.assertEqual(response.status_code, 400)
        self.assertIn(b"Email already belongs to a member", response.data)
        self.assertEqual(get_member(self.db, member_id)["first_name"], "Demo")
        self.assertEqual(self.db.execute(
            "SELECT COUNT(*) FROM Members"
        ).fetchone()[0], 1)

    def test_edit_validation_preserves_old_values(self):
        member_id = self.existing()
        response = self.client.post(
            f"/members/{member_id}/edit",
            data=dict(first_name="Changed", last_name="Example",
                      date_of_birth="not-a-date", email="demo@example.org",
                      csrf_token=self.token(f"/members/{member_id}/edit")),
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(get_member(self.db, member_id)["first_name"], "Demo")

    def test_deactivation_requires_explicit_confirmation(self):
        member_id = self.existing()
        path = f"/members/{member_id}"
        token = self.token(path)
        response = self.client.post(
            f"{path}/deactivate", data={"csrf_token": token},
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(get_member(self.db, member_id)["profile_status"], "active")

    def test_deactivate_retains_record_and_prevents_later_edit(self):
        member_id = self.existing()
        path = f"/members/{member_id}"
        response = self.client.post(
            f"{path}/deactivate",
            data={"confirm": "yes", "csrf_token": self.token(path)},
        )
        self.assertEqual(response.status_code, 303)
        self.assertEqual(get_member(self.db, member_id)["profile_status"], "inactive")
        self.assertIn(b"Demo Example", self.client.get(
            "/members?inactive=1"
        ).data)
        edit = self.client.post(
            f"{path}/edit", data=dict(first_name="Altered",
                                     csrf_token=self.token(f"{path}/edit")),
        )
        self.assertEqual(edit.status_code, 409)
        self.assertEqual(get_member(self.db, member_id)["first_name"], "Demo")

    def test_missing_or_invalid_form_token_rejected(self):
        response = self.client.post("/members/new", data={
            "first_name": "A", "last_name": "B",
            "date_of_birth": "1990-01-01", "email": "a@example.org",
        })
        self.assertEqual(response.status_code, 400)
        invalid = self.client.post("/members/new", data={
            "csrf_token": "fake", "first_name": "A", "last_name": "B",
            "date_of_birth": "1990-01-01", "email": "a@example.org",
        })
        self.assertEqual(invalid.status_code, 400)
        self.assertEqual(self.db.execute(
            "SELECT COUNT(*) FROM Members"
        ).fetchone()[0], 0)

    def test_unknown_member_get_edit_and_deactivate_return_404(self):
        self.assertEqual(self.client.get("/members/9999").status_code, 404)
        self.assertEqual(self.client.get("/members/9999/edit").status_code, 404)
        token = self.token("/members/new")
        self.assertEqual(self.client.post(
            "/members/9999/deactivate",
            data={"csrf_token": token, "confirm": "yes"},
        ).status_code, 404)

    def test_xss_escaped_from_profile_and_invalid_form(self):
        member_id = create_member(
            self.db, first_name="<script>alert(1)</script>",
            last_name="Person", date_of_birth="1990-01-01",
            email="escape@example.org",
        )
        profile = self.client.get(f"/members/{member_id}")
        self.assertIn(b"&lt;script&gt;", profile.data)
        self.assertNotIn(b"<script>", profile.data)
        invalid = self.registration(
            first_name="<img src=x onerror=alert(1)>", email="bad",
        )
        self.assertEqual(invalid.status_code, 400)
        self.assertNotIn(b"<img src=x onerror=alert(1)>", invalid.data)

    def test_oversized_input_and_unexpected_field_are_not_persisted(self):
        response = self.registration(first_name="x" * 256)
        self.assertEqual(response.status_code, 400)
        second = self.registration(profile_status="inactive")
        self.assertEqual(second.status_code, 303)
        member_id = int(second.headers["Location"].rsplit("/", 1)[1])
        self.assertEqual(get_member(self.db, member_id)["profile_status"], "active")

    def test_missing_db_never_initialized_by_form_route(self):
        missing = Path(self.temp.name) / "missing.db"
        client = create_app(database_path=missing).test_client()
        self.login(client)
        self.assertEqual(client.get("/members/new").status_code, 503)
        self.assertFalse(missing.exists())


if __name__ == "__main__":
    unittest.main()
