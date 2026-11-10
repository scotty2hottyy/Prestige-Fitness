"""Admin-only routes for user management and administrative settings.

Restricted strictly to users with the 'admin' role. Staff and User accounts
are forbidden (HTTP 403).
"""

from contextlib import closing
import os
from pathlib import Path
import sqlite3

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    url_for,
)

from auth_routes import get_current_user, login_required, role_required
from database.connection import connect_database
from services.auth import (
    ROLE_ADMIN,
    ROLE_STAFF,
    ROLE_USER,
    VALID_ROLES,
    AuthError,
    ValidationError,
    create_user_account,
    get_user_by_id,
    list_users,
    reset_user_temporary_password,
    set_user_active_status,
)

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")

ADMIN_NAV = (
    ("/", "Staff Overview"),
    ("/members", "Members"),
    ("/subscriptions", "Subscriptions"),
    ("/billing", "Billing"),
    ("/attendance", "Attendance"),
    ("/admin/users", "User Management"),
    ("/admin/settings", "Admin Settings"),
)


def _get_admin_db():
    db_path_str = current_app.config.get("DATABASE_PATH")
    if not db_path_str:
        abort(503, description="Database not configured.")
    path = Path(db_path_str)
    if not path.is_file():
        abort(503, description="Database file not available.")
    return connect_database(path)


@admin_bp.route("/users")
@login_required
@role_required(ROLE_ADMIN)
def user_list():
    """List all user accounts for administration."""
    with closing(_get_admin_db()) as db:
        users = list_users(db, limit=100)
    return render_template(
        "admin/user_list.html",
        nav=ADMIN_NAV,
        users=users,
        notice=request.args.get("notice"),
        error=request.args.get("error"),
    )


@admin_bp.route("/users/new", methods=["GET", "POST"])
@login_required
@role_required(ROLE_ADMIN)
def user_new():
    """Create a new user account (Admin, Staff, or Member user)."""
    error = None
    with closing(_get_admin_db()) as db:
        # Load staff and member lists for dropdown linkages
        staff_list = db.execute(
            """
            SELECT s.staff_id, s.first_name, s.last_name, s.email, s.role
            FROM Staff s
            ORDER BY s.last_name, s.first_name
            """
        ).fetchall()
        member_list = db.execute(
            """
            SELECT m.member_id, m.first_name, m.last_name, m.email
            FROM Members m
            ORDER BY m.last_name, m.first_name
            LIMIT 100
            """
        ).fetchall()

        if request.method == "POST":
            username = request.form.get("username", "").strip()
            email = request.form.get("email", "").strip()
            password = request.form.get("password", "")
            role = request.form.get("role", "").strip()
            staff_id_raw = request.form.get("staff_id", "").strip()
            member_id_raw = request.form.get("member_id", "").strip()
            must_change_password = 1 if request.form.get("must_change_password") == "1" else 0

            staff_id = int(staff_id_raw) if staff_id_raw else None
            member_id = int(member_id_raw) if member_id_raw else None

            try:
                create_user_account(
                    db,
                    username=username,
                    email=email,
                    password=password,
                    role=role,
                    staff_id=staff_id,
                    member_id=member_id,
                    must_change_password=must_change_password,
                )
                return redirect(
                    url_for(
                        "admin.user_list",
                        notice=f"User '{username}' created successfully.",
                    ),
                    code=303,
                )
            except AuthError as exc:
                error = str(exc)
            except (sqlite3.Error, OSError) as exc:
                current_app.logger.exception("Failed to create user account")
                error = "Database write error. Check constraints and try again."

    form_values = dict(request.form) if request.method == "POST" else {"must_change_password": "1"}
    return render_template(
        "admin/user_form.html",
        nav=ADMIN_NAV,
        staff_list=[dict(s) for s in staff_list],
        member_list=[dict(m) for m in member_list],
        error=error,
        values=form_values,
    )


@admin_bp.route("/users/<int:user_id>/toggle-status", methods=["POST"])
@login_required
@role_required(ROLE_ADMIN)
def user_toggle_status(user_id: int):
    """Toggle a user's active/deactivated status."""
    current = get_current_user()
    if current and current.get("user_id") == user_id:
        return redirect(
            url_for(
                "admin.user_list",
                error="You cannot deactivate your own administrative account.",
            ),
            code=303,
        )

    with closing(_get_admin_db()) as db:
        user = get_user_by_id(db, user_id)
        if not user:
            abort(404, description="User not found.")

        new_status = not bool(user["is_active"])
        set_user_active_status(db, user_id, new_status)

    action_label = "activated" if new_status else "deactivated"
    return redirect(
        url_for(
            "admin.user_list",
            notice=f"User '{user['username']}' has been {action_label}.",
        ),
        code=303,
    )


@admin_bp.route("/users/<int:user_id>/reset-password", methods=["GET", "POST"])
@login_required
@role_required(ROLE_ADMIN)
def user_reset_password(user_id: int):
    """Reset a user's password to a temporary password, forcing password change on next login."""
    with closing(_get_admin_db()) as db:
        user = get_user_by_id(db, user_id)
        if not user:
            abort(404, description="User not found.")

        error = None
        if request.method == "POST":
            temporary_password = request.form.get("temporary_password", "")
            try:
                reset_user_temporary_password(db, user_id, temporary_password)
                return redirect(
                    url_for(
                        "admin.user_list",
                        notice=f"Temporary password set for user '{user['username']}'. Password change will be required on next login.",
                    ),
                    code=303,
                )
            except (ValidationError, AuthError) as exc:
                error = str(exc)
            except (sqlite3.Error, OSError) as exc:
                current_app.logger.exception("Failed to reset temporary password")
                error = "Database write error. Could not reset password."

    return render_template(
        "admin/user_reset_password.html",
        nav=ADMIN_NAV,
        target_user=user,
        error=error,
    )


@admin_bp.route("/settings")
@login_required
@role_required(ROLE_ADMIN)
def settings():
    """Administrative settings and security posture inspection."""
    secret_configured = bool(
        os.environ.get("PRESTIGE_SECRET_KEY") or os.environ.get("SECRET_KEY")
    )
    cookie_secure = current_app.config.get("SESSION_COOKIE_SECURE", False)
    cookie_httponly = current_app.config.get("SESSION_COOKIE_HTTPONLY", False)
    cookie_samesite = current_app.config.get("SESSION_COOKIE_SAMESITE", "None")

    with closing(_get_admin_db()) as db:
        counts = db.execute(
            """
            SELECT role, COUNT(*) as count 
            FROM UserAccounts 
            GROUP BY role
            """
        ).fetchall()
        role_counts = {r["role"]: r["count"] for r in counts}
        total_users = sum(role_counts.values())

    return render_template(
        "admin/settings.html",
        nav=ADMIN_NAV,
        secret_configured=secret_configured,
        cookie_secure=cookie_secure,
        cookie_httponly=cookie_httponly,
        cookie_samesite=cookie_samesite,
        role_counts=role_counts,
        total_users=total_users,
        db_path=current_app.config.get("DATABASE_PATH"),
    )
