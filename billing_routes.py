"""Staff billing and payment management interface (Issue #24).

Allows staff and admin users to view invoices, balances, due dates,
payment history, create simulated invoices, and record simulated payments.
Protected by authentication and role-based access control.
"""
from contextlib import closing
from datetime import datetime, timedelta, timezone
import hmac
from pathlib import Path
import re
import secrets
import sqlite3

from flask import abort, redirect, render_template, request, session, url_for

from auth_routes import get_current_user, login_required, role_required
from database.connection import connect_database
from services.billing import (
    BillingRuleError,
    InvoiceNotFoundError,
    generate_invoice,
    invoice_balance,
)
from services.payments import (
    METHODS,
    RESULTS,
    PaymentRuleError,
    payment_history,
    record_payment,
)
from services.subscriptions import SubscriptionNotFoundError, get_subscription


def _token():
    if "_csrf_token" in session:
        return session["_csrf_token"]
    if "_billing_csrf" not in session:
        session["_billing_csrf"] = secrets.token_hex(32)
    return session["_billing_csrf"]


def _validate_token():
    supplied = request.form.get("csrf_token", "")
    token = _token()
    valid = bool(supplied and hmac.compare_digest(token, supplied))
    if not valid and "_csrf_token" in session:
        valid = bool(supplied and hmac.compare_digest(session["_csrf_token"], supplied))
    if not valid and "_member_csrf" in session:
        valid = bool(supplied and hmac.compare_digest(session["_member_csrf"], supplied))
    if not valid and "_subscription_csrf" in session:
        valid = bool(supplied and hmac.compare_digest(session["_subscription_csrf"], supplied))
    if not valid:
        abort(400, description="Form expired or invalid; reload the page and retry.")


def _parse_dollars_to_cents(amount_str: str) -> int:
    """Parse a user-entered dollar amount string into integer cents."""
    clean = amount_str.replace("$", "").replace(",", "").strip()
    if not clean:
        raise ValueError("Payment amount is required.")
    try:
        val = float(clean)
    except ValueError as exc:
        raise ValueError("Amount must be a valid number (e.g. 50.00).") from exc

    cents = round(val * 100)
    if cents <= 0:
        raise ValueError("Payment amount must be greater than zero.")
    return cents


def _format_payment_timestamp(raw_timestamp: str | None) -> str:
    """Format input timestamp into canonical UTC ISO format (YYYY-MM-DDTHH:MM:SSZ)."""
    if not raw_timestamp or not raw_timestamp.strip():
        return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    raw = raw_timestamp.strip()
    # Check if already canonical UTC
    if re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$", raw):
        return raw

    # Handle HTML datetime-local format: YYYY-MM-DDTHH:MM or YYYY-MM-DDTHH:MM:SS
    if "T" in raw:
        clean = raw.rstrip("Z")
        if len(clean) == 16:  # YYYY-MM-DDTHH:MM
            clean += ":00"
        try:
            dt = datetime.fromisoformat(clean)
            return dt.strftime("%Y-%m-%dT%H:%M:%SZ")
        except ValueError:
            pass

    # Handle YYYY-MM-DD date-only
    if re.match(r"^\d{4}-\d{2}-\d{2}$", raw):
        return f"{raw}T12:00:00Z"

    raise ValueError("Payment date must be in YYYY-MM-DD or YYYY-MM-DDTHH:MM:SS format.")


def _get_invoice_detail_data(db, invoice_id: int, as_of: str):
    """Retrieve full details, balances, payment history, and staff for an invoice."""
    inv_row = db.execute(
        """
        SELECT i.*,
               s.subscription_id, s.start_date AS sub_start_date, s.end_date AS sub_end_date,
               s.billing_frequency, s.agreed_price_cents, s.subscription_status,
               p.plan_id, p.plan_name, p.plan_category, p.max_members,
               m.member_id AS primary_member_id, m.first_name AS primary_first_name,
               m.last_name AS primary_last_name, m.email AS primary_email,
               m.profile_status AS primary_profile_status
        FROM Invoices i
        JOIN Subscriptions s ON s.subscription_id = i.subscription_id
        JOIN MembershipPlans p ON p.plan_id = s.plan_id
        JOIN Members m ON m.member_id = s.primary_member_id
        WHERE i.invoice_id = ?
        """,
        (invoice_id,),
    ).fetchone()

    if inv_row is None:
        raise InvoiceNotFoundError(f"Invoice {invoice_id} does not exist.")

    invoice_info = dict(inv_row)
    balance_info = invoice_balance(db, invoice_id, as_of=as_of)
    invoice_info.update(balance_info)

    # Detailed payment history with staff attribution
    history_rows = db.execute(
        """
        SELECT p.payment_id, p.invoice_id, p.recorded_by_staff_id,
               p.payment_at, p.amount_cents, p.payment_method,
               p.transaction_reference, p.payment_result,
               st.first_name AS staff_first_name, st.last_name AS staff_last_name,
               st.role AS staff_role
        FROM Payments p
        JOIN Staff st ON st.staff_id = p.recorded_by_staff_id
        WHERE p.invoice_id = ?
        ORDER BY p.payment_at ASC, p.payment_id ASC
        """,
        (invoice_id,),
    ).fetchall()
    payments = [dict(r) for r in history_rows]

    # Active staff members for recording payments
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

    return {
        "invoice": invoice_info,
        "payments": payments,
        "staff_members": staff_members,
    }


def register_billing_routes(app, nav=None):
    """Attach billing and payment routes to the Flask application."""

    def unavailable():
        return "Application database is not initialized. See README setup instructions.", 503

    def database_path():
        path = Path(app.config["DATABASE_PATH"])
        return path if path.is_file() else None

    @app.route("/billing/invoices/new", methods=["GET", "POST"])
    @login_required
    @role_required("admin", "staff")
    def invoice_new():
        path = database_path()
        if path is None:
            return unavailable()

        today = datetime.now(timezone.utc).date()
        today_iso = today.isoformat()
        default_due = (today + timedelta(days=10)).isoformat()
        current_user = get_current_user()

        def render_form(form_values=None, error=None, status=200):
            with closing(connect_database(path)) as db:
                subscriptions = [
                    dict(s)
                    for s in db.execute(
                        """
                        SELECT s.subscription_id, s.start_date, s.end_date, s.billing_frequency,
                               s.agreed_price_cents, s.subscription_status,
                               p.plan_name, p.plan_category,
                               m.member_id, m.first_name, m.last_name
                        FROM Subscriptions s
                        JOIN MembershipPlans p ON p.plan_id = s.plan_id
                        JOIN Members m ON m.member_id = s.primary_member_id
                        WHERE s.subscription_status NOT IN ('canceled', 'expired')
                        ORDER BY s.subscription_id DESC
                        """
                    ).fetchall()
                ]

            preselect_sub = (
                request.args.get("subscription_id") or ""
            )

            values = {
                "subscription_id": preselect_sub,
                "period_start": today.replace(day=1).isoformat(),
                "period_end": (
                    (today.replace(day=1) + timedelta(days=32)).replace(day=1) - timedelta(days=1)
                ).isoformat(),
                "issued_date": today_iso,
                "due_date": default_due,
            }
            if form_values:
                values.update(form_values)

            render_kwargs = {
                "subscriptions": subscriptions,
                "values": values,
                "today": today_iso,
                "error": error,
                "csrf_token": _token(),
            }
            if not current_user and nav is not None:
                render_kwargs["nav"] = nav

            return render_template("invoice_form.html", **render_kwargs), status

        if request.method == "GET":
            return render_form()

        _validate_token()

        try:
            raw_sub_id = request.form.get("subscription_id", "").strip()
            period_start = request.form.get("period_start", "").strip()
            period_end = request.form.get("period_end", "").strip()
            issued_date = request.form.get("issued_date", "").strip()
            due_date = request.form.get("due_date", "").strip()

            if not raw_sub_id:
                raise ValueError("Subscription is required.")
            if not period_start or not period_end:
                raise ValueError("Billing period start and end dates are required.")
            if not issued_date or not due_date:
                raise ValueError("Issued date and due date are required.")

            subscription_id = int(raw_sub_id)

            with closing(connect_database(path)) as db:
                invoice = generate_invoice(
                    db,
                    subscription_id,
                    period_start=period_start,
                    period_end=period_end,
                    issued_date=issued_date,
                    due_date=due_date,
                )
                invoice_id = invoice["invoice_id"]

        except (ValueError, BillingRuleError, SubscriptionNotFoundError) as exc:
            return render_form(form_values=request.form, error=str(exc), status=400)
        except (sqlite3.Error, OSError):
            app.logger.exception("Invoice creation failed")
            return render_form(
                form_values=request.form,
                error="Invoice could not be created. Check database connection.",
                status=503,
            )

        return redirect(
            url_for(
                "invoice_detail",
                invoice_id=invoice_id,
                notice=f"Invoice #{invoice_id} created successfully.",
            ),
            code=303,
        )

    @app.get("/billing/invoices/<int:invoice_id>")
    @login_required
    @role_required("admin", "staff")
    def invoice_detail(invoice_id):
        if invoice_id <= 0:
            abort(404)

        path = database_path()
        if path is None:
            return unavailable()

        today = datetime.now(timezone.utc).date().isoformat()
        current_user = get_current_user()

        try:
            with closing(connect_database(path)) as db:
                detail_data = _get_invoice_detail_data(db, invoice_id, as_of=today)
        except (InvoiceNotFoundError, LookupError, ValueError):
            abort(404)
        except (sqlite3.Error, OSError):
            app.logger.exception("Invoice detail retrieval failed")
            return unavailable()

        render_kwargs = {
            "today": today,
            "now_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "csrf_token": _token(),
            "notice": request.args.get("notice"),
            "error": request.args.get("error"),
            "current_staff_id": current_user.get("staff_id") if current_user else None,
            **detail_data,
        }
        if not current_user and nav is not None:
            render_kwargs["nav"] = nav

        return render_template("invoice_detail.html", **render_kwargs)

    @app.post("/billing/invoices/<int:invoice_id>/pay")
    @login_required
    @role_required("admin", "staff")
    def invoice_record_payment(invoice_id):
        if invoice_id <= 0:
            abort(404)

        _validate_token()

        # Strict security constraint: never collect or process card credentials
        forbidden_keys = {"card_number", "pan", "cvv", "cvc", "security_code", "exp_date"}
        if any(k in request.form for k in forbidden_keys):
            abort(400, description="Card numbers and security credentials are strictly prohibited.")

        path = database_path()
        if path is None:
            return unavailable()

        today = datetime.now(timezone.utc).date().isoformat()
        current_user = get_current_user()

        def render_error(error_message):
            try:
                with closing(connect_database(path)) as db:
                    detail_data = _get_invoice_detail_data(db, invoice_id, as_of=today)
                render_kwargs = {
                    "today": today,
                    "now_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "csrf_token": _token(),
                    "error": error_message,
                    "current_staff_id": current_user.get("staff_id") if current_user else None,
                    **detail_data,
                }
                if not current_user and nav is not None:
                    render_kwargs["nav"] = nav
                return render_template("invoice_detail.html", **render_kwargs), 400
            except Exception:
                abort(404)

        try:
            raw_amount = request.form.get("amount", "")
            amount_cents = _parse_dollars_to_cents(raw_amount)

            payment_method = request.form.get("payment_method", "").strip()
            if payment_method not in METHODS:
                raise ValueError(f"Payment method must be one of: {', '.join(sorted(METHODS))}")

            raw_staff_id = request.form.get("recorded_by_staff_id", "").strip()
            if not raw_staff_id:
                raise ValueError("Recording staff member is required.")
            staff_id = int(raw_staff_id)

            payment_result = request.form.get("payment_result", "success").strip()
            if payment_result not in RESULTS:
                raise ValueError("Payment result must be success or failure.")

            raw_payment_at = request.form.get("payment_at", "")
            payment_at = _format_payment_timestamp(raw_payment_at)

            raw_ref = request.form.get("transaction_reference", "").strip()
            transaction_ref = raw_ref if raw_ref else None

            with closing(connect_database(path)) as db:
                payment = record_payment(
                    db,
                    invoice_id,
                    recorded_by_staff_id=staff_id,
                    payment_at=payment_at,
                    amount_cents=amount_cents,
                    payment_method=payment_method,
                    payment_result=payment_result,
                    transaction_reference=transaction_ref,
                )
                payment_id = payment["payment_id"]

        except (ValueError, PaymentRuleError, BillingRuleError, LookupError) as exc:
            return render_error(str(exc))
        except (sqlite3.Error, OSError):
            app.logger.exception("Payment recording failed")
            return render_error("Database error while recording payment.")

        result_note = (
            f"Simulated payment attempt #{payment_id} (${'%.2f' % (amount_cents / 100)}) recorded as {payment_result}."
        )
        return redirect(
            url_for("invoice_detail", invoice_id=invoice_id, notice=result_note),
            code=303,
        )

    @app.route("/billing/payments/new", methods=["GET", "POST"])
    @login_required
    @role_required("admin", "staff")
    def payment_new():
        path = database_path()
        if path is None:
            return unavailable()

        today = datetime.now(timezone.utc).date().isoformat()
        current_user = get_current_user()

        def render_form(form_values=None, error=None, status=200):
            with closing(connect_database(path)) as db:
                # Query open non-voided invoices with remaining balance
                open_invoices_raw = db.execute(
                    """
                    SELECT i.invoice_id, i.subscription_id, i.due_date, i.total_cents,
                           p.plan_name, m.first_name, m.last_name,
                           COALESCE(SUM(CASE WHEN py.payment_result='success' THEN py.amount_cents ELSE 0 END), 0) AS paid_cents
                    FROM Invoices i
                    JOIN Subscriptions s ON s.subscription_id = i.subscription_id
                    JOIN MembershipPlans p ON p.plan_id = s.plan_id
                    JOIN Members m ON m.member_id = s.primary_member_id
                    LEFT JOIN Payments py ON py.invoice_id = i.invoice_id
                    WHERE i.is_voided = 0
                    GROUP BY i.invoice_id
                    HAVING (i.total_cents - paid_cents) > 0
                    ORDER BY i.due_date ASC, i.invoice_id DESC
                    """
                ).fetchall()
                open_invoices = [dict(r) for r in open_invoices_raw]
                for inv in open_invoices:
                    inv["balance_cents"] = inv["total_cents"] - inv["paid_cents"]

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

            preselect_inv = request.args.get("invoice_id") or ""
            values = {
                "invoice_id": preselect_inv,
                "amount": "",
                "payment_method": "card",
                "recorded_by_staff_id": str(current_user.get("staff_id") or "") if current_user else "",
                "payment_result": "success",
                "payment_at": today,
                "transaction_reference": "",
            }
            if form_values:
                values.update(form_values)

            render_kwargs = {
                "open_invoices": open_invoices,
                "staff_members": staff_members,
                "values": values,
                "today": today,
                "error": error,
                "csrf_token": _token(),
            }
            if not current_user and nav is not None:
                render_kwargs["nav"] = nav

            return render_template("payment_form.html", **render_kwargs), status

        if request.method == "GET":
            return render_form()

        _validate_token()

        forbidden_keys = {"card_number", "pan", "cvv", "cvc", "security_code", "exp_date"}
        if any(k in request.form for k in forbidden_keys):
            abort(400, description="Card numbers and security credentials are strictly prohibited.")

        try:
            raw_inv_id = request.form.get("invoice_id", "").strip()
            if not raw_inv_id:
                raise ValueError("Invoice selection is required.")
            invoice_id = int(raw_inv_id)

            raw_amount = request.form.get("amount", "")
            amount_cents = _parse_dollars_to_cents(raw_amount)

            payment_method = request.form.get("payment_method", "").strip()
            if payment_method not in METHODS:
                raise ValueError(f"Payment method must be one of: {', '.join(sorted(METHODS))}")

            raw_staff_id = request.form.get("recorded_by_staff_id", "").strip()
            if not raw_staff_id:
                raise ValueError("Recording staff member is required.")
            staff_id = int(raw_staff_id)

            payment_result = request.form.get("payment_result", "success").strip()
            if payment_result not in RESULTS:
                raise ValueError("Payment result must be success or failure.")

            raw_payment_at = request.form.get("payment_at", "")
            payment_at = _format_payment_timestamp(raw_payment_at)

            raw_ref = request.form.get("transaction_reference", "").strip()
            transaction_ref = raw_ref if raw_ref else None

            with closing(connect_database(path)) as db:
                payment = record_payment(
                    db,
                    invoice_id,
                    recorded_by_staff_id=staff_id,
                    payment_at=payment_at,
                    amount_cents=amount_cents,
                    payment_method=payment_method,
                    payment_result=payment_result,
                    transaction_reference=transaction_ref,
                )
                payment_id = payment["payment_id"]

        except (ValueError, PaymentRuleError, BillingRuleError, LookupError) as exc:
            return render_form(form_values=request.form, error=str(exc), status=400)
        except (sqlite3.Error, OSError):
            app.logger.exception("Payment recording failed")
            return render_form(
                form_values=request.form,
                error="Database error while recording payment.",
                status=503,
            )

        result_note = (
            f"Simulated payment #{payment_id} (${'%.2f' % (amount_cents / 100)}) recorded as {payment_result}."
        )
        return redirect(
            url_for("invoice_detail", invoice_id=invoice_id, notice=result_note),
            code=303,
        )
