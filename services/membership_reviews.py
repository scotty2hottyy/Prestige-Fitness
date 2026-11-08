"""Manager-reviewed subscription changes (Issue #19).

Storage service using the existing ten-table schema. A manager's staff_id
is required and checked, not inferred from an authenticated web session.
A future UI must still enforce simulated login/role-selection permissions.
"""
from datetime import datetime, timedelta, timezone

from database.connection import transaction
from services.billing import BillingRuleError, _period_is_valid
from services.family_roster import _current_or_future_capacity
from services.membership_requests import (
    MembershipRequestError, get_membership_request, _timestamp,
)
from services.subscriptions import _date, _id, get_subscription


class ReviewRuleError(MembershipRequestError):
    """Review or scheduled-plan application is invalid."""


def _manager(db, staff_id):
    if type(staff_id) is not int or staff_id < 1:
        raise ReviewRuleError("reviewed_by_staff_id must be a positive integer")
    staff = db.execute(
        "SELECT role,employment_status FROM Staff WHERE staff_id=?", (staff_id,)
    ).fetchone()
    if staff is None or staff["role"] != "manager" or staff["employment_status"] != "active":
        raise ReviewRuleError("Only an active manager can review change requests")


def _plan_and_capacity(db, sub, plan_id, effective_date):
    plan = db.execute(
        "SELECT * FROM MembershipPlans WHERE plan_id=?", (plan_id,)
    ).fetchone()
    if plan is None or plan["is_available"] != 1:
        raise ReviewRuleError("Requested plan is no longer available")
    try:
        _current_or_future_capacity(
            db, sub["subscription_id"], plan["max_members"], effective_date
        )
    except ValueError as exc:
        raise ReviewRuleError("Destination plan lacks seats for existing roster") from exc
    return plan


def review_membership_request(
    db, request_id, *, reviewed_by_staff_id, decision, reviewed_at,
):
    """Approve/reject exactly one pending request, atomically.

    Rejection writes only request review fields. Approved plan changes are
    scheduled for the explicitly stored next_billing_date. The current plan,
    agreed price, history and commission remain unchanged until activation.
    Approved cancellation turns off renewal, preserving paid-through access.
    """
    request_id = _id(request_id, "request_id")
    try:
        reviewed_at = _timestamp(reviewed_at, "reviewed_at")
    except MembershipRequestError as exc:
        raise ReviewRuleError(str(exc)) from exc
    if decision not in ("approved", "rejected"):
        raise ReviewRuleError("decision must be approved or rejected")
    with transaction(db):
        _manager(db, reviewed_by_staff_id)
        request = get_membership_request(db, request_id)
        if request["request_status"] != "pending":
            raise ReviewRuleError("Request was already reviewed")
        if reviewed_at < request["submitted_at"]:
            raise ReviewRuleError("Review cannot precede submission")
        sub = get_subscription(db, request["subscription_id"])
        if request["requested_by_member_id"] != sub["primary_member_id"]:
            raise ReviewRuleError("Only primary-holder requests may be reviewed")
        if sub["subscription_status"] in ("canceled", "expired"):
            raise ReviewRuleError("Subscription is already terminal")

        effective_date = None
        if decision == "approved":
            if request["request_type"] == "cancellation":
                if sub["pending_plan_id"] is not None:
                    raise ReviewRuleError("An existing scheduled plan change conflicts")
                if not sub["auto_renew"]:
                    raise ReviewRuleError("Renewal was already disabled")
                # Cancellation of future renewals is not immediate cancellation
                # of the subscription or its earned/uned commission.
                db.execute(
                    "UPDATE Subscriptions SET auto_renew=0 WHERE subscription_id=?",
                    (sub["subscription_id"],),
                )
                effective_date = reviewed_at[:10]
            else:
                if not sub["auto_renew"]:
                    raise ReviewRuleError("Cannot schedule a new plan without renewal")
                if sub["pending_plan_id"] is not None:
                    raise ReviewRuleError("Another plan change is already scheduled")
                if sub["next_billing_date"] is None:
                    raise ReviewRuleError("Next billing date must be established before approval")
                effective_date = _date(
                    sub["next_billing_date"], "next_billing_date"
                ).isoformat()
                if effective_date <= reviewed_at[:10]:
                    raise ReviewRuleError("Next billing date must follow review date")
                if sub["end_date"] and effective_date > sub["end_date"]:
                    raise ReviewRuleError("Plan change cannot follow subscription end")
                if request["requested_plan_id"] == sub["plan_id"]:
                    raise ReviewRuleError("Requested plan is already current")
                _plan_and_capacity(
                    db, sub, request["requested_plan_id"], effective_date
                )
                db.execute(
                    "UPDATE Subscriptions SET pending_plan_id=?,"
                    "pending_plan_effective_date=? WHERE subscription_id=?",
                    (request["requested_plan_id"], effective_date,
                     sub["subscription_id"]),
                )
        db.execute(
            "UPDATE MembershipRequests SET request_status=?,"
            "reviewed_by_staff_id=?,reviewed_at=?,effective_date=? "
            "WHERE request_id=? AND request_status='pending'",
            (decision, reviewed_by_staff_id, reviewed_at,
             effective_date, request_id),
        )
    return get_membership_request(db, request_id)


def apply_scheduled_plan(
    db, subscription_id, *, effective_date, period_end, issued_date, due_date,
):
    """Atomically switch the plan/price and create its first invoice.

    The effective date MUST equal the approved scheduled billing date. The
    supplied period must be one valid full period. Existing invoice history,
    signup attribution and commission cannot be overwritten.
    """
    subscription_id = _id(subscription_id, "subscription_id")
    start = _date(effective_date, "effective_date")
    end = _date(period_end, "period_end")
    issued = _date(issued_date, "issued_date")
    due = _date(due_date, "due_date")
    if due < issued or issued > end:
        raise ReviewRuleError("Invalid invoice issue/due dates")

    with transaction(db):
        sub = get_subscription(db, subscription_id)
        if sub["pending_plan_id"] is None or sub["pending_plan_effective_date"] is None:
            raise ReviewRuleError("No approved plan change is scheduled")
        if start.isoformat() != sub["pending_plan_effective_date"]:
            raise ReviewRuleError("Must apply on exact scheduled next billing date")
        if sub["next_billing_date"] != start.isoformat():
            raise ReviewRuleError("Scheduled date no longer matches next billing date")
        if sub["subscription_status"] in ("canceled", "expired") or not sub["auto_renew"]:
            raise ReviewRuleError("Subscription cannot renew")
        if sub["end_date"] and end.isoformat() > sub["end_date"]:
            raise ReviewRuleError("New billing period exceeds subscription end")
        try:
            _period_is_valid(start, end, sub["billing_frequency"])
        except BillingRuleError as exc:
            raise ReviewRuleError(str(exc)) from exc
        plan = _plan_and_capacity(db, sub, sub["pending_plan_id"], start.isoformat())
        if db.execute(
            "SELECT 1 FROM Invoices WHERE subscription_id=? "
            "AND billing_period_start<=? AND billing_period_end>=? LIMIT 1",
            (subscription_id, end.isoformat(), start.isoformat()),
        ).fetchone():
            raise ReviewRuleError("New billing period overlaps existing invoice")
        price_column = (
            "monthly_price_cents" if sub["billing_frequency"] == "monthly"
            else "annual_price_cents"
        )
        amount = plan[price_column]
        created_at = datetime.now(timezone.utc).isoformat(
            timespec="seconds"
        ).replace("+00:00", "Z")
        cursor = db.execute(
            "INSERT INTO Invoices (subscription_id,billing_period_start,"
            "billing_period_end,issued_date,due_date,total_cents,created_at) "
            "VALUES (?,?,?,?,?,?,?)",
            (subscription_id, start.isoformat(), end.isoformat(),
             issued.isoformat(), due.isoformat(), amount, created_at),
        )
        db.execute(
            "UPDATE Subscriptions SET plan_id=?,agreed_price_cents=?,"
            "next_billing_date=?,"
            "pending_plan_id=NULL,pending_plan_effective_date=NULL "
            "WHERE subscription_id=?",
            (plan["plan_id"], amount,
             (end + timedelta(days=1)).isoformat(), subscription_id),
        )
        invoice_id = cursor.lastrowid
    return {
        "subscription": get_subscription(db, subscription_id),
        "invoice": dict(db.execute(
            "SELECT * FROM Invoices WHERE invoice_id=?", (invoice_id,)
        ).fetchone()),
    }
