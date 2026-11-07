"""Subscription enrollment and lifecycle (Issue #13).

Database service only. Calling UI routes must enforce staff/manager roles.
Billing, payment recording, plan-change requests and eligibility are separate issues.
"""
from datetime import date, datetime, timezone

from database.connection import transaction
from services.commissions import _void_unearned_on_cancellation


class SubscriptionNotFoundError(LookupError):
    pass


class SubscriptionRuleError(ValueError):
    pass


STATUSES = {"pending", "active", "suspended", "canceled", "expired"}
ALLOWED_TRANSITIONS = {
    "pending": {"active", "canceled"},
    "active": {"suspended", "canceled", "expired"},
    "suspended": {"active", "canceled", "expired"},
    "canceled": set(),
    "expired": set(),
}


def _id(value, field):
    if type(value) is not int or value <= 0:
        raise SubscriptionRuleError(f"{field} must be a positive integer")
    return value


def _date(value, field):
    if type(value) is not str:
        raise SubscriptionRuleError(f"{field} must be YYYY-MM-DD")
    try:
        parsed = date.fromisoformat(value)
    except ValueError as exc:
        raise SubscriptionRuleError(f"{field} must be a real YYYY-MM-DD date") from exc
    if parsed.isoformat() != value:
        raise SubscriptionRuleError(f"{field} must be YYYY-MM-DD")
    return parsed


def _row(db, table, key, value):
    record = db.execute(
        f"SELECT * FROM {table} WHERE {key}=?", (value,)
    ).fetchone()
    return dict(record) if record is not None else None


def get_subscription(db, subscription_id):
    subscription_id = _id(subscription_id, "subscription_id")
    result = _row(db, "Subscriptions", "subscription_id", subscription_id)
    if result is None:
        raise SubscriptionNotFoundError(f"Subscription {subscription_id} not found")
    return result


def get_roster(db, subscription_id):
    get_subscription(db, subscription_id)
    return [
        dict(row) for row in db.execute(
            "SELECT * FROM SubscriptionMembers "
            "WHERE subscription_id=? ORDER BY subscription_member_id",
            (subscription_id,),
        ).fetchall()
    ]


def _check_no_overlap(db, member_ids, start, end, *, exclude_subscription_id=None):
    """Reject shared roster coverage for dates with overlapping subscriptions.

    A canceled/expired subscription retains its historical coverage, if dates
    overlap; the end date must be set for time-limited historical enrollment.
    """
    for member_id in member_ids:
        rows = db.execute(
            "SELECT sm.subscription_id, sm.joined_date, sm.left_date, "
            "s.start_date, s.end_date "
            "FROM SubscriptionMembers sm "
            "JOIN Subscriptions s ON s.subscription_id=sm.subscription_id "
            "WHERE sm.member_id=? AND s.subscription_status IN "
            "('pending','active','suspended','canceled','expired')",
            (member_id,),
        ).fetchall()
        for row in rows:
            if row["subscription_id"] == exclude_subscription_id:
                continue
            previous_start = max(_date(row["joined_date"], "joined_date"),
                                 _date(row["start_date"], "start_date"))
            bounds = [value for value in (row["left_date"], row["end_date"])
                      if value is not None]
            previous_end = min((_date(x, "end_date") for x in bounds),
                               default=None)
            if (end is None or previous_start <= end) and (
                previous_end is None or start <= previous_end
            ):
                raise SubscriptionRuleError(
                    f"Member {member_id} already belongs to an overlapping subscription"
                )


def _validate_staff(db, staff_id):
    staff = _row(db, "Staff", "staff_id", _id(staff_id, "signup_staff_id"))
    if staff is None or staff["employment_status"] != "active":
        raise SubscriptionRuleError("Signup employee must be an active staff member")
    return staff


def _validate_member(db, member_id):
    member = _row(db, "Members", "member_id", _id(member_id, "member_id"))
    if member is None or member["profile_status"] != "active":
        raise SubscriptionRuleError(f"Member {member_id} must have an active profile")
    return member


def create_subscription(
    db, *, plan_id, primary_member_id, signup_staff_id,
    start_date, billing_frequency, member_ids=None, end_date=None,
    auto_renew=True,
):
    """Atomic signup: one subscription, its roster and one pending commission.

    An individual plan admits only its primary. Family roster is explicit,
    includes primary, and must fit plan capacity. Price snapshots plan rates.
    """
    plan_id = _id(plan_id, "plan_id")
    primary_member_id = _id(primary_member_id, "primary_member_id")
    signup_staff_id = _id(signup_staff_id, "signup_staff_id")
    start = _date(start_date, "start_date")
    end = _date(end_date, "end_date") if end_date is not None else None
    if end is not None and end < start:
        raise SubscriptionRuleError("end_date cannot precede start_date")
    if billing_frequency not in ("monthly", "annual"):
        raise SubscriptionRuleError("billing_frequency must be monthly or annual")
    if type(auto_renew) is not bool:
        raise SubscriptionRuleError("auto_renew must be boolean")
    if member_ids is None:
        member_ids = [primary_member_id]
    if not isinstance(member_ids, (list, tuple)) or not member_ids:
        raise SubscriptionRuleError("member_ids must be a nonempty list")
    roster = [_id(n, "member_id") for n in member_ids]
    if len(roster) != len(set(roster)):
        raise SubscriptionRuleError("Duplicate members in enrollment roster")
    if primary_member_id not in roster:
        raise SubscriptionRuleError("Primary holder must appear in roster")
    if end is not None and auto_renew:
        raise SubscriptionRuleError("A fixed end_date requires auto_renew=False")

    with transaction(db):
        plan = _row(db, "MembershipPlans", "plan_id", plan_id)
        if plan is None or plan["is_available"] != 1:
            raise SubscriptionRuleError("Plan must exist and be available")
        if len(roster) > plan["max_members"]:
            raise SubscriptionRuleError("Plan member capacity exceeded")
        if plan["plan_category"] == "individual" and len(roster) != 1:
            raise SubscriptionRuleError("Individual plan requires exactly one member")
        _validate_staff(db, signup_staff_id)
        for member_id in roster:
            _validate_member(db, member_id)
        _check_no_overlap(db, roster, start, end)

        price_field = ("monthly_price_cents" if billing_frequency == "monthly"
                       else "annual_price_cents")
        price = plan[price_field]
        created_at = datetime.now(timezone.utc).isoformat(
            timespec="seconds"
        ).replace("+00:00", "Z")
        cursor = db.execute(
            "INSERT INTO Subscriptions "
            "(plan_id,primary_member_id,signup_staff_id,start_date,end_date,"
            "billing_frequency,agreed_price_cents,subscription_status,"
            "auto_renew,created_at) VALUES (?,?,?,?,?,?,?,'pending',?,?)",
            (plan_id, primary_member_id, signup_staff_id, start_date,
             end_date, billing_frequency, price, int(auto_renew), created_at),
        )
        subscription_id = cursor.lastrowid
        for member_id in roster:
            db.execute(
                "INSERT INTO SubscriptionMembers "
                "(subscription_id,member_id,family_relationship,joined_date) "
                "VALUES (?,?,?,?)",
                (subscription_id, member_id,
                 "self" if member_id == primary_member_id else "other", start_date),
            )
        db.execute(
            "INSERT INTO Commissions "
            "(subscription_id,staff_id,amount_cents,commission_status,created_at)"
            " VALUES (?,?,?,'pending',?)",
            (subscription_id, signup_staff_id,
             plan["signup_commission_cents"], created_at),
        )
    return get_subscription(db, subscription_id)


def update_lifecycle(
    db, subscription_id, *, status=None, end_date=None, auto_renew=None,
):
    """Update lifecycle state/termination without changing plan, roster or price.

    status='active' requires a successful recorded payment. Billing services
    will populate paid-through coverage and payment outcomes separately.
    Passing end_date=None means no date change; use a date to set a bound.
    """
    _id(subscription_id, "subscription_id")
    if status is None and end_date is None and auto_renew is None:
        raise SubscriptionRuleError("At least one lifecycle field is required")
    end = _date(end_date, "end_date") if end_date is not None else None
    if auto_renew is not None and type(auto_renew) is not bool:
        raise SubscriptionRuleError("auto_renew must be boolean")

    with transaction(db):
        original = get_subscription(db, subscription_id)
        old_status = original["subscription_status"]
        target_status = status if status is not None else old_status
        if target_status not in STATUSES:
            raise SubscriptionRuleError("Invalid subscription status")
        if target_status != old_status and target_status not in ALLOWED_TRANSITIONS[old_status]:
            raise SubscriptionRuleError(f"Invalid transition: {old_status} -> {target_status}")
        if target_status == "active" and old_status != "active":
            paid = db.execute(
                "SELECT 1 FROM Invoices i JOIN Payments p ON p.invoice_id=i.invoice_id "
                "WHERE i.subscription_id=? AND p.payment_result='success' LIMIT 1",
                (subscription_id,),
            ).fetchone()
            if paid is None:
                raise SubscriptionRuleError("Cannot activate without a successful payment")
        final_end = end if end is not None else (
            _date(original["end_date"], "end_date")
            if original["end_date"] is not None else None
        )
        if final_end is not None and final_end < _date(original["start_date"], "start_date"):
            raise SubscriptionRuleError("end_date cannot precede start_date")
        final_renew = (int(auto_renew) if auto_renew is not None
                       else original["auto_renew"])
        if target_status in ("canceled", "expired") and final_renew:
            raise SubscriptionRuleError("Canceled/expired subscriptions cannot auto-renew")
        if final_end is not None and final_renew:
            raise SubscriptionRuleError("A fixed end_date requires auto_renew=False")
        db.execute(
            "UPDATE Subscriptions SET subscription_status=?,end_date=?,auto_renew=? "
            "WHERE subscription_id=?",
            (target_status, final_end.isoformat() if final_end else None,
             final_renew, subscription_id),
        )
        if target_status == "canceled" and old_status != "canceled":
            _void_unearned_on_cancellation(db, subscription_id)
    return get_subscription(db, subscription_id)
