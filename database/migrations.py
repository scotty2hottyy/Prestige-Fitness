"""Database migration manager for Prestige Fitness authentication and extensions.

Executes migrations atomically without executescript(), ensuring that partial
failures are rolled back completely and databases remain in a recoverable state.

Run from repository root:
    python -m database.migrations --db database/prestige_fitness.db
    python -m database.migrations --db database/demo.db
"""

import argparse
from pathlib import Path
import sqlite3
from typing import Optional, Union

from database.connection import connect_database, transaction

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"


def split_sql_statements(sql: str) -> list[str]:
    """Split SQL script into executable statements, stripping comments and preserving quotes.

    Avoids using connection.executescript() which commits transactions implicitly
    in sqlite3, preventing rollbacks on partial failure.
    """
    statements = []
    current = []
    in_single_quote = False
    in_double_quote = False
    in_line_comment = False

    i = 0
    n = len(sql)
    while i < n:
        char = sql[i]
        next_char = sql[i + 1] if i + 1 < n else ""

        # Handle single-line comments (-- ...)
        if in_line_comment:
            if char == "\n":
                in_line_comment = False
                current.append(" ")
            i += 1
            continue

        if not in_single_quote and not in_double_quote:
            if char == "-" and next_char == "-":
                in_line_comment = True
                i += 2
                continue

        # Handle quoted string literals
        if char == "'" and not in_double_quote:
            if in_single_quote and next_char == "'":
                current.append("''")
                i += 2
                continue
            in_single_quote = not in_single_quote
            current.append(char)
            i += 1
            continue
        elif char == '"' and not in_single_quote:
            if in_double_quote and next_char == '"':
                current.append('""')
                i += 2
                continue
            in_double_quote = not in_double_quote
            current.append(char)
            i += 1
            continue

        # Statement separator
        if char == ";" and not in_single_quote and not in_double_quote:
            stmt = "".join(current).strip()
            if stmt:
                statements.append(stmt)
            current = []
            i += 1
            continue

        current.append(char)
        i += 1

    last_stmt = "".join(current).strip()
    if last_stmt:
        statements.append(last_stmt)

    return statements


def apply_migrations(
    target: Union[sqlite3.Connection, Path, str],
    migrations_dir: Optional[Path] = None,
) -> list[str]:
    """Apply all pending migration SQL files in sorted order atomically.

    Executes statements with connection.execute() inside a transaction(db) block,
    ensuring full rollback on error without executescript()'s implicit commit.
    Returns the list of applied migration script names.
    """
    should_close = False
    if isinstance(target, sqlite3.Connection):
        db = target
    else:
        db = connect_database(target)
        should_close = True

    migration_path = Path(migrations_dir) if migrations_dir else MIGRATIONS_DIR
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
        migration_files = sorted(migration_path.glob("*.sql"))
        for mfile in migration_files:
            name = mfile.name
            if name in existing:
                continue

            sql_content = mfile.read_text(encoding="utf-8")
            statements = split_sql_statements(sql_content)

            # Atomically execute all statements in this migration file
            with transaction(db):
                for statement in statements:
                    db.execute(statement)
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
