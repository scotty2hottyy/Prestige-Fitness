"""Issue #8: connection, lifecycle, transaction and indexing tests."""

from pathlib import Path
import sqlite3
import tempfile
import unittest

from database.connection import (
    DEFAULT_DB_PATH,
    connect_database,
    initialize_database,
    reset_database,
    transaction,
)


class ConnectionTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.path = Path(self.tempdir.name) / "isolated.db"

    def tearDown(self):
        self.tempdir.cleanup()

    def test_foreign_keys_enabled_per_connection(self):
        for _ in range(2):
            db = connect_database(":memory:")
            try:
                self.assertEqual(db.execute("PRAGMA foreign_keys").fetchone()[0], 1)
                self.assertIsInstance(db.execute("SELECT 1").fetchone(), sqlite3.Row)
            finally:
                db.close()

    def test_initialize_creates_ten_tables_and_indexes(self):
        db = initialize_database(self.path)
        try:
            tables = {r["name"] for r in db.execute(
                "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name NOT LIKE 'sqlite_%'"
            )}
            self.assertEqual(len(tables), 10)
            indexes = {r["name"] for r in db.execute(
                "SELECT name FROM sqlite_master WHERE type='index'"
            )}
            self.assertIn("idx_invoices_subscription_due", indexes)
            self.assertIn("idx_payments_invoice_result", indexes)
            self.assertIn("idx_roster_member", indexes)
            self.assertIn("uq_open_checkin", indexes)
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
        finally:
            db.close()

    def test_initialize_rejects_existing_populated_database(self):
        db = initialize_database(self.path)
        db.close()
        with self.assertRaises(FileExistsError):
            initialize_database(self.path)

    def test_transactions_commit_and_rollback(self):
        db = initialize_database(self.path)
        try:
            query = ("INSERT INTO Staff "
                     "(first_name,last_name,email,role,employment_status) "
                     "VALUES (?,?,?,?,?)")
            with transaction(db):
                db.execute(query, ("A", "B", "a@example.com", "manager", "active"))
            self.assertEqual(db.execute("SELECT COUNT(*) FROM Staff").fetchone()[0], 1)
            with self.assertRaises(ValueError):
                with transaction(db):
                    db.execute(query, ("C", "D", "c@example.com", "front_desk", "active"))
                    raise ValueError("simulate failure")
            self.assertEqual(db.execute("SELECT COUNT(*) FROM Staff").fetchone()[0], 1)
        finally:
            db.close()

    def test_foreign_keys_reject_invalid_row(self):
        db = initialize_database(self.path)
        try:
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute(
                    "INSERT INTO CheckIns(member_id,recorded_by_staff_id,checkin_at) "
                    "VALUES (99,99,'2026-11-07T12:00:00Z')"
                )
        finally:
            db.close()

    def test_reset_requires_confirmation_and_excludes_default(self):
        db = initialize_database(self.path)
        db.close()
        with self.assertRaises(ValueError):
            reset_database(self.path)
        with self.assertRaises(ValueError):
            reset_database(DEFAULT_DB_PATH, confirm=True)
        with self.assertRaises(ValueError):
            reset_database(None, confirm=True)

    def test_confirmed_reset_clears_data_and_preserves_schema(self):
        db = initialize_database(self.path)
        try:
            with transaction(db):
                db.execute(
                    "INSERT INTO Staff(first_name,last_name,email,role,employment_status) "
                    "VALUES ('A','B','a@example.com','manager','active')"
                )
        finally:
            db.close()
        reset = reset_database(self.path, confirm=True)
        try:
            self.assertEqual(reset.execute("SELECT COUNT(*) FROM Staff").fetchone()[0], 0)
            self.assertEqual(reset.execute("PRAGMA foreign_keys").fetchone()[0], 1)
            self.assertEqual(len(reset.execute(
                "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name NOT LIKE 'sqlite_%'"
            ).fetchall()), 10)
            self.assertEqual(reset.execute("PRAGMA foreign_key_check").fetchall(), [])
        finally:
            reset.close()

    def test_reset_rejects_unrelated_schema(self):
        with sqlite3.connect(self.path) as db:
            db.execute("CREATE TABLE unrelated (id INTEGER)")
        with self.assertRaises(ValueError):
            reset_database(self.path, confirm=True)


if __name__ == "__main__":
    unittest.main()
