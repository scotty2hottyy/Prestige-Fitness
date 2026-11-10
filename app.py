"""Prestige Fitness shared Flask staff interface shell (Issue #21).

Five staff pages share a shell; member CRUD is supported via local demo forms.
Other staff workflows and simulated login are later issues.
No database is initialized, overwritten, or seeded from an HTTP request.
"""
import os
from contextlib import closing
from pathlib import Path
import sqlite3
import secrets

from flask import Flask, render_template, request

from database.connection import DEFAULT_DB_PATH, connect_database
from services.members import search_members
from member_routes import register_member_routes
from attendance_routes import register_attendance_routes


PAGES = {
    "overview": ("Overview", "Database at a glance"),
    "members": ("Members", "Member directory"),
    "subscriptions": ("Subscriptions", "Current subscriptions"),
    "billing": ("Billing", "Recent invoices and balances"),
    "attendance": ("Attendance", "Recent check-in records"),
}
NAVIGATION = (
    ("/", "Overview"), ("/members", "Members"),
    ("/subscriptions", "Subscriptions"), ("/billing", "Billing"),
    ("/attendance", "Attendance"),
)


def create_app(database_path=None):
    """App factory; optionally point the read-only UI at an existing test DB."""
    application = Flask(__name__)
    # Ephemeral local-demo session key; restart expires existing form tokens.
    application.secret_key = secrets.token_hex(32)
    application.config["DATABASE_PATH"] = str(
        DEFAULT_DB_PATH if database_path is None else database_path
    )

    def render_page(kind):
        heading, subtitle = PAGES[kind]
        data = {"count": None, "columns": [], "rows": [], "query": "",
                "include_inactive": False, "notice": None, "error": None}
        status = 200
        db_path = Path(application.config["DATABASE_PATH"])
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
                            [table, db.execute(
                                f"SELECT COUNT(*) FROM {table}"
                            ).fetchone()[0]]
                            for table in (
                                "Members", "Subscriptions", "Invoices",
                                "Payments", "CheckIns",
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
                            people = search_members(
                                db, query=query, include_inactive=include, limit=50
                            )
                            data["columns"] = [
                                "ID", "Name", "Email", "Profile status"
                            ]
                            data["rows"] = [
                                [p["member_id"], p["first_name"] + " " + p["last_name"],
                                 p["email"], p["profile_status"]]
                                for p in people
                            ]
                            data["count"] = len(people)
                    elif kind == "subscriptions":
                        data["columns"] = [
                            "ID", "Primary member", "Plan", "Status", "Billing"
                        ]
                        data["rows"] = [
                            list(row) for row in db.execute(
                                "SELECT s.subscription_id, "
                                "m.first_name || ' ' || m.last_name, "
                                "p.plan_name, s.subscription_status, "
                                "s.billing_frequency FROM Subscriptions s "
                                "JOIN Members m ON m.member_id=s.primary_member_id "
                                "JOIN MembershipPlans p ON p.plan_id=s.plan_id "
                                "ORDER BY s.subscription_id DESC LIMIT 50"
                            ).fetchall()
                        ]
                    elif kind == "billing":
                        data["columns"] = [
                            "Invoice", "Subscription", "Due", "Total (cents)",
                            "Paid (cents)", "Balance (cents)"
                        ]
                        data["rows"] = [
                            list(row) for row in db.execute(
                                "SELECT i.invoice_id, i.subscription_id, i.due_date,"
                                "i.total_cents, "
                                "COALESCE(SUM(CASE WHEN p.payment_result='success' "
                                "THEN p.amount_cents ELSE 0 END),0), "
                                "CASE WHEN i.is_voided=1 THEN 0 ELSE "
                                "i.total_cents-COALESCE(SUM(CASE "
                                "WHEN p.payment_result='success' "
                                "THEN p.amount_cents ELSE 0 END),0) END "
                                "FROM Invoices i LEFT JOIN Payments p "
                                "ON p.invoice_id=i.invoice_id "
                                "GROUP BY i.invoice_id "
                                "ORDER BY i.invoice_id DESC LIMIT 50"
                            ).fetchall()
                        ]
                    else:
                        data["columns"] = [
                            "Visit", "Member", "Checked in (UTC)", "Checked out (UTC)"
                        ]
                        data["rows"] = [
                            list(row) for row in db.execute(
                                "SELECT c.checkin_id, "
                                "m.first_name || ' ' || m.last_name,"
                                "c.checkin_at, COALESCE(c.checkout_at, 'Open') "
                                "FROM CheckIns c JOIN Members m "
                                "ON m.member_id=c.member_id "
                                "ORDER BY c.checkin_at DESC,c.checkin_id DESC LIMIT 50"
                            ).fetchall()
                        ]
            except (sqlite3.Error, OSError) as exc:
                # Don't leak filesystem paths, SQL statements or stack traces.
                application.logger.warning("Staff page database access failed: %s", type(exc).__name__)
                data["error"] = (
                    "The database could not be read. Check initialization and "
                    "the configured database path."
                )
                data["rows"] = []
                status = 503

        return render_template(
            "staff_page.html", title=heading, subtitle=subtitle,
            page=kind, nav=NAVIGATION, **data,
        ), status

    @application.get("/")
    def overview():
        return render_page("overview")

    @application.get("/members")
    def members():
        return render_page("members")

    @application.get("/subscriptions")
    def subscriptions():
        return render_page("subscriptions")

    @application.get("/billing")
    def billing():
        return render_page("billing")


    register_member_routes(application, NAVIGATION)
    register_attendance_routes(application, NAVIGATION)
    return application


app = create_app()


if __name__ == "__main__":
    host = os.environ.get("PRESTIGE_HOST", "127.0.0.1")
    port = int(os.environ.get("PRESTIGE_PORT", "5000"))
    app.run(host=host, port=port, debug=False)
