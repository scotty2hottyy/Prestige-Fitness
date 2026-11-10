"""Member profile operations for Prestige Fitness (Issue #12).

These are storage-layer operations, not authenticated web endpoints.
Calling routes must enforce the approved staff/member permissions.
Member deletion is intentionally not supported; deactivate preserves history.
"""

from datetime import date, datetime, timezone
import sqlite3

from database.connection import transaction


class MemberNotFoundError(LookupError):
    """The requested member ID does not exist."""


class DuplicateMemberEmailError(ValueError):
    """A different member already uses this email."""


CONTACT_FIELDS = frozenset({
    "email", "phone", "street_address", "city", "state", "postal_code",
    "emergency_contact_name", "emergency_contact_phone",
})
EDITABLE_FIELDS = CONTACT_FIELDS | {"first_name", "last_name", "date_of_birth"}
OPTIONAL_FIELDS = CONTACT_FIELDS - {"email"}
REQUIRED_FIELDS = frozenset({"first_name", "last_name", "date_of_birth", "email"})
COLUMNS = (
    "member_id", "first_name", "last_name", "date_of_birth", "email",
    "phone", "street_address", "city", "state", "postal_code",
    "emergency_contact_name", "emergency_contact_phone",
    "registered_at", "profile_status",
)


def _member_id(member_id):
    if type(member_id) is not int or member_id < 1:
        raise ValueError("member_id must be a positive integer")
    return member_id


def _clean_fields(values, *, creating=False):
    if not isinstance(values, dict):
        raise TypeError("Member fields must be supplied as a dictionary")
    unknown = set(values) - EDITABLE_FIELDS
    if unknown:
        raise ValueError(f"Fields cannot be edited through member profile service: {sorted(unknown)}")
    if creating and not REQUIRED_FIELDS <= set(values):
        raise ValueError(f"Missing required member fields: {sorted(REQUIRED_FIELDS - set(values))}")
    if not values:
        raise ValueError("At least one editable member field is required")

    cleaned = {}
    for key, value in values.items():
        if value is not None and not isinstance(value, str):
            raise ValueError(f"{key} must be text or null")
        if key in REQUIRED_FIELDS:
            if value is None or not value.strip():
                raise ValueError(f"{key} cannot be empty")
            value = value.strip()
        elif value is not None:
            value = value.strip() or None

        if key == "email":
            value = value.lower()
            if any(char.isspace() for char in value) or value.count("@") != 1:
                raise ValueError("Email must contain one @ and no whitespace")
            local, domain = value.split("@")
            if not local or not domain or "." not in domain or domain.startswith(".") or domain.endswith("."):
                raise ValueError("Email must have a valid local name and domain")
        if key == "date_of_birth":
            try:
                parsed = date.fromisoformat(value)
            except ValueError as exc:
                raise ValueError("date_of_birth must be a real YYYY-MM-DD date") from exc
            if parsed.isoformat() != value:
                raise ValueError("date_of_birth must be YYYY-MM-DD")
            if parsed > datetime.now(timezone.utc).date():
                raise ValueError("date_of_birth cannot be in the future")
        cleaned[key] = value
    return cleaned


def _get_row(db, member_id):
    row = db.execute(
        f"SELECT {', '.join(COLUMNS)} FROM Members WHERE member_id=?",
        (_member_id(member_id),),
    ).fetchone()
    if row is None:
        raise MemberNotFoundError(f"Member {member_id} does not exist")
    return dict(row)


def get_member(db, member_id):
    """Retrieve active or inactive member by ID; raises if missing."""
    return _get_row(db, member_id)


def _build_member_search_where(query="", include_inactive=False):
    """Build WHERE clause and parameter list for member search."""
    clauses = []
    params = []
    if not include_inactive:
        clauses.append("profile_status='active'")
    normalized = query.strip()
    if normalized:
        # SQL LIKE wildcards are escaped so % and _ match literal text.
        escaped = normalized.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        pattern = f"%{escaped}%"
        clauses.append(
            "(first_name LIKE ? ESCAPE '\\' COLLATE NOCASE OR "
            "last_name LIKE ? ESCAPE '\\' COLLATE NOCASE OR "
            "email LIKE ? ESCAPE '\\' COLLATE NOCASE OR "
            "(CAST(member_id AS TEXT)=?))"
        )
        params.extend((pattern, pattern, pattern, normalized))
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    return where, params


def count_members(db, query="", *, include_inactive=False) -> int:
    """Count total matching members for pagination."""
    if not isinstance(query, str):
        raise ValueError("Search query must be text")
    if type(include_inactive) is not bool:
        raise ValueError("include_inactive must be boolean")
    where, params = _build_member_search_where(query, include_inactive)
    row = db.execute(f"SELECT COUNT(*) FROM Members {where}", params).fetchone()
    return row[0] if row else 0


def search_members(db, query="", *, include_inactive=False, limit=100, offset=0):
    """Find members by name, email, or exact ID (no full-table SQL injection).

    Empty query lists members, ordered by ID. Search is case-insensitive.
    Supports deterministic pagination with limit and offset.
    """
    if not isinstance(query, str):
        raise ValueError("Search query must be text")
    if type(limit) is not int or not 1 <= limit <= 500:
        raise ValueError("limit must be between 1 and 500")
    if type(offset) is not int or offset < 0:
        raise ValueError("offset must be a non-negative integer")
    if type(include_inactive) is not bool:
        raise ValueError("include_inactive must be boolean")
    where, params = _build_member_search_where(query, include_inactive)
    rows = db.execute(
        f"SELECT {', '.join(COLUMNS)} FROM Members {where} ORDER BY member_id LIMIT ? OFFSET ?",
        (*params, limit, offset),
    ).fetchall()
    return [dict(row) for row in rows]


def _check_email_available(db, email, except_member_id=None):
    row = db.execute(
        "SELECT member_id FROM Members WHERE email=? COLLATE NOCASE", (email,)
    ).fetchone()
    if row is not None and row["member_id"] != except_member_id:
        raise DuplicateMemberEmailError("Email already belongs to a member")


def create_member(db, *, first_name, last_name, date_of_birth, email, **contact):
    """Create an active member record and return its ID. No subscriptions created."""
    values = _clean_fields({
        "first_name": first_name, "last_name": last_name,
        "date_of_birth": date_of_birth, "email": email, **contact,
    }, creating=True)
    columns = list(values)
    registered_at = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    with transaction(db):
        _check_email_available(db, values["email"])
        try:
            cursor = db.execute(
                f"INSERT INTO Members ({', '.join(columns)}, registered_at, profile_status) "
                f"VALUES ({', '.join('?' for _ in columns)}, ?, 'active')",
                (*[values[key] for key in columns], registered_at),
            )
        except sqlite3.IntegrityError as exc:
            # A race or older non-normalized email can still violate UNIQUE.
            if "Members.email" in str(exc):
                raise DuplicateMemberEmailError("Email already belongs to a member") from exc
            raise
        member_id = cursor.lastrowid
    return member_id


def update_member(db, member_id, **changes):
    """Update approved member fields only; return the updated member dict."""
    _member_id(member_id)
    values = _clean_fields(changes)
    with transaction(db):
        _get_row(db, member_id)
        if "email" in values:
            _check_email_available(db, values["email"], member_id)
        columns = list(values)
        try:
            db.execute(
                "UPDATE Members SET "
                + ", ".join(f"{col}=?" for col in columns)
                + " WHERE member_id=?",
                (*[values[col] for col in columns], member_id),
            )
        except sqlite3.IntegrityError as exc:
            if "Members.email" in str(exc):
                raise DuplicateMemberEmailError("Email already belongs to a member") from exc
            raise
        result = _get_row(db, member_id)
    return result


def deactivate_member(db, member_id):
    """Set profile_status to inactive; keep subscriptions/invoices/payments."""
    _member_id(member_id)
    with transaction(db):
        record = _get_row(db, member_id)
        if record["profile_status"] != "inactive":
            db.execute(
                "UPDATE Members SET profile_status='inactive' WHERE member_id=?",
                (member_id,),
            )
        result = _get_row(db, member_id)
    return result
