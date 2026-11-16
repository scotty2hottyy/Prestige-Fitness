"""Prestige Fitness Flask application shell and routing architecture.

Includes secure role-based authentication, user session management,
staff workflows, admin controls, and member self-service portal.
"""
from datetime import timedelta
import hmac
import os
from contextlib import closing
from pathlib import Path
import sqlite3
import secrets

from flask import Flask, abort, redirect, render_template, request, session, url_for
from werkzeug.middleware.proxy_fix import ProxyFix

from database.connection import DEFAULT_DB_PATH, connect_database
from database.migrations import has_auth_schema
from services.members import count_members, search_members
from services.pagination import PER_PAGE, paginate, parse_page_number
from member_routes import register_member_routes
from attendance_routes import register_attendance_routes
from subscription_routes import register_subscription_routes
from billing_routes import register_billing_routes
from report_routes import register_report_routes
from request_routes import register_request_routes
from auth_routes import (
    auth_bp,
    get_current_user,
    login_required,
    role_required,
    ROLE_ADMIN,
    ROLE_STAFF,
    ROLE_USER,
)
from admin_routes import admin_bp
from member_portal_routes import portal_bp

PAGES = {
    "overview": ("Overview", "Database at a glance"),
    "members": ("Members", "Member directory"),
    "subscriptions": ("Subscriptions", "Current subscriptions"),
    "billing": ("Billing", "Recent invoices and balances"),
    "attendance": ("Attendance", "Recent check-in records"),
}

STAFF_NAV = (
    ("/", "Overview"),
    ("/members", "Members"),
    ("/subscriptions", "Subscriptions"),
    ("/billing", "Billing"),
    ("/attendance", "Attendance"),
    ("/reports", "Reports"),
)

ADMIN_NAV = (
    ("/", "Overview"),
    ("/members", "Members"),
    ("/subscriptions", "Subscriptions"),
    ("/billing", "Billing"),
    ("/attendance", "Attendance"),
    ("/reports", "Reports"),
    ("/admin/users", "User Management"),
    ("/admin/settings", "Admin Settings"),
)

PORTAL_NAV = (
    ("/portal", "Overview"),
    ("/portal/profile", "My Profile"),
    ("/portal/subscriptions", "My Subscriptions"),
    ("/portal/billing", "My Billing"),
    ("/portal/attendance", "My Attendance"),
)


def get_secret_key() -> str:
    """Retrieve persistent secret key from environment or fallback keyfile."""
    env_key = os.environ.get("PRESTIGE_SECRET_KEY") or os.environ.get("SECRET_KEY")
    if env_key:
        return env_key

    key_file = Path(__file__).resolve().parent / ".secret_key"
    if key_file.is_file():
        try:
            return key_file.read_text(encoding="utf-8").strip()
        except OSError:
            pass

    new_key = secrets.token_hex(32)
    try:
        key_file.write_text(new_key, encoding="utf-8")
        key_file.chmod(0o600)
    except OSError:
        pass
    return new_key


def get_navigation_for_user(user: dict | None):
    """Return navigation links appropriate for the active user's role."""
    if not user:
        return (("/login", "Sign In"),)
    if user.get("must_change_password"):
        return (("/change-password", "Change Password"),)
    role = user.get("role")
    if role == ROLE_ADMIN:
        return ADMIN_NAV
    elif role == ROLE_STAFF:
        return STAFF_NAV
    elif role == ROLE_USER:
        return PORTAL_NAV
    return STAFF_NAV


def create_app(database_path=None):
    """App factory; initializes security, blueprints, and database configuration."""
    application = Flask(__name__)

    # Persistent secret key configuration
    application.secret_key = get_secret_key()

    # Session cookie hardening for HTTPS deployment behind Cloudflare Tunnel
    application.config["SESSION_COOKIE_NAME"] = "prestige_session"
    application.config["SESSION_COOKIE_HTTPONLY"] = True
    application.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    # Set SECURE flag if explicitly enabled, or by default if not debugging/testing
    cookie_secure_env = os.environ.get("PRESTIGE_COOKIE_SECURE")
    if cookie_secure_env is not None:
        application.config["SESSION_COOKIE_SECURE"] = cookie_secure_env == "1"
    else:
        application.config["SESSION_COOKIE_SECURE"] = False  # Safe default for local loopback; overridable via env

    application.config["PERMANENT_SESSION_LIFETIME"] = timedelta(hours=8)
    application.config["DATABASE_PATH"] = str(
        DEFAULT_DB_PATH if database_path is None else database_path
    )

    # Cloudflare Tunnel ProxyFix support (trusts X-Forwarded-Proto, X-Forwarded-For, etc.)
    application.wsgi_app = ProxyFix(
        application.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1
    )

    # CSRF Protection Helpers
    def get_csrf_token():
        if "_csrf_token" not in session:
            session["_csrf_token"] = secrets.token_hex(32)
        return session["_csrf_token"]

    @application.context_processor
    def inject_context():
        user = get_current_user()
        nav = get_navigation_for_user(user)
        return {
            "csrf_token": get_csrf_token,
            "current_user": user,
            "nav": nav,
            "get_nav": lambda: nav,
        }

    @application.before_request
    def enforce_must_change_password():
        if application.config.get("LOGIN_DISABLED"):
            return
        user = get_current_user()
        if user and user.get("must_change_password"):
            allowed_endpoints = {"auth.change_password", "auth.logout", "static"}
            if request.endpoint not in allowed_endpoints and not request.path.startswith("/static/"):
                return redirect(url_for("auth.change_password"))

    @application.before_request
    def validate_csrf():
        if request.method in ("POST", "PUT", "PATCH", "DELETE"):
            # Allow skipping CSRF when explicitly disabled in testing
            if application.config.get("WTF_CSRF_ENABLED") is False:
                return

            # If the route does not accept this method, let Flask routing return 405
            try:
                adapter = application.url_map.bind_to_environ(request.environ)
                adapter.match()
            except Exception:
                return

            expected = session.get("_csrf_token")
            # Also check legacy tokens for backwards compatibility
            legacy_member = session.get("_member_csrf")
            legacy_attendance = session.get("_attendance_csrf")
            legacy_subscription = session.get("_subscription_csrf")
            legacy_billing = session.get("_billing_csrf")
            legacy_request = session.get("_request_csrf")

            supplied = (
                request.form.get("csrf_token")
                or request.headers.get("X-CSRFToken")
                or request.headers.get("X-CSRF-Token")
            )

            is_valid = False
            if supplied:
                if expected and hmac.compare_digest(expected, supplied):
                    is_valid = True
                elif legacy_member and hmac.compare_digest(legacy_member, supplied):
                    is_valid = True
                elif legacy_attendance and hmac.compare_digest(legacy_attendance, supplied):
                    is_valid = True
                elif legacy_subscription and hmac.compare_digest(legacy_subscription, supplied):
                    is_valid = True
                elif legacy_billing and hmac.compare_digest(legacy_billing, supplied):
                    is_valid = True
                elif legacy_request and hmac.compare_digest(legacy_request, supplied):
                    is_valid = True

            if not is_valid:
                abort(400, description="Form expired or invalid CSRF token; reload the page and retry.")

    @application.errorhandler(403)
    def forbidden(error):
        user = get_current_user()
        nav = get_navigation_for_user(user)
        return render_template(
            "errors/403.html",
            nav=nav,
            current_user=user,
            user_role=user.get("role") if user else None,
            required_roles=getattr(error, "description", None),
        ), 403

    def render_page(kind):
        heading, subtitle = PAGES[kind]
        data = {
            "count": None,
            "columns": [],
            "rows": [],
            "query": "",
            "include_inactive": False,
            "notice": None,
            "error": None,
        }
        status = 200
        db_path = Path(application.config["DATABASE_PATH"])
        user = get_current_user()
        nav = get_navigation_for_user(user)
        page_num = parse_page_number(request.args.get("page"))
        pagination = None

        if not db_path.is_file():
            data["notice"] = (
                "No application database found. Initialize a database using "
                "the README instructions; no records have been changed."
            )
        else:
            try:
                with closing(connect_database(db_path)) as db:
                    if kind == "overview":
                        data["columns"] = ["Record type", "Count"]
                        data["rows"] = [
                            [
                                table,
                                db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0],
                            ]
                            for table in (
                                "Members",
                                "Subscriptions",
                                "Invoices",
                                "Payments",
                                "CheckIns",
                            )
                        ]
                    elif kind == "members":
                        query = request.args.get("q", "")
                        include = request.args.get("inactive", "") == "1"
                        data["query"] = query
                        data["include_inactive"] = include
                        if len(query) > 100:
                            data["error"] = "Search must contain 100 characters or fewer."
                            status = 400
                        else:
                            total_records = count_members(db, query=query, include_inactive=include)
                            pagination = paginate(total_records, page_num, per_page=PER_PAGE)
                            people = search_members(
                                db,
                                query=query,
                                include_inactive=include,
                                limit=pagination["per_page"],
                                offset=pagination["offset"],
                            )
                            data["columns"] = [
                                "ID",
                                "Name",
                                "Email",
                                "Profile status",
                            ]
                            data["rows"] = [
                                [
                                    p["member_id"],
                                    p["first_name"] + " " + p["last_name"],
                                    p["email"],
                                    p["profile_status"],
                                ]
                                for p in people
                            ]
                            data["count"] = pagination["total_records"]
                    elif kind == "subscriptions":
                        total_records = db.execute("SELECT COUNT(*) FROM Subscriptions").fetchone()[0]
                        pagination = paginate(total_records, page_num, per_page=PER_PAGE)
                        data["columns"] = [
                            "ID",
                            "Primary member",
                            "Plan",
                            "Status",
                            "Billing",
                        ]
                        data["rows"] = [
                            list(row)
                            for row in db.execute(
                                "SELECT s.subscription_id, "
                                "m.first_name || ' ' || m.last_name, "
                                "p.plan_name, s.subscription_status, "
                                "s.billing_frequency FROM Subscriptions s "
                                "JOIN Members m ON m.member_id=s.primary_member_id "
                                "JOIN MembershipPlans p ON p.plan_id=s.plan_id "
                                "ORDER BY s.subscription_id DESC LIMIT ? OFFSET ?",
                                (pagination["per_page"], pagination["offset"]),
                            ).fetchall()
                        ]
                        data["count"] = pagination["total_records"]
                    elif kind == "billing":
                        total_records = db.execute("SELECT COUNT(*) FROM Invoices").fetchone()[0]
                        pagination = paginate(total_records, page_num, per_page=PER_PAGE)
                        data["columns"] = [
                            "Invoice",
                            "Subscription",
                            "Due",
                            "Total (cents)",
                            "Paid (cents)",
                            "Balance (cents)",
                            "Status",
                        ]
                        data["rows"] = [
                            list(row)
                            for row in db.execute(
                                "SELECT i.invoice_id, i.subscription_id, i.due_date, "
                                "i.total_cents, "
                                "COALESCE(SUM(CASE WHEN p.payment_result='success' "
                                "THEN p.amount_cents ELSE 0 END),0), "
                                "CASE WHEN i.is_voided=1 THEN 0 ELSE "
                                "i.total_cents-COALESCE(SUM(CASE "
                                "WHEN p.payment_result='success' "
                                "THEN p.amount_cents ELSE 0 END),0) END, "
                                "CASE "
                                "WHEN i.is_voided=1 THEN 'voided' "
                                "WHEN (i.total_cents-COALESCE(SUM(CASE WHEN p.payment_result='success' THEN p.amount_cents ELSE 0 END),0))=0 THEN 'paid' "
                                "WHEN date('now') > i.due_date THEN 'overdue' "
                                "WHEN COALESCE(SUM(CASE WHEN p.payment_result='success' THEN p.amount_cents ELSE 0 END),0)>0 THEN 'partial' "
                                "ELSE 'unpaid' END "
                                "FROM Invoices i LEFT JOIN Payments p "
                                "ON p.invoice_id=i.invoice_id "
                                "GROUP BY i.invoice_id "
                                "ORDER BY i.invoice_id DESC LIMIT ? OFFSET ?",
                                (pagination["per_page"], pagination["offset"]),
                            ).fetchall()
                        ]
                        data["count"] = pagination["total_records"]
                    else:
                        total_records = db.execute("SELECT COUNT(*) FROM CheckIns").fetchone()[0]
                        pagination = paginate(total_records, page_num, per_page=PER_PAGE)
                        data["columns"] = [
                            "Visit",
                            "Member",
                            "Checked in (UTC)",
                            "Checked out (UTC)",
                        ]
                        data["rows"] = [
                            list(row)
                            for row in db.execute(
                                "SELECT c.checkin_id, "
                                "m.first_name || ' ' || m.last_name,"
                                "c.checkin_at, COALESCE(c.checkout_at, 'Open') "
                                "FROM CheckIns c JOIN Members m "
                                "ON m.member_id=c.member_id "
                                "ORDER BY c.checkin_at DESC, c.checkin_id DESC LIMIT ? OFFSET ?",
                                (pagination["per_page"], pagination["offset"]),
                            ).fetchall()
                        ]
                        data["count"] = pagination["total_records"]
            except (sqlite3.Error, OSError) as exc:
                application.logger.warning(
                    "Staff page database access failed: %s", type(exc).__name__
                )
                data["error"] = (
                    "The database could not be read. Check initialization and "
                    "the configured database path."
                )
                data["rows"] = []
                status = 503

        def make_page_url(target_page: int) -> str:
            args = request.args.to_dict()
            args["page"] = target_page
            endpoint = request.endpoint or kind
            return url_for(endpoint, **args)

        return (
            render_template(
                "staff_page.html",
                title=heading,
                subtitle=subtitle,
                page=kind,
                nav=nav,
                pagination=pagination,
                page_url=make_page_url,
                **data,
            ),
            status,
        )

    @application.get("/")
    @login_required
    @role_required(ROLE_ADMIN, ROLE_STAFF)
    def overview():
        return render_page("overview")

    @application.get("/members")
    @login_required
    @role_required(ROLE_ADMIN, ROLE_STAFF)
    def members():
        return render_page("members")

    @application.get("/subscriptions")
    @login_required
    @role_required(ROLE_ADMIN, ROLE_STAFF)
    def subscriptions():
        return render_page("subscriptions")

    @application.get("/billing")
    @login_required
    @role_required(ROLE_ADMIN, ROLE_STAFF)
    def billing():
        return render_page("billing")

    # Register blueprints
    application.register_blueprint(auth_bp)
    application.register_blueprint(admin_bp)
    application.register_blueprint(portal_bp)

    # Attach member, attendance, subscription, billing, report, and request forms
    register_member_routes(application)
    register_attendance_routes(application)
    register_subscription_routes(application)
    register_billing_routes(application)
    register_report_routes(application)
    register_request_routes(application)

    return application


app = create_app()


if __name__ == "__main__":
    host = os.environ.get("PRESTIGE_HOST", "127.0.0.1")
    port = int(os.environ.get("PRESTIGE_PORT", "5000"))
    app.run(host=host, port=port, debug=False)
