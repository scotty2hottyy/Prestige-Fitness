"""Authentication service and user management for Prestige Fitness.

Provides secure password hashing, credential verification, and user management.
Uses Werkzeug's secure hashing (scrypt / pbkdf2) and parameterized SQL queries.
"""

from datetime import datetime, timezone
import re
import sqlite3
from typing import Optional, Dict, Any, List

from werkzeug.security import check_password_hash, generate_password_hash
from database.connection import transaction

ROLE_ADMIN = "admin"
ROLE_STAFF = "staff"
ROLE_USER = "user"
VALID_ROLES = (ROLE_ADMIN, ROLE_STAFF, ROLE_USER)

USERNAME_REGEX = re.compile(r"^[a-zA-Z0-9_\-\.]{3,30}$")
EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class AuthError(Exception):
    """Base error for authentication operations."""
    pass


class InvalidCredentialsError(AuthError):
    """Raised when authentication credentials do not match."""
    pass


class AccountDeactivatedError(AuthError):
    """Raised when an inactive account attempts to log in."""
    pass


class UserExistsError(AuthError):
    """Raised when attempting to create a user with duplicate email/username."""
    pass


class ValidationError(AuthError):
    """Raised when user attributes fail validation."""
    pass


def hash_password(password: str) -> str:
    """Generate a secure password hash using Werkzeug's default method (scrypt)."""
    if not password or len(password) < 8:
        raise ValidationError("Password must be at least 8 characters long.")
    return generate_password_hash(password)


def verify_password(stored_hash: str, password: str) -> bool:
    """Verify a plaintext password against a stored secure hash."""
    if not stored_hash or not password:
        return False
    return check_password_hash(stored_hash, password)


def authenticate_user(
    db: sqlite3.Connection, identifier: str, password: str
) -> Dict[str, Any]:
    """Authenticate a user by username or email.

    Returns the user dictionary on success and updates last_login_at.
    Raises InvalidCredentialsError or AccountDeactivatedError on failure.
    """
    clean_identifier = identifier.strip().lower()
    if not clean_identifier or not password:
        raise InvalidCredentialsError("Email/username and password are required.")

    row = db.execute(
        """
        SELECT user_id, username, email, password_hash, role, staff_id, member_id,
               is_active, created_at, last_login_at
        FROM UserAccounts
        WHERE LOWER(username) = ? OR LOWER(email) = ?
        """,
        (clean_identifier, clean_identifier),
    ).fetchone()

    if not row:
        raise InvalidCredentialsError("Invalid email/username or password.")

    user = dict(row)
    if not verify_password(user["password_hash"], password):
        raise InvalidCredentialsError("Invalid email/username or password.")

    if not user["is_active"]:
        raise AccountDeactivatedError("This account has been deactivated. Contact an administrator.")

    # Update last login timestamp in UTC
    now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with transaction(db):
        db.execute(
            "UPDATE UserAccounts SET last_login_at = ? WHERE user_id = ?",
            (now_utc, user["user_id"]),
        )
    user["last_login_at"] = now_utc

    # Omit password hash from returned user object
    del user["password_hash"]
    return user


def create_user_account(
    db: sqlite3.Connection,
    *,
    username: str,
    email: str,
    password: str,
    role: str,
    staff_id: Optional[int] = None,
    member_id: Optional[int] = None,
    is_active: int = 1,
) -> Dict[str, Any]:
    """Create a new user account with hashed password and role-specific link."""
    clean_username = username.strip()
    clean_email = email.strip().lower()

    if not USERNAME_REGEX.match(clean_username):
        raise ValidationError(
            "Username must be 3-30 characters and contain only letters, numbers, underscores, hyphens, or dots."
        )

    if not EMAIL_REGEX.match(clean_email):
        raise ValidationError("Invalid email address format.")

    if role not in VALID_ROLES:
        raise ValidationError(f"Role must be one of: {', '.join(VALID_ROLES)}")

    if role in (ROLE_ADMIN, ROLE_STAFF):
        if member_id is not None:
            raise ValidationError(f"{role.title()} accounts cannot be linked to member records.")
        if staff_id is not None:
            staff_row = db.execute(
                "SELECT staff_id FROM Staff WHERE staff_id = ?", (staff_id,)
            ).fetchone()
            if not staff_row:
                raise ValidationError(f"Staff record #{staff_id} does not exist.")
    elif role == ROLE_USER:
        if staff_id is not None:
            raise ValidationError("Member accounts cannot be linked to staff records.")
        if member_id is not None:
            member_row = db.execute(
                "SELECT member_id FROM Members WHERE member_id = ?", (member_id,)
            ).fetchone()
            if not member_row:
                raise ValidationError(f"Member record #{member_id} does not exist.")

    # Check for duplicate username or email
    existing = db.execute(
        """
        SELECT username, email FROM UserAccounts
        WHERE LOWER(username) = ? OR LOWER(email) = ?
        """,
        (clean_username.lower(), clean_email),
    ).fetchone()

    if existing:
        if existing["username"].lower() == clean_username.lower():
            raise UserExistsError(f"Username '{clean_username}' is already taken.")
        else:
            raise UserExistsError(f"Email '{clean_email}' is already registered.")

    p_hash = hash_password(password)
    now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    with transaction(db):
        cursor = db.execute(
            """
            INSERT INTO UserAccounts (
                username, email, password_hash, role, staff_id, member_id,
                is_active, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                clean_username,
                clean_email,
                p_hash,
                role,
                staff_id,
                member_id,
                1 if is_active else 0,
                now_utc,
            ),
        )
        user_id = cursor.lastrowid

    return {
        "user_id": user_id,
        "username": clean_username,
        "email": clean_email,
        "role": role,
        "staff_id": staff_id,
        "member_id": member_id,
        "is_active": 1 if is_active else 0,
        "created_at": now_utc,
        "last_login_at": None,
    }


def get_user_by_id(db: sqlite3.Connection, user_id: int) -> Optional[Dict[str, Any]]:
    """Retrieve user dictionary by ID (omits password hash)."""
    row = db.execute(
        """
        SELECT u.user_id, u.username, u.email, u.role, u.staff_id, u.member_id,
               u.is_active, u.created_at, u.last_login_at,
               CASE 
                   WHEN u.staff_id IS NOT NULL THEN s.first_name || ' ' || s.last_name
                   WHEN u.member_id IS NOT NULL THEN m.first_name || ' ' || m.last_name
                   ELSE NULL
               END as full_name
        FROM UserAccounts u
        LEFT JOIN Staff s ON s.staff_id = u.staff_id
        LEFT JOIN Members m ON m.member_id = u.member_id
        WHERE u.user_id = ?
        """,
        (user_id,),
    ).fetchone()
    return dict(row) if row else None


def list_users(
    db: sqlite3.Connection, limit: int = 50, offset: int = 0
) -> List[Dict[str, Any]]:
    """List users for admin management view with linked full name."""
    rows = db.execute(
        """
        SELECT u.user_id, u.username, u.email, u.role, u.staff_id, u.member_id,
               u.is_active, u.created_at, u.last_login_at,
               CASE 
                   WHEN u.staff_id IS NOT NULL THEN s.first_name || ' ' || s.last_name
                   WHEN u.member_id IS NOT NULL THEN m.first_name || ' ' || m.last_name
                   ELSE NULL
               END as full_name
        FROM UserAccounts u
        LEFT JOIN Staff s ON s.staff_id = u.staff_id
        LEFT JOIN Members m ON m.member_id = u.member_id
        ORDER BY u.role, u.username
        LIMIT ? OFFSET ?
        """,
        (limit, offset),
    ).fetchall()
    return [dict(r) for r in rows]


def set_user_active_status(
    db: sqlite3.Connection, user_id: int, is_active: bool
) -> None:
    """Activate or deactivate a user account."""
    with transaction(db):
        db.execute(
            "UPDATE UserAccounts SET is_active = ? WHERE user_id = ?",
            (1 if is_active else 0, user_id),
        )


def update_user_password(
    db: sqlite3.Connection, user_id: int, new_password: str
) -> None:
    """Update a user's password."""
    p_hash = hash_password(new_password)
    with transaction(db):
        db.execute(
            "UPDATE UserAccounts SET password_hash = ? WHERE user_id = ?",
            (p_hash, user_id),
        )
