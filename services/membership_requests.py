"""Primary-holder membership change requests (Issue #18).

Storage operations only. Submitting a request NEVER applies plan changes,
cancels coverage or approves anything. Staff review belongs to Issue #19.
"""
from datetime import datetime

from database.connection import transaction
from services.subscriptions import _date, _id, get_subscription


class MembershipRequestError(ValueError):
    """Request violates primary-holder, plan, or conflict rules."""


class MembershipRequestNotFoundError(LookupError):
    pass


REQUEST_TYPES = frozenset({"upgrade", "downgrade", "cancellation"})


def _timestamp(value, name):
    if type(value) is not str:
        raise MembershipRequestError(f"{name} must be UTC YYYY-MM-DDTHH:MM:SSZ")
    try:
        parsed = datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError as exc:
        raise MembershipRequestError(
            f"{name} must be UTC YYYY-MM-DDTHH:MM:SSZ"
        ) from exc
    if parsed.strftime("%Y-%m-%dT%H:%M:%SZ") != value:
        raise MembershipRequestError(f"{name} must be canonical UTC")
    return value


def get_membership_request(db, request_id):
    """Read a request in any status without mutating it."""
    request_id = _id(request_id, "request_id")
    row = db.execute(
        "SELECT * FROM MembershipRequests WHERE request_id=?", (request_id,),
    ).fetchone()
    if row is None:
        raise MembershipRequestNotFoundError(f"Request {request_id} not found")
    return dict(row)


def list_membership_requests(db, subscription_id):
    """List pending and reviewed requests in submission order."""
    subscription_id = _id(subscription_id, "subscription_id")
    get_subscription(db, subscription_id)
    return [
        dict(row) for row in db.execute(
            "SELECT * FROM MembershipRequests WHERE subscription_id=? "
            "ORDER BY submitted_at,request_id",
            (subscription_id,),
        ).fetchall()
    ]


def submit_membership_request(
    db, subscription_id, *, requested_by_member_id, request_type,
    submitted_at, requested_plan_id=None, reason=None,
):
    """Store a pending request only when made by its primary holder.

    Rejects any existing pending request on this subscription; approved and
    rejected historical requests are preserved and do not block future ones.
    """
    subscription_id = _id(subscription_id, "subscription_id")
    member_id = _id(requested_by_member_id, "requested_by_member_id")
    submitted_at = _timestamp(submitted_at, "submitted_at")
    if type(request_type) is not str or request_type not in REQUEST_TYPES:
        raise MembershipRequestError("Invalid request_type")
    if reason is not None:
        if type(reason) is not str:
            raise MembershipRequestError("reason must be text or None")
        reason = reason.strip() or None
        if reason is not None and len(reason) > 1000:
            raise MembershipRequestError("reason exceeds 1000 characters")
    if request_type == "cancellation":
        if requested_plan_id is not None:
            raise MembershipRequestError("Cancellation must not specify a plan")
    else:
        requested_plan_id = _id(requested_plan_id, "requested_plan_id")

    with transaction(db):
        sub = get_subscription(db, subscription_id)
        if sub["primary_member_id"] != member_id:
            raise MembershipRequestError(
                "Only the primary account holder can request changes"
            )
        if sub["subscription_status"] in ("canceled", "expired"):
            raise MembershipRequestError("Cannot request changes to a terminal subscription")
        if db.execute(
            "SELECT 1 FROM MembershipRequests WHERE subscription_id=? "
            "AND request_status='pending' LIMIT 1", (subscription_id,),
        ).fetchone():
            raise MembershipRequestError("A membership change request is already pending")
        if sub["pending_plan_id"] is not None:
            raise MembershipRequestError("A previously approved plan change is scheduled")
        if request_type == "cancellation":
            if not sub["auto_renew"]:
                raise MembershipRequestError("Automatic renewal is already disabled")
        else:
            current_plan_id = sub["plan_id"]
            if requested_plan_id == current_plan_id:
                raise MembershipRequestError("Requested plan is already current")
            requested = db.execute(
                "SELECT * FROM MembershipPlans WHERE plan_id=?",
                (requested_plan_id,),
            ).fetchone()
            if requested is None or not requested["is_available"]:
                raise MembershipRequestError("Requested plan is unavailable")
            current = db.execute(
                "SELECT * FROM MembershipPlans WHERE plan_id=?",
                (current_plan_id,),
            ).fetchone()
            price_column = (
                "monthly_price_cents" if sub["billing_frequency"] == "monthly"
                else "annual_price_cents"
            )
            previous_price = current[price_column]
            requested_price = requested[price_column]
            if request_type == "upgrade" and requested_price <= previous_price:
                raise MembershipRequestError("Upgrade requires a higher-priced plan")
            if request_type == "downgrade" and requested_price >= previous_price:
                raise MembershipRequestError("Downgrade requires a lower-priced plan")

        cursor = db.execute(
            "INSERT INTO MembershipRequests "
            "(subscription_id,requested_by_member_id,request_type,"
            "requested_plan_id,reason,request_status,submitted_at) "
            "VALUES (?,?,?,?,?,'pending',?)",
            (subscription_id, member_id, request_type,
             requested_plan_id, reason, submitted_at),
        )
        request_id = cursor.lastrowid
    return get_membership_request(db, request_id)
