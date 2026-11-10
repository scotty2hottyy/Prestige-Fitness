"""Staff attendance and visit management interface (Issue #25).

Provides check-in, check-out, and visit history.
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
from services.attendance import (
    AttendanceNotFoundError,
    AttendanceRuleError,
    attendance_history,
    checkin_eligibility,
    record_checkin,
    record_checkout,
)
from services.members import (
    MemberNotFoundError,
    count_members,
    get_member,
    search_members,
)
from services.pagination import PER_PAGE, paginate, parse_page_number


def _token():
    if "_csrf_token" in session:
        return session["_csrf_token"]
    if "_attendance_csrf" not in session:
        session["_attendance_csrf"] = secrets.token_hex(32)
    return session["_attendance_csrf"]


def _validate_token():
    supplied = request.form.get("csrf_token", "")
    token = _token()
    valid = bool(supplied and hmac.compare_digest(token, supplied))
    if not valid and "_csrf_token" in session:
        valid = bool(supplied and hmac.compare_digest(session["_csrf_token"], supplied))
    if not valid:
        abort(400, description="Form expired or invalid; reload the page and retry.")


def register_attendance_routes(app, nav=None):
    """Attach attendance lookup and check-in/check-out forms."""

    def database_path():
        path = Path(app.config["DATABASE_PATH"])
        return path if path.is_file() else None

    def page(*, member_id=None, query="", error=None, notice=None, status=200):
        path = database_path()
        if path is None:
            return (
                "Application database is not initialized. See README setup instructions.",
                503,
            )

        members = []
        selected_member = None
        history = []
        eligibility_error = None
        staff = []
        page_num = parse_page_number(request.args.get("page"))
        pagination = None

        try:
            with closing(connect_database(path)) as db:
                if len(query) > 100:
                    error = "Search must contain 100 characters or fewer."
                    status = 400
                else:
                    total_members = count_members(db, query=query, include_inactive=False)
                    pagination = paginate(total_members, page_num, per_page=PER_PAGE)
                    members = search_members(
                        db,
                        query=query,
                        include_inactive=False,
                        limit=pagination["per_page"],
                        offset=pagination["offset"],
                    )

                if member_id not in (None, ""):
                    try:
                        selected_member = get_member(db, member_id)
                        history = attendance_history(db, member_id)
                        try:
                            checkin_eligibility(
                                db,
                                member_id,
                                on_date=datetime.now(timezone.utc).date().isoformat(),
                            )
                        except AttendanceRuleError as exc:
                            eligibility_error = str(exc)
                    except (MemberNotFoundError, AttendanceNotFoundError):
                        abort(404)
                    except AttendanceRuleError:
                        abort(404)

                staff = [
                    dict(row) for row in db.execute(
                        "SELECT staff_id, first_name, last_name, role "
                        "FROM Staff WHERE employment_status='active' "
                        "ORDER BY last_name, first_name"
                    ).fetchall()
                ]

        except (sqlite3.Error, OSError):
            app.logger.exception("Attendance page database access failed")
            return "The attendance page could not access the database.", 503

        messages = {
            "checkin": "Check-in recorded successfully.",
            "checkout": "Check-out recorded successfully.",
        }

        def make_page_url(target_page: int) -> str:
            args = request.args.to_dict()
            args["page"] = target_page
            return url_for("attendance", **args)

        render_kwargs = {
            "query": query,
            "members": members,
            "selected_member": selected_member,
            "history": history,
            "eligibility_error": eligibility_error,
            "staff": staff,
            "pagination": pagination,
            "page_url": make_page_url,
            "error": error,
            "notice": notice or messages.get(request.args.get("result")),
            "csrf_token": _token(),
        }
        user = get_current_user()
        if not user and nav is not None:
            render_kwargs["nav"] = nav

        return render_template(
            "attendance.html",
            **render_kwargs,
        ), status

    # @app.get("/attendance")
    # def attendance():
    #     return page(
    #         member_id=request.args.get("member_id"),
    #         query=request.args.get("q", "").strip(),
            
            
    @app.get("/attendance")
    @login_required
    @role_required("admin", "staff")
    def attendance():
        raw_member_id = request.args.get("member_id")
        try:
            member_id = int(raw_member_id) if raw_member_id else None
        except ValueError:
            abort(404)

        if member_id is not None and member_id <= 0:
            abort(404)

        return page(
            member_id=member_id,
            query=request.args.get("q", "").strip(),
        )

    @app.post("/attendance/checkin")
    @login_required
    @role_required("admin", "staff")
    def attendance_checkin():
        _validate_token()
        query = request.form.get("q", "").strip()

        try:
            member_id = int(request.form.get("member_id", ""))
            staff_id = int(request.form.get("staff_id", ""))
        except ValueError:
            return page(
                query=query,
                error="Invalid member or staff ID.",
                status=400,
            )
        path = database_path()
        if path is None:
            return "Application database is not initialized.", 503

        try:
            with closing(connect_database(path)) as db:
                record_checkin(
                    db,
                    member_id,
                    recorded_by_staff_id=staff_id,
                    checkin_at=datetime.now(timezone.utc).strftime(
                        "%Y-%m-%dT%H:%M:%SZ"
                    ),
                )
        except (AttendanceRuleError, AttendanceNotFoundError, ValueError) as exc:
            return page(
                member_id=member_id, query=query, error=str(exc), status=400,
            )
        except (sqlite3.Error, OSError):
            app.logger.exception("Attendance check-in failed")
            return page(
                member_id=member_id, query=query,
                error="Check-in could not be saved. Check the database.",
                status=503,
            )

        return redirect(
            url_for("attendance", member_id=member_id, q=query, result="checkin"),
            code=303,
        )

    @app.post("/attendance/checkout")
    @login_required
    @role_required("admin", "staff")
    def attendance_checkout():
        _validate_token()
        query = request.form.get("q", "").strip()

        try:
            member_id = int(request.form.get("member_id", ""))
            checkin_id = int(request.form.get("checkin_id", ""))
            staff_id = int(request.form.get("staff_id", ""))
        except ValueError:
            return page(
                query=query,
                error="Invalid member, check-in, or staff ID.",
                status=400,
            )

        path = database_path()
        if path is None:
            return "Application database is not initialized.", 503

        try:
            with closing(connect_database(path)) as db:
                record_checkout(
                    db,
                    checkin_id,
                    checkout_at=datetime.now(timezone.utc).strftime(
                        "%Y-%m-%dT%H:%M:%SZ"
                    ),
                    recorded_by_staff_id=staff_id,
                )
        except (AttendanceRuleError, AttendanceNotFoundError, ValueError) as exc:
            return page(
                member_id=member_id, query=query, error=str(exc), status=400,
            )
        except (sqlite3.Error, OSError):
            app.logger.exception("Attendance check-out failed")
            return page(
                member_id=member_id, query=query,
                error="Check-out could not be saved. Check the database.",
                status=503,
            )

        return redirect(
            url_for("attendance", member_id=member_id, q=query, result="checkout"),
            code=303,
        )

           