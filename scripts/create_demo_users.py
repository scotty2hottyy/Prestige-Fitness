"""Seed initial demonstration accounts for Prestige Fitness.

Creates demonstration accounts for all three roles:
1. Admin (username: admin)
2. Staff (username: staff)
3. User  (username: member)

Security requirements:
- Passwords MUST be explicitly supplied via CLI options or environment variables.
  Public default passwords are not allowed.
- Re-running this script will NEVER silently overwrite existing passwords or
  reactivate disabled accounts.

Environment variables:
    DEMO_ADMIN_PASSWORD
    DEMO_STAFF_PASSWORD
    DEMO_USER_PASSWORD

Usage:
    python scripts/create_demo_users.py --db database/demo.db \
        --admin-password "AdminPass123!" \
        --staff-password "StaffPass123!" \
        --user-password "MemberPass123!"

    # Or using environment variables:
    DEMO_ADMIN_PASSWORD="AdminPass123!" \
    DEMO_STAFF_PASSWORD="StaffPass123!" \
    DEMO_USER_PASSWORD="MemberPass123!" \
    python scripts/create_demo_users.py --db database/demo.db
"""

import argparse
import os
from pathlib import Path
import sqlite3
import sys
from typing import Optional

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from database.connection import connect_database
from database.migrations import apply_migrations
from services.auth import (
    ROLE_ADMIN,
    ROLE_STAFF,
    ROLE_USER,
    create_user_account,
)


def seed_demo_users(
    db_path: Path,
    *,
    admin_password: Optional[str] = None,
    staff_password: Optional[str] = None,
    user_password: Optional[str] = None,
    verbose: bool = True,
) -> list[dict]:
    """Seed demo accounts for Admin, Staff, and User roles safely.

    - Requires explicitly supplied passwords for new accounts.
    - Preserves existing passwords and active statuses if accounts already exist.
    """
    path = Path(db_path).expanduser().resolve()
    if not path.is_file():
        raise FileNotFoundError(f"Database file not found: {path}")

    # Ensure migrations are applied first
    apply_migrations(path)

    # Resolve passwords from parameters or environment
    supplied_passwords = {
        ROLE_ADMIN: admin_password or os.environ.get("DEMO_ADMIN_PASSWORD"),
        ROLE_STAFF: staff_password or os.environ.get("DEMO_STAFF_PASSWORD"),
        ROLE_USER: user_password or os.environ.get("DEMO_USER_PASSWORD"),
    }

    db = connect_database(path)
    created_or_preserved = []
    try:
        # Check Staff #1 and #3, and Member #1 existence for safe linkage
        has_staff_1 = db.execute("SELECT 1 FROM Staff WHERE staff_id = 1").fetchone() is not None
        has_staff_3 = db.execute("SELECT 1 FROM Staff WHERE staff_id = 3").fetchone() is not None
        has_member_1 = db.execute("SELECT 1 FROM Members WHERE member_id = 1").fetchone() is not None

        accounts = [
            {
                "username": "admin",
                "email": "admin@prestige.example",
                "role": ROLE_ADMIN,
                "staff_id": 1 if has_staff_1 else None,
                "member_id": None,
            },
            {
                "username": "staff",
                "email": "staff3@prestige.example",
                "role": ROLE_STAFF,
                "staff_id": 3 if has_staff_3 else (1 if has_staff_1 else None),
                "member_id": None,
            },
            {
                "username": "member",
                "email": "member001@prestige.example",
                "role": ROLE_USER,
                "staff_id": None,
                "member_id": 1 if has_member_1 else None,
            },
        ]

        for acc in accounts:
            existing = db.execute(
                "SELECT user_id, email, role, is_active FROM UserAccounts WHERE LOWER(username) = ?",
                (acc["username"].lower(),),
            ).fetchone()

            if existing:
                # Account already exists: NEVER overwrite password or reactivate disabled account
                user_id = existing["user_id"]
                is_active = existing["is_active"]
                acc_info = dict(acc)
                acc_info["user_id"] = user_id
                acc_info["is_active"] = is_active
                acc_info["action"] = "preserved"
                created_or_preserved.append(acc_info)
                if verbose:
                    status_text = "active" if is_active else "deactivated"
                    print(
                        f"  [-] Demo user '{acc['username']}' already exists ({status_text}); "
                        f"preserving existing password and account status."
                    )
                continue

            # For new accounts, password is strictly required
            role = acc["role"]
            password = supplied_passwords.get(role)
            if not password:
                param_name = "user" if role == ROLE_USER else role
                raise ValueError(
                    f"Password for demo account '{acc['username']}' ({role}) must be explicitly "
                    f"supplied via --{param_name}-password CLI argument or DEMO_{role.upper()}_PASSWORD "
                    f"environment variable."
                )

            user = create_user_account(
                db,
                username=acc["username"],
                email=acc["email"],
                password=password,
                role=role,
                staff_id=acc["staff_id"],
                member_id=acc["member_id"],
                must_change_password=0,
            )
            user["action"] = "created"
            created_or_preserved.append(user)
            if verbose:
                print(f"  [✓] Created demo user '{acc['username']}' ({role})")

        return created_or_preserved
    finally:
        db.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--db",
        default="database/demo.db",
        help="Path to the SQLite database file to seed with demo users",
    )
    parser.add_argument(
        "--admin-password",
        help="Password for the admin demo account (or set DEMO_ADMIN_PASSWORD)",
    )
    parser.add_argument(
        "--staff-password",
        help="Password for the staff demo account (or set DEMO_STAFF_PASSWORD)",
    )
    parser.add_argument(
        "--user-password",
        help="Password for the member demo account (or set DEMO_USER_PASSWORD)",
    )
    parser.add_argument(
        "--all-passwords",
        help="Shorthand to apply the same password to all newly created accounts",
    )
    args = parser.parse_args()

    admin_pwd = args.admin_password or args.all_passwords
    staff_pwd = args.staff_password or args.all_passwords
    user_pwd = args.user_password or args.all_passwords

    target = Path(args.db)
    print(f"Provisioning demo users into: {target}")
    seed_demo_users(
        target,
        admin_password=admin_pwd,
        staff_password=staff_pwd,
        user_password=user_pwd,
        verbose=True,
    )


if __name__ == "__main__":
    main()
