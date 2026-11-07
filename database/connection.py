"""SQLite connection and schema lifecycle helpers (Issue #8).

Database creation/reset is explicit; opening a connection never changes the schema.
"""

from contextlib import contextmanager, closing
from pathlib import Path
import sqlite3

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB_PATH = PROJECT_ROOT / "database" / "prestige_fitness.db"
SCHEMA_PATH = Path(__file__).with_name("schema.sql")


def connect_database(db_path=None):
    """Open a SQLite connection with foreign keys enabled.

    Caller must close the returned connection (or use a helper below).
    Passing ':memory:' provides an isolated in-memory database.
    """
    target = str(DEFAULT_DB_PATH if db_path is None else db_path)
    db = sqlite3.connect(target)
    try:
        db.execute("PRAGMA foreign_keys = ON")
        if db.execute("PRAGMA foreign_keys").fetchone()[0] != 1:
            raise RuntimeError("SQLite foreign-key enforcement is unavailable")
        db.row_factory = sqlite3.Row
        return db
    except BaseException:
        db.close()
        raise


@contextmanager
def transaction(db):
    """Commit a successful unit of work; roll back on an error.

    Avoid using connection.executescript() inside this block; SQLite's
    executescript() commits an existing transaction before executing.
    """
    if db.in_transaction:
        raise RuntimeError("Transaction already active")
    db.execute("BEGIN")
    try:
        yield db
        db.commit()
    except BaseException:
        db.rollback()
        raise


def initialize_database(db_path=None):
    """Create the ten approved tables in a new/empty database.

    Rejects non-empty databases rather than silently overwriting data.
    """
    db = connect_database(db_path)
    try:
        existing = db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND "
            "name NOT LIKE 'sqlite_%'"
        ).fetchall()
        if existing:
            raise FileExistsError("Database already contains tables; use explicit reset")
        db.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
        return db
    except BaseException:
        db.close()
        raise


def reset_database(db_path, *, confirm=False):
    """Erase tables/data and rebuild schema only with explicit confirmation.

    Intended for a named test/development database, never the default DB
    silently. Existing SQLite connections to the file must be closed.
    """
    if not confirm:
        raise ValueError("Destructive reset requires confirm=True")
    if db_path is None or str(db_path) == ":memory:":
        raise ValueError("Specify an explicit filesystem database path")
    path = Path(db_path).expanduser().resolve()
    if path == DEFAULT_DB_PATH.resolve():
        raise ValueError("Refusing to reset default application database")
    if not path.exists():
        raise FileNotFoundError(path)
    if not path.is_file():
        raise ValueError("Database path must be a regular file")
    with closing(sqlite3.connect(str(path))) as probe:
        if probe.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("Target is not a healthy SQLite database")
    # Reset by dropping the ten approved tables in dependency order.
    # No deletion of the DB file; other unrelated tables are not allowed.
    db = connect_database(path)
    try:
        names = {row[0] for row in db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name NOT LIKE 'sqlite_%'"
        )}
        expected = {"Members", "MembershipPlans", "Staff", "Subscriptions",
                    "SubscriptionMembers", "Invoices", "Payments", "Commissions",
                    "MembershipRequests", "CheckIns"}
        if names != expected:
            raise ValueError("Reset requires exactly the approved ten-table database")
        db.close()
        # A sidecar-free drop/rebuild keeps the path stable. SQLite does not
        # allow toggling foreign_keys inside a transaction.
        db = sqlite3.connect(str(path))
        db.execute("PRAGMA foreign_keys=OFF")
        db.execute("BEGIN")
        for table in ("CheckIns", "MembershipRequests", "Commissions",
                      "Payments", "Invoices", "SubscriptionMembers",
                      "Subscriptions", "Staff", "MembershipPlans", "Members"):
            db.execute(f"DROP TABLE {table}")
        db.commit()
        db.execute("PRAGMA foreign_keys=ON")
        db.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
        if db.execute("PRAGMA foreign_keys").fetchone()[0] != 1:
            raise RuntimeError("Foreign keys not enabled after reset")
        return db
    except BaseException:
        db.rollback()
        db.close()
        raise
