"""Regression tests for atomic database migrations and safe demo-user seeding.

Verifies:
1. Migration atomicity: failures roll back all partial statements; no orphan tables or records.
2. Safe recoverability: fixing a failed migration allows it to re-run and succeed cleanly.
3. Explicit password requirement: demo accounts require explicitly supplied passwords.
4. Rerun idempotency: rerunning demo seeding NEVER silently resets passwords or reactivates disabled accounts.
"""

import os
from pathlib import Path
import sqlite3
import tempfile
import unittest

from database.connection import connect_database, initialize_database
from database.migrations import apply_migrations, has_auth_schema, split_sql_statements
from scripts.create_demo_users import seed_demo_users
from services.auth import (
    authenticate_user,
    get_user_by_id,
    set_user_active_status,
    update_user_password,
    verify_password,
)


class MigrationAtomicityTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        self.db_path = Path(self.tempdir.name) / "test_migration.db"
        self.migrations_dir = Path(self.tempdir.name) / "migrations"
        self.migrations_dir.mkdir()
        self.db = initialize_database(self.db_path)
        self.addCleanup(self.db.close)

    def test_split_sql_statements_handles_comments_and_semicolons(self):
        sql = """
        -- First comment
        CREATE TABLE Alpha (id INT PRIMARY KEY);
        -- Second comment
        CREATE TABLE Beta (name TEXT NOT NULL CHECK(name != 'semi;colon'));
        """
        stmts = split_sql_statements(sql)
        self.assertEqual(len(stmts), 2)
        self.assertTrue(stmts[0].startswith("CREATE TABLE Alpha"))
        self.assertTrue(stmts[1].startswith("CREATE TABLE Beta"))

    def test_migration_failure_rolls_back_completely_and_is_recoverable(self):
        # Create a broken migration script with a valid statement followed by an error
        bad_migration = self.migrations_dir / "001_bad.sql"
        bad_migration.write_text(
            """
            CREATE TABLE ShouldBeRolledBack (id INTEGER PRIMARY KEY);
            CREATE TABLE SecondTable (id INTEGER PRIMARY KEY);
            INVALID SQL SYNTAX HERE;
            """,
            encoding="utf-8",
        )

        # Applying migrations must fail
        with self.assertRaises(sqlite3.OperationalError):
            apply_migrations(self.db, migrations_dir=self.migrations_dir)

        # Invariant 1: First statement was rolled back, table does NOT exist
        tables = [
            r[0]
            for r in self.db.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        ]
        self.assertNotIn("ShouldBeRolledBack", tables)
        self.assertNotIn("SecondTable", tables)

        # Invariant 2: Failed migration is NOT recorded in SchemaMigrations
        mig_records = [
            r[0]
            for r in self.db.execute(
                "SELECT migration_name FROM SchemaMigrations"
            ).fetchall()
        ]
        self.assertNotIn("001_bad.sql", mig_records)

        # Invariant 3: Fix the migration script
        bad_migration.write_text(
            """
            CREATE TABLE RecoveredTable (id INTEGER PRIMARY KEY, note TEXT);
            CREATE INDEX idx_recovered_note ON RecoveredTable(note);
            """,
            encoding="utf-8",
        )

        # Re-running migrations now succeeds cleanly without leftover collision
        applied = apply_migrations(self.db, migrations_dir=self.migrations_dir)
        self.assertEqual(applied, ["001_bad.sql"])

        tables_after = [
            r[0]
            for r in self.db.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        ]
        self.assertIn("RecoveredTable", tables_after)


class DemoAccountSeedingTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        self.db_path = Path(self.tempdir.name) / "test_demo_seed.db"
        self.db = initialize_database(self.db_path)
        self.db.execute(
            "INSERT INTO Staff (staff_id, first_name, last_name, email, role, employment_status) "
            "VALUES (1, 'Admin', 'One', 'admin@example.org', 'manager', 'active'), "
            "       (3, 'Staff', 'Three', 'staff@example.org', 'front_desk', 'active')"
        )
        self.db.execute(
            "INSERT INTO Members (member_id, first_name, last_name, date_of_birth, email, registered_at, profile_status) "
            "VALUES (1, 'Member', 'One', '1990-01-01', 'member001@prestige.example', '2026-01-01T00:00:00Z', 'active')"
        )
        self.db.commit()
        self.addCleanup(self.db.close)

    def test_seeding_without_supplied_passwords_raises_value_error(self):
        # Clear any environment variables that might be set
        env_backup = {}
        for var in ("DEMO_ADMIN_PASSWORD", "DEMO_STAFF_PASSWORD", "DEMO_USER_PASSWORD"):
            if var in os.environ:
                env_backup[var] = os.environ.pop(var)

        try:
            with self.assertRaises(ValueError) as ctx:
                seed_demo_users(self.db_path, verbose=False)
            self.assertIn("must be explicitly supplied", str(ctx.exception))
        finally:
            os.environ.update(env_backup)

    def test_seeding_with_explicit_passwords_succeeds(self):
        results = seed_demo_users(
            self.db_path,
            admin_password="AdminExplicit123!",
            staff_password="StaffExplicit123!",
            user_password="UserExplicit123!",
            verbose=False,
        )
        self.assertEqual(len(results), 3)
        self.assertTrue(all(r["action"] == "created" for r in results))

        # Verify authentication works with supplied passwords
        admin_auth = authenticate_user(self.db, "admin", "AdminExplicit123!")
        self.assertEqual(admin_auth["role"], "admin")
        self.assertEqual(admin_auth["staff_id"], 1)

        staff_auth = authenticate_user(self.db, "staff", "StaffExplicit123!")
        self.assertEqual(staff_auth["role"], "staff")

        user_auth = authenticate_user(self.db, "member", "UserExplicit123!")
        self.assertEqual(user_auth["role"], "user")
        self.assertEqual(user_auth["member_id"], 1)

    def test_rerunning_seed_does_not_reset_passwords_or_reactivate_accounts(self):
        # 1. Initial creation
        seed_demo_users(
            self.db_path,
            admin_password="InitialPassword123!",
            staff_password="InitialPassword123!",
            user_password="InitialPassword123!",
            verbose=False,
        )

        # 2. Modify password of 'staff' and deactivate 'member'
        staff_row = self.db.execute(
            "SELECT user_id FROM UserAccounts WHERE username = 'staff'"
        ).fetchone()
        update_user_password(self.db, staff_row["user_id"], "NewCustomPassword456!")

        member_row = self.db.execute(
            "SELECT user_id FROM UserAccounts WHERE username = 'member'"
        ).fetchone()
        set_user_active_status(self.db, member_row["user_id"], False)

        # Verify current state
        self.assertTrue(
            verify_password(
                self.db.execute(
                    "SELECT password_hash FROM UserAccounts WHERE username='staff'"
                ).fetchone()[0],
                "NewCustomPassword456!",
            )
        )
        self.assertEqual(
            self.db.execute(
                "SELECT is_active FROM UserAccounts WHERE username='member'"
            ).fetchone()[0],
            0,
        )

        # 3. Re-run demo seeding with different passwords
        rerun_results = seed_demo_users(
            self.db_path,
            admin_password="IgnoredNewPassword999!",
            staff_password="IgnoredNewPassword999!",
            user_password="IgnoredNewPassword999!",
            verbose=False,
        )
        self.assertTrue(all(r["action"] == "preserved" for r in rerun_results))

        # Invariant 1: Custom password was NOT overwritten
        staff_auth = authenticate_user(self.db, "staff", "NewCustomPassword456!")
        self.assertIsNotNone(staff_auth)

        # Invariant 2: Deactivated account was NOT silently reactivated
        member_status = self.db.execute(
            "SELECT is_active FROM UserAccounts WHERE username='member'"
        ).fetchone()[0]
        self.assertEqual(member_status, 0)


if __name__ == "__main__":
    unittest.main()
