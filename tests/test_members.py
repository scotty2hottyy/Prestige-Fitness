"""Issue #12: isolated member-profile service and historical-record tests."""

from pathlib import Path
import sqlite3
import tempfile
import unittest

from database.connection import connect_database, initialize_database
from database.seed_demo import make_demo
from services.members import (
    DuplicateMemberEmailError,
    MemberNotFoundError,
    create_member,
    deactivate_member,
    get_member,
    search_members,
    update_member,
)


class MemberServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "members.db"
        self.db = initialize_database(self.path)
        self.addCleanup(self.db.close)

    def create(self, **extra):
        fields = {
            "first_name": " Jordan ",
            "last_name": " Customer ",
            "date_of_birth": "1995-02-28",
            "email": " Jordan@Example.COM ",
            "phone": "555-1000",
            "emergency_contact_name": "Taylor Customer",
            "emergency_contact_phone": "555-2222",
        }
        fields.update(extra)
        return create_member(self.db, **fields)

    def test_create_and_get_member_normalizes_fields(self):
        member_id = self.create()
        row = get_member(self.db, member_id)
        self.assertEqual(row["member_id"], member_id)
        self.assertEqual(row["first_name"], "Jordan")
        self.assertEqual(row["last_name"], "Customer")
        self.assertEqual(row["email"], "jordan@example.com")
        self.assertEqual(row["date_of_birth"], "1995-02-28")
        self.assertEqual(row["profile_status"], "active")
        self.assertTrue(row["registered_at"].endswith("Z"))
        self.assertEqual(row["emergency_contact_phone"], "555-2222")

    def test_search_by_name_email_id_and_case(self):
        member_id = self.create()
        self.create(first_name="Casey", last_name="Other",
                    email="casey@example.com")
        self.assertEqual(len(search_members(self.db)), 2)
        for term in ("JORDAN", "customer", "JORDAN@EXAMPLE.COM", str(member_id)):
            self.assertEqual(
                [r["member_id"] for r in search_members(self.db, term)],
                [member_id],
            )
        self.assertEqual(len(search_members(self.db, limit=1)), 1)
        self.assertEqual(search_members(self.db, "missing"), [])

    def test_search_escapes_wildcards_and_sql_injection(self):
        self.create()
        for term in ("%", "_", "' OR 1=1 --", "\\"):
            self.assertEqual(search_members(self.db, term), [])
        with self.assertRaises(ValueError):
            search_members(self.db, limit=0)
        with self.assertRaises(ValueError):
            search_members(self.db, include_inactive="true")

    def test_update_contact_and_emergency_information(self):
        member_id = self.create()
        before = get_member(self.db, member_id)
        updated = update_member(
            self.db, member_id, email=" New.Address@EXAMPLE.com ",
            phone=" 555-3000 ", street_address=" 12 Demo St ",
            city=" Baton Rouge ", state=" LA ", postal_code="70801",
            emergency_contact_name=" New Contact ",
            emergency_contact_phone=" 555-4000 ",
        )
        self.assertEqual(updated["email"], "new.address@example.com")
        self.assertEqual(updated["phone"], "555-3000")
        self.assertEqual(updated["city"], "Baton Rouge")
        self.assertEqual(updated["emergency_contact_name"], "New Contact")
        self.assertEqual(updated["emergency_contact_phone"], "555-4000")
        self.assertEqual(updated["registered_at"], before["registered_at"])
        self.assertEqual(updated["profile_status"], "active")
        self.assertEqual(updated["member_id"], member_id)

    def test_optional_contact_can_be_cleared(self):
        member_id = self.create()
        updated = update_member(self.db, member_id, phone="  ",
                                emergency_contact_phone=None)
        self.assertIsNone(updated["phone"])
        self.assertIsNone(updated["emergency_contact_phone"])

    def test_duplicate_email_rejected_during_creation_and_update(self):
        member_id = self.create()
        other_id = self.create(first_name="Other", email="other@example.com")
        with self.assertRaises(DuplicateMemberEmailError):
            self.create(email="JORDAN@EXAMPLE.COM")
        with self.assertRaises(DuplicateMemberEmailError):
            update_member(self.db, other_id, email=" Jordan@example.com ")
        self.assertEqual(get_member(self.db, other_id)["email"], "other@example.com")
        # Editing a member without changing ownership of their email is legal.
        self.assertEqual(
            update_member(self.db, member_id, email="JORDAN@EXAMPLE.COM")["email"],
            "jordan@example.com",
        )
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM Members").fetchone()[0], 2)

    def test_required_fields_and_dates_are_validated(self):
        for overrides in (
            {"first_name": " "}, {"email": ""}, {"email": "no-at-sign"},
            {"date_of_birth": "2026-02-30"}, {"date_of_birth": "2999-01-01"},
            {"date_of_birth": "1990-1-1"}, {"phone": 12345},
        ):
            with self.subTest(fields=overrides):
                with self.assertRaises(ValueError):
                    self.create(**overrides)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM Members").fetchone()[0], 0)

    def test_unknown_and_protected_fields_rejected_without_changes(self):
        member_id = self.create()
        original = get_member(self.db, member_id)
        for fields in (
            {"profile_status": "active"}, {"registered_at": "2020-01-01"},
            {"extra_field": "bad"}, {"date_of_birth": "not-a-date"}, {},
        ):
            with self.subTest(fields=fields):
                with self.assertRaises(ValueError):
                    update_member(self.db, member_id, **fields)
        # Python itself rejects a duplicate member_id argument before
        # the service can validate the supplied keyword fields.
        with self.assertRaises(TypeError):
            update_member(self.db, member_id, member_id=123)
        self.assertEqual(get_member(self.db, member_id), original)

    def test_deactivation_is_idempotent_and_search_filters_inactive(self):
        member_id = self.create()
        self.assertEqual(deactivate_member(self.db, member_id)["profile_status"], "inactive")
        self.assertEqual(deactivate_member(self.db, member_id)["profile_status"], "inactive")
        self.assertEqual(search_members(self.db, "Jordan"), [])
        rows = search_members(self.db, "Jordan", include_inactive=True)
        self.assertEqual([r["member_id"] for r in rows], [member_id])
        self.assertEqual(get_member(self.db, member_id)["profile_status"], "inactive")
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM Members").fetchone()[0], 1)

    def test_missing_and_invalid_member_ids(self):
        with self.assertRaises(MemberNotFoundError):
            get_member(self.db, 999)
        with self.assertRaises(MemberNotFoundError):
            update_member(self.db, 999, phone="555-4000")
        with self.assertRaises(MemberNotFoundError):
            deactivate_member(self.db, 999)
        for member_id in (0, -1, "1", True):
            with self.assertRaises(ValueError):
                get_member(self.db, member_id)

    def test_deactivation_preserves_subscription_invoice_and_payment_history(self):
        # Use a separate temporary fixture DB, never the on-disk demo/live DB.
        history_path = Path(self.temp.name) / "history.db"
        make_demo(history_path)
        db = connect_database(history_path)
        try:
            member_id = 1
            before = {
                table: db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                for table in ("Members", "Subscriptions", "SubscriptionMembers",
                              "Invoices", "Payments", "Commissions")
            }
            self.assertGreater(before["Payments"], 0)
            deactivate_member(db, member_id)
            self.assertEqual(get_member(db, member_id)["profile_status"], "inactive")
            after = {
                table: db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                for table in before
            }
            self.assertEqual(after, before)
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
            self.assertGreater(db.execute(
                "SELECT COUNT(*) FROM Subscriptions WHERE primary_member_id=?",
                (member_id,),
            ).fetchone()[0], 0)
        finally:
            db.close()


if __name__ == "__main__":
    unittest.main()
