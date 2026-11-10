"""Database migration manager for Prestige Fitness authentication and extensions.

Run from repository root:
    python -m database.migrations --db database/prestige_fitness.db
    python -m database.migrations --db database/demo.db
"""

import argparse
from pathlib import Path
import sqlite3
from typing import Union

from database.connection import connect_database, transaction

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"


def apply_migrations(target: Union[sqlite3.Connection, Path, str]) -> list[str]:
    """Apply all pending migration SQL files in sorted order.

    Accepts either an active sqlite3.Connection or a filesystem path.
    Returns the list of applied migration script names.
    """
    should_close = False
    if isinstance(target, sqlite3.Connection):
        db = target
    else:
        db = connect_database(target)
        should_close = True

    applied = []
    try:
        # Create migrations tracking table if not exists
        with transaction(db):
            db.execute(
                """
                CREATE TABLE IF NOT EXISTS SchemaMigrations (
                    migration_name TEXT PRIMARY KEY,
                    applied_at TEXT NOT NULL
                )
                """
            )

        # Get list of already applied migrations
        existing = {
            row[0]
            for row in db.execute(
                "SELECT migration_name FROM SchemaMigrations"
            ).fetchall()
        }

        # Find migration SQL files
        migration_files = sorted(MIGRATIONS_DIR.glob("*.sql"))
        for mfile in migration_files:
            name = mfile.name
            if name in existing:
                continue

            sql_content = mfile.read_text(encoding="utf-8")
            with transaction(db):
                db.executescript(sql_content)
                db.execute(
                    "INSERT INTO SchemaMigrations (migration_name, applied_at) "
                    "VALUES (?, datetime('now'))",
                    (name,),
                )
            applied.append(name)

        return applied
    finally:
        if should_close:
            db.close()


def has_auth_schema(db: sqlite3.Connection) -> bool:
    """Check if UserAccounts table exists in the database."""
    row = db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='UserAccounts'"
    ).fetchone()
    return row is not None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--db",
        required=True,
        help="Path to the SQLite database file to migrate",
    )
    args = parser.parse_args()

    target_path = Path(args.db).expanduser().resolve()
    if not target_path.exists():
        raise FileNotFoundError(f"Database file does not exist: {target_path}")

    print(f"Applying migrations to: {target_path}")
    applied = apply_migrations(target_path)
    if applied:
        for name in applied:
            print(f"  [✓] Applied {name}")
    else:
        print("  Database is already up to date. No migrations needed.")


if __name__ == "__main__":
    main()
