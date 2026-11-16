"""Staff membership change request management interface (Issue #26).

Allows authorized staff and managers to review, approve, and reject
primary-holder membership change requests (upgrades, downgrades, cancellations).
Enforces active manager role check and subscription business rules.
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
from services.membership_requests import (
    MembershipRequestError,
    MembershipRequestNotFoundError,
    get_membership_request,
)
from services.membership_reviews import (
    ReviewRuleError,
    apply_scheduled_plan,
    review_membership_request,
)
from services.pagination import PER_PAGE, paginate, parse_page_number
from services.subscriptions import get_subscription


def _token():
    if "_csrf_token" in session:
        return session["_csrf_token"]
    if "_request_csrf" not in session:
        session["_request_csrf"] = secrets.token_hex(32)
    return session["_request_csrf"]


def _validate_token():
    supplied = request.form.get("csrf_token", "")
    token = _token()
    valid = bool(supplied and hmac.compare_digest(token, supplied))
    if not valid and "_csrf_token" in session:
        valid = bool(supplied and hmac.compare_digest(session["_csrf_token"], supplied))
    if not valid:
        abort(400, description="Form expired or invalid; reload the page and retry.")


def register_request_routes(app, nav=None):
    """Attach staff request management routes to the Flask application."""

    def unavailable():
        return "Application database is not initialized. See README setup instructions.", 503

    def database_path():
        path_str = app.config.get("DATABASE_PATH")
        if not path_str:
            return None
        p = Path(path_str)
        return p if p.is_file() else None

    @app.get("/requests")
    @login_required
    @role_required("admin", "staff")
    def request_redirect():
        return redirect(url_for("request_list"), code=302)

    @app.get("/subscriptions/requests")
    @login_required
    @role_required("admin", "staff")
    def request_list():
        path = database_path()
        if not path:
            return unavailable()

        status_filter = request.args.get("status", "all").strip().lower()
        page_num = parse_page_number(request.args.get("page"))

        where_clause = ""
        params = []
        if status_filter in ("pending", "approved", "rejected"):
            where_clause = "WHERE r.request_status = ?"
            params.append(status_filter)

        with closing(connect_database(path)) as db:
            total_records = db.execute(
                f"SELECT COUNT(*) FROM MembershipRequests r {where_clause}",
                params,
            ).fetchone()[0]

            pagination = paginate(total_records, page_num, per_page=PER_PAGE)

            query_params = list(params) + [pagination["per_page"], pagination["offset"]]
            rows = db.execute(
                f"""
                SELECT r.request_id, r.subscription_id, r.request_type, r.requested_plan_id,
                       r.reason, r.request_status, r.submitted_at, r.reviewed_at, r.effective_date,
                       r.reviewed_by_staff_id,
                       m.member_id, m.first_name || ' ' || m.last_name as member_name, m.email as member_email,
                       cur_p.plan_name as current_plan_name,
                       req_p.plan_name as requested_plan_name,
                       st.first_name || ' ' || st.last_name as reviewer_name,
                       st.role as reviewer_role
                FROM MembershipRequests r
                JOIN Subscriptions s ON s.subscription_id = r.subscription_id
                JOIN Members m ON m.member_id = r.requested_by_member_id
                JOIN MembershipPlans cur_p ON cur_p.plan_id = s.plan_id
                LEFT JOIN MembershipPlans req_p ON req_p.plan_id = r.requested_plan_id
                LEFT JOIN Staff st ON st.staff_id = r.reviewed_by_staff_id
                {where_clause}
                ORDER BY CASE WHEN r.request_status = 'pending' THEN 0 ELSE 1 END,
                         r.submitted_at DESC, r.request_id DESC
                LIMIT ? OFFSET ?
                """,
                query_params,
            ).fetchall()

            requests_data = [dict(r) for r in rows]

            # Pending count badge
            pending_count = db.execute(
                "SELECT COUNT(*) FROM MembershipRequests WHERE request_status = 'pending'"
            ).fetchone()[0]

        return render_template(
            "requests_list.html",
            requests=requests_data,
            status_filter=status_filter,
            pagination=pagination,
            pending_count=pending_count,
            notice=request.args.get("notice"),
            error=request.args.get("error"),
        )

    @app.get("/subscriptions/requests/<int:request_id>")
    @login_required
    @role_required("admin", "staff")
    def request_detail(request_id: int):
        path = database_path()
        if not path:
            return unavailable()

        current_user = get_current_user()

        with closing(connect_database(path)) as db:
            row = db.execute(
                """
                SELECT r.*,
                       m.member_id, m.first_name as member_first_name, m.last_name as member_last_name,
                       m.email as member_email, m.profile_status as member_profile_status,
                       s.subscription_id, s.start_date, s.end_date, s.paid_through_date,
                       s.next_billing_date, s.billing_frequency, s.agreed_price_cents,
                       s.subscription_status, s.auto_renew, s.pending_plan_id, s.pending_plan_effective_date,
                       cur_p.plan_id as current_plan_id, cur_p.plan_name as current_plan_name,
                       cur_p.plan_category as current_plan_category, cur_p.max_members as current_max_members,
                       req_p.plan_id as target_plan_id, req_p.plan_name as target_plan_name,
                       req_p.plan_category as target_plan_category, req_p.max_members as target_max_members,
                       req_p.monthly_price_cents as target_monthly_cents, req_p.annual_price_cents as target_annual_cents,
                       st.first_name as reviewer_first_name, st.last_name as reviewer_last_name,
                       st.role as reviewer_role
                FROM MembershipRequests r
                JOIN Subscriptions s ON s.subscription_id = r.subscription_id
                JOIN Members m ON m.member_id = r.requested_by_member_id
                JOIN MembershipPlans cur_p ON cur_p.plan_id = s.plan_id
                LEFT JOIN MembershipPlans req_p ON req_p.plan_id = r.requested_plan_id
                LEFT JOIN Staff st ON st.staff_id = r.reviewed_by_staff_id
                WHERE r.request_id = ?
                """,
                (request_id,),
            ).fetchone()

            if not row:
                abort(404, description="Membership change request not found.")

            req_data = dict(row)

            # Roster capacity check for plan changes
            roster_count = db.execute(
                """
                SELECT COUNT(*) FROM SubscriptionMembers
                WHERE subscription_id = ? AND left_date IS NULL
                """,
                (req_data["subscription_id"],),
            ).fetchone()[0]
            req_data["roster_count"] = roster_count

            # Active managers for review attribution
            managers = [
                dict(st)
                for st in db.execute(
                    """
                    SELECT staff_id, first_name, last_name, role
                    FROM Staff
                    WHERE role = 'manager' AND employment_status = 'active'
                    ORDER BY last_name, first_name
                    """
                ).fetchall()
            ]

        # Check default staff attribution
        user_staff_id = current_user.get("staff_id") if current_user else None
        default_manager_id = None
        if user_staff_id:
            for m in managers:
                if m["staff_id"] == user_staff_id:
                    default_manager_id = user_staff_id
                    break

        return render_template(
            "request_detail.html",
            req=req_data,
            managers=managers,
            default_manager_id=default_manager_id,
            now_utc=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            csrf_token=_token(),
            notice=request.args.get("notice"),
            error=request.args.get("error"),
        )

    @app.post("/subscriptions/requests/<int:request_id>/review")
    @login_required
    @role_required("admin", "staff")
    def request_review(request_id: int):
        _validate_token()
        path = database_path()
        if not path:
            return unavailable()

        current_user = get_current_user()

        def render_review_error(err_msg):
            with closing(connect_database(path)) as db:
                row = db.execute(
                    """
                    SELECT r.*,
                           m.member_id, m.first_name as member_first_name, m.last_name as member_last_name,
                           m.email as member_email, m.profile_status as member_profile_status,
                           s.subscription_id, s.start_date, s.end_date, s.paid_through_date,
                           s.next_billing_date, s.billing_frequency, s.agreed_price_cents,
                           s.subscription_status, s.auto_renew, s.pending_plan_id, s.pending_plan_effective_date,
                           cur_p.plan_id as current_plan_id, cur_p.plan_name as current_plan_name,
                           cur_p.plan_category as current_plan_category, cur_p.max_members as current_max_members,
                           req_p.plan_id as target_plan_id, req_p.plan_name as target_plan_name,
                           req_p.plan_category as target_plan_category, req_p.max_members as target_max_members,
                           req_p.monthly_price_cents as target_monthly_cents, req_p.annual_price_cents as target_annual_cents,
                           st.first_name as reviewer_first_name, st.last_name as reviewer_last_name,
                           st.role as reviewer_role
                    FROM MembershipRequests r
                    JOIN Subscriptions s ON s.subscription_id = r.subscription_id
                    JOIN Members m ON m.member_id = r.requested_by_member_id
                    JOIN MembershipPlans cur_p ON cur_p.plan_id = s.plan_id
                    LEFT JOIN MembershipPlans req_p ON req_p.plan_id = r.requested_plan_id
                    LEFT JOIN Staff st ON st.staff_id = r.reviewed_by_staff_id
                    WHERE r.request_id = ?
                    """,
                    (request_id,),
                ).fetchone()

                if not row:
                    abort(404)

                req_data = dict(row)
                roster_count = db.execute(
                    "SELECT COUNT(*) FROM SubscriptionMembers WHERE subscription_id = ? AND left_date IS NULL",
                    (req_data["subscription_id"],),
                ).fetchone()[0]
                req_data["roster_count"] = roster_count

                managers = [
                    dict(st)
                    for st in db.execute(
                        "SELECT staff_id, first_name, last_name, role FROM Staff WHERE role = 'manager' AND employment_status = 'active'"
                    ).fetchall()
                ]

            return render_template(
                "request_detail.html",
                req=req_data,
                managers=managers,
                default_manager_id=request.form.get("reviewed_by_staff_id"),
                now_utc=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                csrf_token=_token(),
                error=err_msg,
            ), 400

        try:
            decision = request.form.get("decision", "").strip().lower()
            if decision not in ("approved", "rejected"):
                raise ValueError("Review decision must be approved or rejected.")

            raw_staff_id = request.form.get("reviewed_by_staff_id", "").strip()
            if not raw_staff_id:
                raise ValueError("Reviewing manager selection is required.")
            staff_id = int(raw_staff_id)

            raw_reviewed_at = request.form.get("reviewed_at", "").strip()
            if not raw_reviewed_at:
                reviewed_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            else:
                # Canonicalize format if YYYY-MM-DD
                if len(raw_reviewed_at) == 10:
                    reviewed_at = f"{raw_reviewed_at}T12:00:00Z"
                elif "T" in raw_reviewed_at and not raw_reviewed_at.endswith("Z"):
                    reviewed_at = f"{raw_reviewed_at}Z"
                else:
                    reviewed_at = raw_reviewed_at

            with closing(connect_database(path)) as db:
                review_membership_request(
                    db,
                    request_id,
                    reviewed_by_staff_id=staff_id,
                    decision=decision,
                    reviewed_at=reviewed_at,
                )

        except (ValueError, ReviewRuleError, MembershipRequestError) as exc:
            return render_review_error(str(exc))
        except (sqlite3.Error, OSError):
            app.logger.exception("Failed to review membership request")
            return render_review_error("Database error while processing review decision.")

        return redirect(
            url_for(
                "request_detail",
                request_id=request_id,
                notice=f"Request #{request_id} has been {decision} successfully.",
            ),
            code=303,
        )

    @app.post("/subscriptions/<int:subscription_id>/apply-plan")
    @login_required
    @role_required("admin", "staff")
    def apply_plan(subscription_id: int):
        _validate_token()
        path = database_path()
        if not path:
            return unavailable()

        try:
            effective_date = request.form.get("effective_date", "").strip()
            period_end = request.form.get("period_end", "").strip()
            issued_date = request.form.get("issued_date", "").strip()
            due_date = request.form.get("due_date", "").strip()

            if not effective_date or not period_end or not issued_date or not due_date:
                raise ValueError("All date fields are required to apply scheduled plan.")

            with closing(connect_database(path)) as db:
                result = apply_scheduled_plan(
                    db,
                    subscription_id,
                    effective_date=effective_date,
                    period_end=period_end,
                    issued_date=issued_date,
                    due_date=due_date,
                )
                invoice_id = result["invoice"]["invoice_id"]

        except (ValueError, ReviewRuleError, MembershipRequestError) as exc:
            return redirect(
                url_for(
                    "subscription_detail",
                    subscription_id=subscription_id,
                    error=f"Could not apply scheduled plan: {str(exc)}",
                ),
                code=303,
            )
        except (sqlite3.Error, OSError):
            app.logger.exception("Failed to apply scheduled plan")
            return redirect(
                url_for(
                    "subscription_detail",
                    subscription_id=subscription_id,
                    error="Database error while applying scheduled plan.",
                ),
                code=303,
            )

        return redirect(
            url_for(
                "subscription_detail",
                subscription_id=subscription_id,
                notice=f"Scheduled plan change applied successfully. Invoice #{invoice_id} generated for the new period.",
            ),
            code=303,
        )
