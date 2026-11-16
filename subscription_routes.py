"""Staff subscription and family management interface (Issue #23).

Allows staff and admin users to create subscriptions, manage family rosters,
and update subscription lifecycle statuses and settings.
Protected by authentication and role-based access control.
"""
from contextlib import closing
from datetime import datetime, timezone
import hmac
from pathlib import Path
import secrets
import sqlite3

from flask import abort, redirect, render_template, request, session, url_for

from auth_routes import get_current_user, login_required, role_required
from database.connection import connect_database
from services.family_roster import (
    RELATIONSHIPS,
    add_family_member,
    remove_family_member,
)
from services.members import MemberNotFoundError, get_member
from services.subscriptions import (
    ALLOWED_TRANSITIONS,
    STATUSES,
    SubscriptionNotFoundError,
    SubscriptionRuleError,
    create_subscription,
    get_subscription,
    update_lifecycle,
)


def _token():
    if "_csrf_token" in session:
        return session["_csrf_token"]
    if "_subscription_csrf" not in session:
        session["_subscription_csrf"] = secrets.token_hex(32)
    return session["_subscription_csrf"]


def _validate_token():
    supplied = request.form.get("csrf_token", "")
    token = _token()
    valid = bool(supplied and hmac.compare_digest(token, supplied))
    if not valid and "_csrf_token" in session:
        valid = bool(supplied and hmac.compare_digest(session["_csrf_token"], supplied))
    if not valid and "_member_csrf" in session:
        valid = bool(supplied and hmac.compare_digest(session["_member_csrf"], supplied))
    if not valid:
        abort(400, description="Form expired or invalid; reload the page and retry.")


def _get_subscription_detail_data(db, subscription_id: int):
    """Retrieve all data required for the subscription and family management page."""
    sub = db.execute(
        """
        SELECT s.*,
               m.first_name AS primary_first_name,
               m.last_name AS primary_last_name,
               m.email AS primary_email,
               m.profile_status AS primary_profile_status,
               m.phone AS primary_phone,
               st.first_name AS staff_first_name,
               st.last_name AS staff_last_name,
               st.role AS staff_role,
               st.email AS staff_email,
               p.plan_name,
               p.plan_category,
               p.max_members,
               p.monthly_price_cents,
               p.annual_price_cents,
               p.signup_commission_cents,
               p.description AS plan_description
        FROM Subscriptions s
        JOIN Members m ON m.member_id = s.primary_member_id
        JOIN Staff st ON st.staff_id = s.signup_staff_id
        JOIN MembershipPlans p ON p.plan_id = s.plan_id
        WHERE s.subscription_id = ?
        """,
        (subscription_id,),
    ).fetchone()
    if sub is None:
        raise SubscriptionNotFoundError(f"Subscription {subscription_id} not found")
    sub = dict(sub)

    # Roster members
    roster = [
        dict(row)
        for row in db.execute(
            """
            SELECT sm.subscription_member_id,
                   sm.subscription_id,
                   sm.member_id,
                   sm.family_relationship,
                   sm.joined_date,
                   sm.left_date,
                   m.first_name,
                   m.last_name,
                   m.email,
                   m.profile_status
            FROM SubscriptionMembers sm
            JOIN Members m ON m.member_id = sm.member_id
            WHERE sm.subscription_id = ?
            ORDER BY sm.subscription_member_id ASC
            """,
            (subscription_id,),
        ).fetchall()
    ]

    active_roster = [r for r in roster if r["left_date"] is None]
    active_member_ids = {r["member_id"] for r in active_roster}

    # Commission info for signup staff
    commission = db.execute(
        """
        SELECT commission_id, staff_id, amount_cents, commission_status,
               created_at, earned_at, paid_at
        FROM Commissions
        WHERE subscription_id = ?
        """,
        (subscription_id,),
    ).fetchone()
    if commission:
        commission = dict(commission)

    # Available active members for roster additions
    available_members = [
        dict(row)
        for row in db.execute(
            """
            SELECT member_id, first_name, last_name, email
            FROM Members
            WHERE profile_status = 'active'
            ORDER BY last_name, first_name
            """
        ).fetchall()
        if row["member_id"] not in active_member_ids
    ]

    # Recent invoices
    invoices = [
        dict(row)
        for row in db.execute(
            """
            SELECT invoice_id, billing_period_start, billing_period_end,
                   issued_date, due_date, total_cents, is_voided
            FROM Invoices
            WHERE subscription_id = ?
            ORDER BY invoice_id DESC
            LIMIT 5
            """,
            (subscription_id,),
        ).fetchall()
    ]

    # Membership change requests
    membership_requests = [
        dict(row)
        for row in db.execute(
            """
            SELECT r.*, p.plan_name as requested_plan_name,
                   st.first_name as reviewer_first_name, st.last_name as reviewer_last_name
            FROM MembershipRequests r
            LEFT JOIN MembershipPlans p ON p.plan_id = r.requested_plan_id
            LEFT JOIN Staff st ON st.staff_id = r.reviewed_by_staff_id
            WHERE r.subscription_id = ?
            ORDER BY r.request_id DESC
            """,
            (subscription_id,),
        ).fetchall()
    ]

    pending_plan = None
    if sub.get("pending_plan_id"):
        plan_row = db.execute(
            "SELECT * FROM MembershipPlans WHERE plan_id = ?",
            (sub["pending_plan_id"],),
        ).fetchone()
        if plan_row:
            pending_plan = dict(plan_row)

    allowed_transitions = sorted(
        ALLOWED_TRANSITIONS.get(sub["subscription_status"], set())
    )

    return {
        "sub": sub,
        "roster": roster,
        "active_roster": active_roster,
        "commission": commission,
        "available_members": available_members,
        "invoices": invoices,
        "membership_requests": membership_requests,
        "pending_plan": pending_plan,
        "allowed_transitions": allowed_transitions,
    }


def register_subscription_routes(app, nav=None):
    """Attach subscription management routes to the Flask application."""

    def unavailable():
        return "Application database is not initialized. See README setup instructions.", 503

    def database_path():
        path = Path(app.config["DATABASE_PATH"])
        return path if path.is_file() else None

    @app.route("/subscriptions/new", methods=["GET", "POST"])
    @login_required
    @role_required("admin", "staff")
    def subscription_new():
        path = database_path()
        if path is None:
            return unavailable()

        today = datetime.now(timezone.utc).date().isoformat()
        current_user = get_current_user()

        def render_form(form_values=None, error=None, status=200):
            with closing(connect_database(path)) as db:
                plans = [
                    dict(p)
                    for p in db.execute(
                        """
                        SELECT plan_id, plan_name, plan_category, monthly_price_cents,
                               annual_price_cents, max_members, signup_commission_cents,
                               description
                        FROM MembershipPlans
                        WHERE is_available = 1
                        ORDER BY plan_category, plan_id
                        """
                    ).fetchall()
                ]
                staff_members = [
                    dict(s)
                    for s in db.execute(
                        """
                        SELECT staff_id, first_name, last_name, role
                        FROM Staff
                        WHERE employment_status = 'active'
                        ORDER BY last_name, first_name
                        """
                    ).fetchall()
                ]
                members = [
                    dict(m)
                    for m in db.execute(
                        """
                        SELECT member_id, first_name, last_name, email
                        FROM Members
                        WHERE profile_status = 'active'
                        ORDER BY last_name, first_name
                        """
                    ).fetchall()
                ]

            preselect_member_id = (
                request.args.get("member_id") or request.args.get("primary_member_id") or ""
            )

            values = {
                "plan_id": "",
                "primary_member_id": preselect_member_id,
                "signup_staff_id": str(current_user.get("staff_id") or "") if current_user else "",
                "billing_frequency": "monthly",
                "start_date": today,
                "end_date": "",
                "auto_renew": "1",
                "additional_member_ids": [],
            }
            if form_values:
                values.update(dict(form_values))
                if hasattr(form_values, "getlist"):
                    raw_add = form_values.getlist("additional_member_ids")
                    values["additional_member_ids"] = [
                        int(x) for x in raw_add if str(x).strip().isdigit()
                    ]
                elif isinstance(values.get("additional_member_ids"), (list, tuple)):
                    values["additional_member_ids"] = [
                        int(x) for x in values["additional_member_ids"] if str(x).strip().isdigit()
                    ]
                else:
                    values["additional_member_ids"] = []

            render_kwargs = {
                "plans": plans,
                "staff_members": staff_members,
                "members": members,
                "values": values,
                "today": today,
                "error": error,
                "csrf_token": _token(),
            }
            if not current_user and nav is not None:
                render_kwargs["nav"] = nav

            return render_template("subscription_form.html", **render_kwargs), status

        if request.method == "GET":
            return render_form()

        _validate_token()

        try:
            raw_plan_id = request.form.get("plan_id", "").strip()
            raw_primary_id = request.form.get("primary_member_id", "").strip()
            raw_staff_id = request.form.get("signup_staff_id", "").strip()
            billing_frequency = request.form.get("billing_frequency", "").strip()
            start_date = request.form.get("start_date", "").strip()
            end_date = request.form.get("end_date", "").strip() or None
            auto_renew = request.form.get("auto_renew") in ("1", "true", "on", True)

            if not raw_plan_id or not raw_primary_id or not raw_staff_id:
                raise ValueError("Plan, primary member, and signup employee are required.")
            if not start_date:
                raise ValueError("Start date is required.")
            if billing_frequency not in ("monthly", "annual"):
                raise ValueError("Billing frequency must be monthly or annual.")

            plan_id = int(raw_plan_id)
            primary_member_id = int(raw_primary_id)
            signup_staff_id = int(raw_staff_id)

            additional_member_ids_raw = request.form.getlist("additional_member_ids")
            additional_ids = []
            for item in additional_member_ids_raw:
                if item.strip():
                    additional_ids.append(int(item.strip()))

            member_ids = [primary_member_id]
            for aid in additional_ids:
                if aid not in member_ids:
                    member_ids.append(aid)

            with closing(connect_database(path)) as db:
                sub = create_subscription(
                    db,
                    plan_id=plan_id,
                    primary_member_id=primary_member_id,
                    signup_staff_id=signup_staff_id,
                    start_date=start_date,
                    billing_frequency=billing_frequency,
                    member_ids=member_ids,
                    end_date=end_date,
                    auto_renew=auto_renew,
                )
                subscription_id = sub["subscription_id"]

        except (ValueError, SubscriptionRuleError, MemberNotFoundError) as exc:
            return render_form(form_values=request.form, error=str(exc), status=400)
        except (sqlite3.Error, OSError):
            app.logger.exception("Subscription creation failed")
            return render_form(
                form_values=request.form,
                error="Subscription could not be saved. Check the database.",
                status=503,
            )

        return redirect(
            url_for(
                "subscription_detail",
                subscription_id=subscription_id,
                notice="Subscription created successfully.",
            ),
            code=303,
        )

    @app.get("/subscriptions/<int:subscription_id>")
    @login_required
    @role_required("admin", "staff")
    def subscription_detail(subscription_id):
        if subscription_id <= 0:
            abort(404)

        path = database_path()
        if path is None:
            return unavailable()

        today = datetime.now(timezone.utc).date().isoformat()
        try:
            with closing(connect_database(path)) as db:
                detail_data = _get_subscription_detail_data(db, subscription_id)
        except (SubscriptionNotFoundError, ValueError):
            abort(404)
        except (sqlite3.Error, OSError):
            app.logger.exception("Subscription detail retrieval failed")
            return unavailable()

        render_kwargs = {
            "today": today,
            "csrf_token": _token(),
            "notice": request.args.get("notice"),
            "error": request.args.get("error"),
            **detail_data,
        }
        user = get_current_user()
        if not user and nav is not None:
            render_kwargs["nav"] = nav

        return render_template("subscription_detail.html", **render_kwargs)

    @app.post("/subscriptions/<int:subscription_id>/roster/add")
    @login_required
    @role_required("admin", "staff")
    def subscription_roster_add(subscription_id):
        if subscription_id <= 0:
            abort(404)

        _validate_token()
        path = database_path()
        if path is None:
            return unavailable()

        today = datetime.now(timezone.utc).date().isoformat()

        def render_error(error_message):
            try:
                with closing(connect_database(path)) as db:
                    detail_data = _get_subscription_detail_data(db, subscription_id)
                render_kwargs = {
                    "today": today,
                    "csrf_token": _token(),
                    "error": error_message,
                    **detail_data,
                }
                user = get_current_user()
                if not user and nav is not None:
                    render_kwargs["nav"] = nav
                return render_template("subscription_detail.html", **render_kwargs), 400
            except Exception:
                abort(404)

        try:
            raw_member_id = request.form.get("member_id", "").strip()
            relationship = request.form.get("relationship", "other").strip()
            joined_date = request.form.get("joined_date", "").strip() or today

            if not raw_member_id:
                raise ValueError("Member ID is required to add a family member.")

            member_id = int(raw_member_id)
            if relationship not in RELATIONSHIPS:
                raise ValueError("Relationship must be spouse, child, or other.")

            with closing(connect_database(path)) as db:
                add_family_member(
                    db,
                    subscription_id,
                    member_id,
                    joined_date=joined_date,
                    relationship=relationship,
                )

        except (SubscriptionRuleError, ValueError, MemberNotFoundError) as exc:
            return render_error(str(exc))
        except (sqlite3.Error, OSError):
            app.logger.exception("Family roster addition failed")
            return render_error("Database access error while adding family member.")

        return redirect(
            url_for(
                "subscription_detail",
                subscription_id=subscription_id,
                notice="Family member added to roster successfully.",
            ),
            code=303,
        )

    @app.post("/subscriptions/<int:subscription_id>/roster/remove")
    @login_required
    @role_required("admin", "staff")
    def subscription_roster_remove(subscription_id):
        if subscription_id <= 0:
            abort(404)

        _validate_token()
        path = database_path()
        if path is None:
            return unavailable()

        today = datetime.now(timezone.utc).date().isoformat()

        def render_error(error_message):
            try:
                with closing(connect_database(path)) as db:
                    detail_data = _get_subscription_detail_data(db, subscription_id)
                render_kwargs = {
                    "today": today,
                    "csrf_token": _token(),
                    "error": error_message,
                    **detail_data,
                }
                user = get_current_user()
                if not user and nav is not None:
                    render_kwargs["nav"] = nav
                return render_template("subscription_detail.html", **render_kwargs), 400
            except Exception:
                abort(404)

        try:
            raw_member_id = request.form.get("member_id", "").strip()
            left_date = request.form.get("left_date", "").strip() or today

            if not raw_member_id:
                raise ValueError("Member ID is required to remove a family member.")

            member_id = int(raw_member_id)

            with closing(connect_database(path)) as db:
                remove_family_member(
                    db,
                    subscription_id,
                    member_id,
                    left_date=left_date,
                )

        except (SubscriptionRuleError, ValueError, MemberNotFoundError) as exc:
            return render_error(str(exc))
        except (sqlite3.Error, OSError):
            app.logger.exception("Family roster removal failed")
            return render_error("Database access error while removing family member.")

        return redirect(
            url_for(
                "subscription_detail",
                subscription_id=subscription_id,
                notice="Family member removed from roster successfully.",
            ),
            code=303,
        )

    @app.post("/subscriptions/<int:subscription_id>/status")
    @login_required
    @role_required("admin", "staff")
    def subscription_lifecycle(subscription_id):
        if subscription_id <= 0:
            abort(404)

        _validate_token()
        path = database_path()
        if path is None:
            return unavailable()

        today = datetime.now(timezone.utc).date().isoformat()

        def render_error(error_message):
            try:
                with closing(connect_database(path)) as db:
                    detail_data = _get_subscription_detail_data(db, subscription_id)
                render_kwargs = {
                    "today": today,
                    "csrf_token": _token(),
                    "error": error_message,
                    **detail_data,
                }
                user = get_current_user()
                if not user and nav is not None:
                    render_kwargs["nav"] = nav
                return render_template("subscription_detail.html", **render_kwargs), 400
            except Exception:
                abort(404)

        try:
            target_status = request.form.get("status", "").strip() or None
            raw_auto_renew = request.form.get("auto_renew", "").strip()
            end_date = request.form.get("end_date", "").strip() or None

            auto_renew = None
            if raw_auto_renew in ("1", "true"):
                auto_renew = True
            elif raw_auto_renew in ("0", "false"):
                auto_renew = False

            if target_status is None and auto_renew is None and end_date is None:
                raise ValueError("Please select a status, renewal setting, or end date to update.")

            with closing(connect_database(path)) as db:
                update_lifecycle(
                    db,
                    subscription_id,
                    status=target_status,
                    end_date=end_date,
                    auto_renew=auto_renew,
                )

        except (SubscriptionRuleError, ValueError, SubscriptionNotFoundError) as exc:
            return render_error(str(exc))
        except (sqlite3.Error, OSError):
            app.logger.exception("Subscription lifecycle update failed")
            return render_error("Database access error while updating subscription.")

        return redirect(
            url_for(
                "subscription_detail",
                subscription_id=subscription_id,
                notice="Subscription updated successfully.",
            ),
            code=303,
        )
