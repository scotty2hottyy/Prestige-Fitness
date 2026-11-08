"""Attendance and check-in eligibility (Issue #20).

A check-in requires explicit paid-through coverage. The unresolved initial
unpaid-signup admission rule is NOT presumed to grant access. This service
does not calculate paid_through_date or change subscription status.
"""
from datetime import datetime, timedelta

from database.connection import transaction


class AttendanceRuleError(ValueError):
    pass


class AttendanceNotFoundError(LookupError):
    pass


def _id(value, name):
    if type(value) is not int or value <= 0:
        raise AttendanceRuleError(f"{name} must be a positive integer")
    return value


def _timestamp(value, name):
    if type(value) is not str:
        raise AttendanceRuleError(f"{name} must be canonical UTC YYYY-MM-DDTHH:MM:SSZ")
    try:
        parsed = datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError as exc:
        raise AttendanceRuleError(
            f"{name} must be canonical UTC YYYY-MM-DDTHH:MM:SSZ"
        ) from exc
    if parsed.strftime("%Y-%m-%dT%H:%M:%SZ") != value:
        raise AttendanceRuleError(f"{name} must be canonical UTC YYYY-MM-DDTHH:MM:SSZ")
    return parsed


def _active_staff(db, staff_id):
    staff_id = _id(staff_id, "recorded_by_staff_id")
    row = db.execute(
        "SELECT employment_status FROM Staff WHERE staff_id=?", (staff_id,)
    ).fetchone()
    if row is None or row["employment_status"] != "active":
        raise AttendanceRuleError("Recording employee must be active")
    return staff_id


def _eligible_subscription(db, member_id, day):
    member = db.execute(
        "SELECT profile_status FROM Members WHERE member_id=?", (member_id,)
    ).fetchone()
    if member is None or member["profile_status"] != "active":
        raise AttendanceRuleError("Member profile must be active")
    day_text = day.isoformat()
    rows = db.execute(
        "SELECT DISTINCT s.* FROM Subscriptions s "
        "JOIN SubscriptionMembers sm ON sm.subscription_id=s.subscription_id "
        "WHERE sm.member_id=? AND sm.joined_date<=? "
        "AND (sm.left_date IS NULL OR sm.left_date>=?) "
        "AND s.start_date<=? AND (s.end_date IS NULL OR s.end_date>=?)",
        (member_id, day_text, day_text, day_text, day_text),
    ).fetchall()
    eligible = []
    for sub in rows:
        if sub["subscription_status"] != "active":
            continue
        if sub["paid_through_date"] is None or sub["paid_through_date"] < day_text:
            continue
        # The grace period is seven complete calendar days after due_date.
        # Any remaining positive invoice debt blocks from due_date+8 onward.
        invoices = db.execute(
            "SELECT i.invoice_id,i.total_cents,i.due_date,"
            "COALESCE(SUM(CASE WHEN p.payment_result='success' "
            "THEN p.amount_cents ELSE 0 END),0) AS paid_cents "
            "FROM Invoices i LEFT JOIN Payments p ON p.invoice_id=i.invoice_id "
            "WHERE i.subscription_id=? AND i.is_voided=0 "
            "GROUP BY i.invoice_id",
            (sub["subscription_id"],),
        ).fetchall()
        if any(
            invoice["total_cents"] > invoice["paid_cents"]
            and day > (
                datetime.strptime(invoice["due_date"], "%Y-%m-%d").date()
                + timedelta(days=7)
            )
            for invoice in invoices
        ):
            continue
        eligible.append(sub["subscription_id"])
    if not eligible:
        raise AttendanceRuleError(
            "No active, roster-valid, paid-through subscription without past-grace debt"
        )
    if len(eligible) != 1:
        raise AttendanceRuleError("Ambiguous simultaneous subscription eligibility")
    return eligible[0]


def checkin_eligibility(db, member_id, *, on_date):
    """Read-only eligibility evaluation, with no staff override."""
    member_id = _id(member_id, "member_id")
    day = _timestamp(on_date + "T00:00:00Z", "on_date") if (
        type(on_date) is str and len(on_date) == 10
    ) else None
    if day is None or day.strftime("%Y-%m-%d") != on_date:
        raise AttendanceRuleError("on_date must be YYYY-MM-DD")
    return {
        "member_id": member_id,
        "subscription_id": _eligible_subscription(db, member_id, day.date()),
        "on_date": on_date,
        "eligible": True,
    }


def get_checkin(db, checkin_id):
    checkin_id = _id(checkin_id, "checkin_id")
    row = db.execute(
        "SELECT * FROM CheckIns WHERE checkin_id=?", (checkin_id,),
    ).fetchone()
    if row is None:
        raise AttendanceNotFoundError(f"Check-in {checkin_id} not found")
    return dict(row)


def record_checkin(db, member_id, *, recorded_by_staff_id, checkin_at):
    """Record exactly one open visit after all eligibility checks pass."""
    member_id = _id(member_id, "member_id")
    staff_id = _id(recorded_by_staff_id, "recorded_by_staff_id")
    moment = _timestamp(checkin_at, "checkin_at")
    with transaction(db):
        _active_staff(db, staff_id)
        _eligible_subscription(db, member_id, moment.date())
        existing = db.execute(
            "SELECT 1 FROM CheckIns WHERE member_id=? AND checkout_at IS NULL",
            (member_id,),
        ).fetchone()
        if existing:
            raise AttendanceRuleError("Member already has an open visit")
        cursor = db.execute(
            "INSERT INTO CheckIns(member_id,recorded_by_staff_id,checkin_at) "
            "VALUES (?,?,?)",
            (member_id, staff_id, checkin_at),
        )
        checkin_id = cursor.lastrowid
    return get_checkin(db, checkin_id)


def record_checkout(db, checkin_id, *, checkout_at, recorded_by_staff_id):
    """Close a prior open visit; never rewrite checkin time or employee."""
    checkin_id = _id(checkin_id, "checkin_id")
    staff_id = _id(recorded_by_staff_id, "recorded_by_staff_id")
    finished = _timestamp(checkout_at, "checkout_at")
    with transaction(db):
        _active_staff(db, staff_id)
        visit = get_checkin(db, checkin_id)
        if visit["checkout_at"] is not None:
            raise AttendanceRuleError("Visit is already checked out")
        started = _timestamp(visit["checkin_at"], "checkin_at")
        if finished < started:
            raise AttendanceRuleError("Checkout cannot precede check-in")
        db.execute(
            "UPDATE CheckIns SET checkout_at=? "
            "WHERE checkin_id=? AND checkout_at IS NULL",
            (checkout_at, checkin_id),
        )
    return get_checkin(db, checkin_id)


def attendance_history(db, member_id):
    """Read-only ordered visit history, including an open visit."""
    member_id = _id(member_id, "member_id")
    if db.execute(
        "SELECT 1 FROM Members WHERE member_id=?", (member_id,),
    ).fetchone() is None:
        raise AttendanceRuleError("Member not found")
    return [
        dict(row) for row in db.execute(
            "SELECT * FROM CheckIns WHERE member_id=? "
            "ORDER BY checkin_at,checkin_id",
            (member_id,),
        ).fetchall()
    ]
