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
               is_active, must_change_password, created_at, last_login_at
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

    # Ensure must_change_password is an integer (0 or 1)
    user["must_change_password"] = int(user.get("must_change_password", 0))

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
    must_change_password: int = 1,
) -> Dict[str, Any]:
    """Create a new user account with hashed password and role-specific link.
    
    By default, new accounts require a password change on first login (must_change_password=1).
    """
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
                is_active, must_change_password, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                clean_username,
                clean_email,
                p_hash,
                role,
                staff_id,
                member_id,
                1 if is_active else 0,
                1 if must_change_password else 0,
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
        "must_change_password": 1 if must_change_password else 0,
        "created_at": now_utc,
        "last_login_at": None,
    }


def get_user_by_id(db: sqlite3.Connection, user_id: int) -> Optional[Dict[str, Any]]:
    """Retrieve user dictionary by ID (omits password hash)."""
    row = db.execute(
        """
        SELECT u.user_id, u.username, u.email, u.role, u.staff_id, u.member_id,
               u.is_active, u.must_change_password, u.created_at, u.last_login_at,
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
    if not row:
        return None
    user = dict(row)
    user["must_change_password"] = int(user.get("must_change_password", 0))
    return user


def list_users(
    db: sqlite3.Connection, limit: int = 50, offset: int = 0
) -> List[Dict[str, Any]]:
    """List users for admin management view with linked full name."""
    rows = db.execute(
        """
        SELECT u.user_id, u.username, u.email, u.role, u.staff_id, u.member_id,
               u.is_active, u.must_change_password, u.created_at, u.last_login_at,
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
    result = []
    for r in rows:
        d = dict(r)
        d["must_change_password"] = int(d.get("must_change_password", 0))
        result.append(d)
    return result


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
    db: sqlite3.Connection,
    user_id: int,
    new_password: str,
    must_change_password: Optional[int] = None,
) -> None:
    """Update a user's password, optionally updating must_change_password flag."""
    p_hash = hash_password(new_password)
    with transaction(db):
        if must_change_password is not None:
            db.execute(
                "UPDATE UserAccounts SET password_hash = ?, must_change_password = ? WHERE user_id = ?",
                (p_hash, 1 if must_change_password else 0, user_id),
            )
        else:
            db.execute(
                "UPDATE UserAccounts SET password_hash = ? WHERE user_id = ?",
                (p_hash, user_id),
            )


def reset_user_temporary_password(
    db: sqlite3.Connection, user_id: int, temporary_password: str
) -> Dict[str, Any]:
    """Reset a user's password to a temporary password, requiring change on next login."""
    if not temporary_password:
        raise ValidationError("Temporary password is required.")
    if len(temporary_password) < 8:
        raise ValidationError("Temporary password must be at least 8 characters long.")

    user = get_user_by_id(db, user_id)
    if not user:
        raise ValidationError(f"User #{user_id} not found.")

    p_hash = hash_password(temporary_password)
    with transaction(db):
        db.execute(
            """
            UPDATE UserAccounts
            SET password_hash = ?, must_change_password = 1
            WHERE user_id = ?
            """,
            (p_hash, user_id),
        )

    updated = get_user_by_id(db, user_id)
    return updated or user


def change_user_password(
    db: sqlite3.Connection,
    user_id: int,
    current_password: str,
    new_password: str,
    confirm_password: str,
) -> None:
    """Change a user's password, validating credentials and password difference.
    
    Enforces:
    - Current password matches stored hash.
    - New password matches confirm_password.
    - New password has minimum length of 8 characters.
    - New password is different from the temporary/current password.
    - Clears must_change_password flag (sets to 0).
    """
    if not current_password:
        raise ValidationError("Current/temporary password is required.")
    if not new_password:
        raise ValidationError("New password is required.")
    if new_password != confirm_password:
        raise ValidationError("New passwords do not match.")
    if len(new_password) < 8:
        raise ValidationError("New password must be at least 8 characters long.")

    row = db.execute(
        "SELECT password_hash FROM UserAccounts WHERE user_id = ?",
        (user_id,),
    ).fetchone()
    if not row:
        raise ValidationError(f"User #{user_id} not found.")

    stored_hash = row["password_hash"]
    if not verify_password(stored_hash, current_password):
        raise InvalidCredentialsError("Current password is incorrect.")

    if verify_password(stored_hash, new_password):
        raise ValidationError("New password must be different from the temporary password.")

    new_hash = hash_password(new_password)
    with transaction(db):
        db.execute(
            """
            UPDATE UserAccounts
            SET password_hash = ?, must_change_password = 0
            WHERE user_id = ?
            """,
            (new_hash, user_id),
        )
