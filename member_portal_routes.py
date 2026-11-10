"""Member portal routes for gym members (role: user).

Allows members to view only their own membership, subscription, billing,
and attendance records, and edit their own contact information.
Strictly isolates data by the session member_id.
"""

from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import sqlite3

from flask import (
    Blueprint,
    abort,
    current_app,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

from auth_routes import login_required, role_required, get_current_user
from database.connection import connect_database
from services.attendance import attendance_history
from services.billing import invoice_balance
from services.members import MemberNotFoundError, get_member, update_member

portal_bp = Blueprint("portal", __name__, url_prefix="/portal")

PORTAL_NAV = (
    ("/portal", "Overview"),
    ("/portal/profile", "My Profile"),
    ("/portal/subscriptions", "My Subscriptions"),
    ("/portal/billing", "My Billing"),
    ("/portal/attendance", "My Attendance"),
)

EDITABLE_FIELDS = (
    ("phone", "Phone", "tel"),
    ("street_address", "Street address", "text"),
    ("city", "City", "text"),
    ("state", "State", "text"),
    ("postal_code", "Postal code", "text"),
    ("emergency_contact_name", "Emergency contact name", "text"),
    ("emergency_contact_phone", "Emergency contact phone", "tel"),
)


def _get_portal_db():
    db_path_str = current_app.config.get("DATABASE_PATH")
    if not db_path_str:
        abort(503, description="Database not configured.")
    path = Path(db_path_str)
    if not path.is_file():
        abort(503, description="Database file not available.")
    return connect_database(path)


def _get_current_member_id() -> int:
    """Retrieve the member_id for the logged-in user or abort 403."""
    user = get_current_user()
    if not user:
        abort(401)
    member_id = user.get("member_id")
    if not member_id:
        # User is not linked to a member record
        abort(403, description="Your account is not linked to a gym member record.")
    return int(member_id)


@portal_bp.route("")
@portal_bp.route("/")
@login_required
@role_required("user", "admin")
def overview():
    """Member portal overview dashboard."""
    member_id = _get_current_member_id()
    with closing(_get_portal_db()) as db:
        try:
            member = get_member(db, member_id)
        except MemberNotFoundError:
            abort(404, description="Member record not found.")

        # Subscriptions where this member is primary or roster member
        subscriptions = db.execute(
            """
            SELECT s.subscription_id, p.plan_name, p.plan_category, s.subscription_status,
                   s.billing_frequency, s.start_date, s.paid_through_date, s.next_billing_date,
                   (s.primary_member_id = ?) as is_primary
            FROM Subscriptions s
            JOIN MembershipPlans p ON p.plan_id = s.plan_id
            JOIN SubscriptionMembers sm ON sm.subscription_id = s.subscription_id
            WHERE sm.member_id = ? AND sm.left_date IS NULL
            ORDER BY s.subscription_id DESC
            """,
            (member_id, member_id),
        ).fetchall()

        # Invoices for subscriptions where this member is primary
        invoices = db.execute(
            """
            SELECT i.invoice_id, i.billing_period_start, i.billing_period_end,
                   i.due_date, i.total_cents, i.is_voided,
                   COALESCE(SUM(CASE WHEN p.payment_result='success' THEN p.amount_cents ELSE 0 END), 0) as paid_cents
            FROM Invoices i
            JOIN Subscriptions s ON s.subscription_id = i.subscription_id
            LEFT JOIN Payments p ON p.invoice_id = i.invoice_id
            WHERE s.primary_member_id = ?
            GROUP BY i.invoice_id
            ORDER BY i.due_date DESC
            LIMIT 5
            """,
            (member_id,),
        ).fetchall()

        # Recent check-ins
        recent_visits = db.execute(
            """
            SELECT checkin_id, checkin_at, checkout_at
            FROM CheckIns
            WHERE member_id = ?
            ORDER BY checkin_at DESC
            LIMIT 5
            """,
            (member_id,),
        ).fetchall()

    return render_template(
        "portal/overview.html",
        nav=PORTAL_NAV,
        member=member,
        subscriptions=[dict(s) for s in subscriptions],
        invoices=[dict(inv) for inv in invoices],
        recent_visits=[dict(v) for v in recent_visits],
    )


@portal_bp.route("/profile")
@login_required
@role_required("user", "admin")
def profile():
    """Member profile view."""
    member_id = _get_current_member_id()
    with closing(_get_portal_db()) as db:
        try:
            member = get_member(db, member_id)
        except MemberNotFoundError:
            abort(404)

    return render_template(
        "portal/profile.html",
        nav=PORTAL_NAV,
        member=member,
        editable_fields=EDITABLE_FIELDS,
        notice=request.args.get("notice"),
    )


@portal_bp.route("/profile/edit", methods=["GET", "POST"])
@login_required
@role_required("user", "admin")
def profile_edit():
    """Member self-service contact update."""
    member_id = _get_current_member_id()
    error = None

    with closing(_get_portal_db()) as db:
        try:
            member = get_member(db, member_id)
        except MemberNotFoundError:
            abort(404)

        if member["profile_status"] == "inactive":
            abort(403, description="Inactive profiles cannot be updated.")

        if request.method == "POST":
            # Extract only allowed contact fields
            changes = {}
            for field, label, _ in EDITABLE_FIELDS:
                val = request.form.get(field, "").strip()
                if len(val) > 255:
                    error = f"{label} cannot exceed 255 characters."
                    break
                changes[field] = val if val else None

            if not error:
                try:
                    update_member(db, member_id, **changes)
                    return redirect(url_for("portal.profile", notice="Contact information updated successfully."))
                except ValueError as exc:
                    error = str(exc)

    return render_template(
        "portal/profile_edit.html",
        nav=PORTAL_NAV,
        member=member,
        editable_fields=EDITABLE_FIELDS,
        error=error,
    )


@portal_bp.route("/subscriptions")
@login_required
@role_required("user", "admin")
def subscriptions():
    """Member's own subscriptions and family roster."""
    member_id = _get_current_member_id()
    with closing(_get_portal_db()) as db:
        try:
            member = get_member(db, member_id)
        except MemberNotFoundError:
            abort(404)

        # Get all subscriptions for this member
        subs = db.execute(
            """
            SELECT s.subscription_id, p.plan_name, p.plan_category, p.description,
                   s.subscription_status, s.billing_frequency, s.agreed_price_cents,
                   s.start_date, s.end_date, s.paid_through_date, s.next_billing_date,
                   s.auto_renew, (s.primary_member_id = ?) as is_primary
            FROM Subscriptions s
            JOIN MembershipPlans p ON p.plan_id = s.plan_id
            JOIN SubscriptionMembers sm ON sm.subscription_id = s.subscription_id
            WHERE sm.member_id = ? AND sm.left_date IS NULL
            ORDER BY s.subscription_id DESC
            """,
            (member_id, member_id),
        ).fetchall()

        subscriptions_data = []
        for s in subs:
            sub_dict = dict(s)
            # Roster members for this subscription
            roster = db.execute(
                """
                SELECT m.member_id, m.first_name || ' ' || m.last_name as name,
                       sm.family_relationship, sm.joined_date, sm.left_date
                FROM SubscriptionMembers sm
                JOIN Members m ON m.member_id = sm.member_id
                WHERE sm.subscription_id = ?
                ORDER BY sm.joined_date ASC
                """,
                (sub_dict["subscription_id"],),
            ).fetchall()
            sub_dict["roster"] = [dict(r) for r in roster]
            subscriptions_data.append(sub_dict)

    return render_template(
        "portal/subscriptions.html",
        nav=PORTAL_NAV,
        member=member,
        subscriptions=subscriptions_data,
    )


@portal_bp.route("/billing")
@login_required
@role_required("user", "admin")
def billing():
    """Member's billing, invoices, and payments for their subscriptions."""
    member_id = _get_current_member_id()
    with closing(_get_portal_db()) as db:
        try:
            member = get_member(db, member_id)
        except MemberNotFoundError:
            abort(404)

        # Invoices where member is primary account holder
        invoices_raw = db.execute(
            """
            SELECT i.invoice_id, i.subscription_id, p.plan_name,
                   i.billing_period_start, i.billing_period_end, i.issued_date,
                   i.due_date, i.total_cents, i.is_voided
            FROM Invoices i
            JOIN Subscriptions s ON s.subscription_id = i.subscription_id
            JOIN MembershipPlans p ON p.plan_id = s.plan_id
            WHERE s.primary_member_id = ?
            ORDER BY i.due_date DESC
            """,
            (member_id,),
        ).fetchall()

        invoices = []
        total_balance = 0
        today_iso = datetime.now(timezone.utc).date().isoformat()
        for inv in invoices_raw:
            bal_info = invoice_balance(db, inv["invoice_id"], as_of=today_iso)
            item = dict(inv)
            item.update(bal_info)
            invoices.append(item)
            if not item["is_voided"]:
                total_balance += item["balance_cents"]

        # Payments for these invoices
        payments = db.execute(
            """
            SELECT p.payment_id, p.invoice_id, p.payment_at, p.amount_cents,
                   p.payment_method, p.payment_result, p.transaction_reference
            FROM Payments p
            JOIN Invoices i ON i.invoice_id = p.invoice_id
            JOIN Subscriptions s ON s.subscription_id = i.subscription_id
            WHERE s.primary_member_id = ?
            ORDER BY p.payment_at DESC
            LIMIT 50
            """,
            (member_id,),
        ).fetchall()

    return render_template(
        "portal/billing.html",
        nav=PORTAL_NAV,
        member=member,
        invoices=invoices,
        payments=[dict(p) for p in payments],
        total_balance=total_balance,
    )


@portal_bp.route("/attendance")
@login_required
@role_required("user", "admin")
def attendance():
    """Member's visit and attendance records."""
    member_id = _get_current_member_id()
    with closing(_get_portal_db()) as db:
        try:
            member = get_member(db, member_id)
        except MemberNotFoundError:
            abort(404)

        visits = attendance_history(db, member_id)

    return render_template(
        "portal/attendance.html",
        nav=PORTAL_NAV,
        member=member,
        visits=visits,
    )
