"""Staff member management forms (Issue #22).

Protected by authentication and role-based access control.
"""
from contextlib import closing
import hmac
from pathlib import Path
import secrets
import sqlite3

from flask import abort, redirect, render_template, request, session, url_for

from auth_routes import get_current_user, login_required, role_required
from database.connection import connect_database
from services.members import (
    DuplicateMemberEmailError, MemberNotFoundError,
    create_member, deactivate_member, get_member, update_member,
)


FIELDS = (
    ("first_name", "First name", True, "text"),
    ("last_name", "Last name", True, "text"),
    ("date_of_birth", "Date of birth", True, "date"),
    ("email", "Email", True, "email"),
    ("phone", "Phone", False, "tel"),
    ("street_address", "Street address", False, "text"),
    ("city", "City", False, "text"),
    ("state", "State", False, "text"),
    ("postal_code", "Postal code", False, "text"),
    ("emergency_contact_name", "Emergency contact name", False, "text"),
    ("emergency_contact_phone", "Emergency contact phone", False, "tel"),
)
MAX_TEXT = 255


def _token():
    if "_csrf_token" in session:
        return session["_csrf_token"]
    if "_member_csrf" not in session:
        session["_member_csrf"] = secrets.token_hex(32)
    return session["_member_csrf"]


def _validate_token():
    supplied = request.form.get("csrf_token", "")
    token = _token()
    valid = bool(supplied and hmac.compare_digest(token, supplied))
    if not valid and "_csrf_token" in session:
        valid = bool(supplied and hmac.compare_digest(session["_csrf_token"], supplied))
    if not valid:
        abort(400, description="Form expired or invalid; reload the page and retry.")


def _form_values():
    """Allowlist the approved editable fields; service performs domain checks."""
    values = {}
    for name, _label, required, _kind in FIELDS:
        value = request.form.get(name, "").strip()
        if len(value) > MAX_TEXT:
            raise ValueError(f"{name.replace('_', ' ').capitalize()} exceeds {MAX_TEXT} characters")
        if required and not value:
            raise ValueError(f"{name.replace('_', ' ').capitalize()} is required")
        values[name] = value if value or required else None
    return values


def register_member_routes(app, nav=None):
    """Attach member forms to the existing Flask factory (no schema changes)."""
    def template(*, mode, member=None, values=None, error=None, status=200):
        form_values = dict(member or {})
        if values is not None:
            form_values.update(values)
        render_kwargs = {
            "mode": mode,
            "member": member,
            "values": form_values,
            "fields": FIELDS,
            "error": error,
            "csrf_token": _token(),
        }
        user = get_current_user()
        if not user and nav is not None:
            render_kwargs["nav"] = nav
        return render_template(
            "member_form.html",
            **render_kwargs,
        ), status

    def unavailable():
        return "Application database is not initialized. See README setup instructions.", 503

    def database_path():
        path = Path(app.config["DATABASE_PATH"])
        return path if path.is_file() else None

    @app.route("/members/new", methods=["GET", "POST"])
    @login_required
    @role_required("admin", "staff")
    def member_new():
        path = database_path()
        if path is None:
            return unavailable()
        if request.method == "GET":
            return template(mode="new")
        _validate_token()
        try:
            values = _form_values()
            with closing(connect_database(path)) as db:
                member_id = create_member(db, **values)
        except (ValueError, DuplicateMemberEmailError) as exc:
            return template(mode="new", values=request.form, error=str(exc), status=400)
        except (sqlite3.Error, OSError):
            app.logger.exception("Member registration failed")
            return template(mode="new", values=request.form,
                            error="Member could not be saved. Check the database.", status=503)
        return redirect(url_for("member_detail", member_id=member_id), code=303)

    @app.get("/members/<int:member_id>")
    @login_required
    @role_required("admin", "staff")
    def member_detail(member_id):
        path = database_path()
        if path is None:
            return unavailable()
        try:
            with closing(connect_database(path)) as db:
                member = get_member(db, member_id)
        except (MemberNotFoundError, ValueError):
            abort(404)
        except (sqlite3.Error, OSError):
            return unavailable()
        render_kwargs = {
            "member": member,
            "fields": FIELDS,
            "csrf_token": _token(),
        }
        user = get_current_user()
        if not user and nav is not None:
            render_kwargs["nav"] = nav
        return render_template(
            "member_detail.html",
            **render_kwargs,
        )

    @app.route("/members/<int:member_id>/edit", methods=["GET", "POST"])
    @login_required
    @role_required("admin", "staff")
    def member_edit(member_id):
        path = database_path()
        if path is None:
            return unavailable()
        if request.method == "POST":
            _validate_token()
        try:
            with closing(connect_database(path)) as db:
                member = get_member(db, member_id)
                if request.method == "GET":
                    return template(mode="edit", member=member)
                if member["profile_status"] == "inactive":
                    return template(mode="edit", member=member,
                                    error="Inactive profiles cannot be edited.", status=409)
                try:
                    values = _form_values()
                    update_member(db, member_id, **values)
                except ValueError as exc:
                    return template(mode="edit", member=member,
                                    values=request.form, error=str(exc), status=400)
        except (MemberNotFoundError, ValueError):
            abort(404)
        except (sqlite3.Error, OSError):
            return unavailable()
        return redirect(url_for("member_detail", member_id=member_id), code=303)

    @app.post("/members/<int:member_id>/deactivate")
    @login_required
    @role_required("admin", "staff")
    def member_deactivate(member_id):
        _validate_token()
        path = database_path()
        if path is None:
            return unavailable()
        if request.form.get("confirm") != "yes":
            abort(400, description="Deactivation requires confirmation.")
        try:
            with closing(connect_database(path)) as db:
                deactivate_member(db, member_id)
        except (MemberNotFoundError, ValueError):
            abort(404)
        except (sqlite3.Error, OSError):
            return unavailable()
        return redirect(url_for("member_detail", member_id=member_id), code=303)
