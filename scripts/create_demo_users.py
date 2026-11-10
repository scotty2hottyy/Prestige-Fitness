"""Seed initial demonstration accounts for Prestige Fitness.

Creates demonstration accounts for all three roles:
1. Admin (username: admin)
2. Staff (username: staff)
3. User  (username: member)

Passwords can be provided via environment variables:
    DEMO_ADMIN_PASSWORD (default: PrestigeAdmin2026!)
    DEMO_STAFF_PASSWORD (default: PrestigeStaff2026!)
    DEMO_USER_PASSWORD  (default: PrestigeMember2026!)

Usage:
    python scripts/create_demo_users.py --db database/demo.db
    python scripts/create_demo_users.py --db database/prestige_fitness.db
"""

import argparse
import os
from pathlib import Path
import sqlite3

from database.connection import connect_database
from database.migrations import apply_migrations, has_auth_schema
from services.auth import (
    ROLE_ADMIN,
    ROLE_STAFF,
    ROLE_USER,
    create_user_account,
    update_user_password,
)

DEFAULT_ADMIN_PWD = os.environ.get("DEMO_ADMIN_PASSWORD", "PrestigeAdmin2026!")
DEFAULT_STAFF_PWD = os.environ.get("DEMO_STAFF_PASSWORD", "PrestigeStaff2026!")
DEFAULT_USER_PWD = os.environ.get("DEMO_USER_PASSWORD", "PrestigeMember2026!")


def seed_demo_users(db_path: Path, verbose: bool = True) -> list[dict]:
    """Seed or update demo accounts for Admin, Staff, and User roles."""
    path = Path(db_path).expanduser().resolve()
    if not path.is_file():
        raise FileNotFoundError(f"Database file not found: {path}")

    # Ensure migrations are applied first
    apply_migrations(path)

    db = connect_database(path)
    created_or_updated = []
    try:
        # Check Staff #1 and #3, and Member #1 existence
        has_staff_1 = db.execute("SELECT 1 FROM Staff WHERE staff_id = 1").fetchone() is not None
        has_staff_3 = db.execute("SELECT 1 FROM Staff WHERE staff_id = 3").fetchone() is not None
        has_member_1 = db.execute("SELECT 1 FROM Members WHERE member_id = 1").fetchone() is not None

        accounts = [
            {
                "username": "admin",
                "email": "admin@prestige.example",
                "password": DEFAULT_ADMIN_PWD,
                "role": ROLE_ADMIN,
                "staff_id": 1 if has_staff_1 else None,
                "member_id": None,
            },
            {
                "username": "staff",
                "email": "staff3@prestige.example",
                "password": DEFAULT_STAFF_PWD,
                "role": ROLE_STAFF,
                "staff_id": 3 if has_staff_3 else (1 if has_staff_1 else None),
                "member_id": None,
            },
            {
                "username": "member",
                "email": "member001@prestige.example",
                "password": DEFAULT_USER_PWD,
                "role": ROLE_USER,
                "staff_id": None,
                "member_id": 1 if has_member_1 else None,
            },
        ]

        for acc in accounts:
            existing = db.execute(
                "SELECT user_id FROM UserAccounts WHERE LOWER(username) = ?",
                (acc["username"].lower(),),
            ).fetchone()

            if existing:
                # Update password and linkages
                user_id = existing[0]
                update_user_password(db, user_id, acc["password"])
                db.execute(
                    """
                    UPDATE UserAccounts 
                    SET email = ?, role = ?, staff_id = ?, member_id = ?, is_active = 1
                    WHERE user_id = ?
                    """,
                    (acc["email"], acc["role"], acc["staff_id"], acc["member_id"], user_id),
                )
                db.commit()
                acc_info = dict(acc)
                acc_info["user_id"] = user_id
                acc_info["action"] = "updated"
                created_or_updated.append(acc_info)
                if verbose:
                    print(f"  [✓] Updated demo user '{acc['username']}' ({acc['role']})")
            else:
                user = create_user_account(
                    db,
                    username=acc["username"],
                    email=acc["email"],
                    password=acc["password"],
                    role=acc["role"],
                    staff_id=acc["staff_id"],
                    member_id=acc["member_id"],
                )
                user["action"] = "created"
                user["password"] = acc["password"]
                created_or_updated.append(user)
                if verbose:
                    print(f"  [✓] Created demo user '{acc['username']}' ({acc['role']})")

        return created_or_updated
    finally:
        db.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--db",
        default="database/demo.db",
        help="Path to the SQLite database file to seed with demo users",
    )
    args = parser.parse_args()

    target = Path(args.db)
    print(f"Seeding demo users into: {target}")
    seed_demo_users(target, verbose=True)
    print("\nDemo credentials:")
    print("  Admin:  admin  / PrestigeAdmin2026!  (or DEMO_ADMIN_PASSWORD)")
    print("  Staff:  staff  / PrestigeStaff2026!  (or DEMO_STAFF_PASSWORD)")
    print("  User:   member / PrestigeMember2026!  (or DEMO_USER_PASSWORD)")


if __name__ == "__main__":
    main()
