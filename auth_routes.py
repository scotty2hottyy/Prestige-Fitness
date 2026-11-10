"""Authentication and authorization routes and helpers for Prestige Fitness.

Implements role-based access control (Admin, Staff, User), secure login/logout,
session management, and access restriction enforcement.
"""

from contextlib import closing
from functools import wraps
from pathlib import Path
import secrets
import sqlite3
from typing import Optional, Callable
from urllib.parse import urlparse

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

from database.connection import connect_database
from database.migrations import has_auth_schema
from services.auth import (
    ROLE_ADMIN,
    ROLE_STAFF,
    ROLE_USER,
    VALID_ROLES,
    AccountDeactivatedError,
    AuthError,
    InvalidCredentialsError,
    ValidationError,
    authenticate_user,
    change_user_password,
    get_user_by_id,
    reset_user_temporary_password,
)

auth_bp = Blueprint("auth", __name__)


def is_safe_redirect_url(target: Optional[str]) -> bool:
    """Ensure redirect destination is a relative URL to prevent open-redirect attacks."""
    if not target:
        return False
    # Target must start with / and not // (protocol-relative) or /\
    parsed = urlparse(target)
    return not parsed.netloc and not parsed.scheme and target.startswith("/") and not target.startswith("//") and not target.startswith("/\\")


def get_current_user() -> Optional[dict]:
    """Retrieve the current user from the session and request context."""
    if not hasattr(g, "_current_user"):
        user_id = session.get("user_id")
        if not user_id:
            g._current_user = None
            return None

        # Build user dict from session cache
        cached_user = {
            "user_id": user_id,
            "username": session.get("username", ""),
            "email": session.get("email", ""),
            "role": session.get("role", ""),
            "staff_id": session.get("staff_id"),
            "member_id": session.get("member_id"),
            "full_name": session.get("full_name") or session.get("username", ""),
            "must_change_password": bool(session.get("must_change_password", False)),
        }

        # If database is accessible and has UserAccounts, verify account is still active
        db_path_str = current_app.config.get("DATABASE_PATH")
        if db_path_str:
            db_path = Path(db_path_str)
            if db_path.is_file():
                try:
                    with closing(connect_database(db_path)) as db:
                        if has_auth_schema(db):
                            db_user = get_user_by_id(db, user_id)
                            if db_user:
                                if not db_user["is_active"]:
                                    session.clear()
                                    g._current_user = None
                                    return None
                                cached_user.update(db_user)
                                session["must_change_password"] = bool(db_user.get("must_change_password", 0))
                                cached_user["must_change_password"] = session["must_change_password"]
                            elif not current_app.config.get("TESTING") and db.execute("SELECT COUNT(*) FROM UserAccounts").fetchone()[0] > 0:
                                session.clear()
                                g._current_user = None
                                return None
                except (sqlite3.Error, OSError):
                    pass

        g._current_user = cached_user
    return g._current_user


def login_required(f: Callable) -> Callable:
    """Decorator requiring an authenticated session."""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if current_app.config.get("LOGIN_DISABLED"):
            return f(*args, **kwargs)

        user = get_current_user()
        if not user:
            # Store target url for safe post-login redirect
            next_url = request.full_path if request.method == "GET" else request.path
            return redirect(url_for("auth.login", next=next_url))
        return f(*args, **kwargs)
    return decorated_function


def role_required(*allowed_roles: str) -> Callable:
    """Decorator requiring authentication and one of the allowed roles.
    
    If unauthenticated, redirects to login.
    If authenticated but role not allowed, returns 403 Forbidden.
    """
    def decorator(f: Callable) -> Callable:
        @wraps(f)
        def decorated_function(*args, **kwargs):
            if current_app.config.get("LOGIN_DISABLED"):
                return f(*args, **kwargs)

            user = get_current_user()
            if not user:
                next_url = request.full_path if request.method == "GET" else request.path
                return redirect(url_for("auth.login", next=next_url))

            user_role = user.get("role")
            if user_role not in allowed_roles:
                # Custom 403 response
                return render_template(
                    "errors/403.html",
                    current_user=user,
                    required_roles=allowed_roles,
                    user_role=user_role,
                ), 403

            return f(*args, **kwargs)
        return decorated_function
    return decorator


def role_home_url(role: str) -> str:
    """Determine the default landing page for a given role."""
    if role in (ROLE_ADMIN, ROLE_STAFF):
        return url_for("overview")
    elif role == ROLE_USER:
        return url_for("portal.overview")
    return url_for("auth.login")


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    """Login route supporting username or email with password."""
    # If already logged in, redirect to appropriate home
    user = get_current_user()
    if user:
        return redirect(role_home_url(user.get("role")))

    error = None
    notice = None
    if request.args.get("logout") == "1":
        notice = "You have been logged out successfully."

    next_url = request.args.get("next") or request.form.get("next") or ""

    if request.method == "POST":
        identifier = request.form.get("identifier", "").strip()
        password = request.form.get("password", "")

        db_path_str = current_app.config.get("DATABASE_PATH")
        db_path = Path(db_path_str) if db_path_str else None

        if not db_path or not db_path.is_file():
            error = "Database is not available. Please check system initialization."
        else:
            try:
                with closing(connect_database(db_path)) as db:
                    if not has_auth_schema(db):
                        error = "Authentication table is not initialized. Run migrations first."
                    else:
                        authenticated_user = authenticate_user(db, identifier, password)
                        # Fetch full display name if linked
                        full_name = authenticated_user.get("username")
                        if authenticated_user.get("staff_id"):
                            st = db.execute(
                                "SELECT first_name, last_name FROM Staff WHERE staff_id = ?",
                                (authenticated_user["staff_id"],),
                            ).fetchone()
                            if st:
                                full_name = f"{st['first_name']} {st['last_name']}"
                        elif authenticated_user.get("member_id"):
                            mb = db.execute(
                                "SELECT first_name, last_name FROM Members WHERE member_id = ?",
                                (authenticated_user["member_id"],),
                            ).fetchone()
                            if mb:
                                full_name = f"{mb['first_name']} {mb['last_name']}"

                        # Reset session to avoid session fixation attacks
                        session.clear()
                        session["user_id"] = authenticated_user["user_id"]
                        session["username"] = authenticated_user["username"]
                        session["email"] = authenticated_user["email"]
                        session["role"] = authenticated_user["role"]
                        session["staff_id"] = authenticated_user.get("staff_id")
                        session["member_id"] = authenticated_user.get("member_id")
                        session["full_name"] = full_name
                        must_change = bool(authenticated_user.get("must_change_password", 0))
                        session["must_change_password"] = must_change
                        session["_csrf_token"] = secrets.token_hex(32)

                        if must_change:
                            return redirect(url_for("auth.change_password"), code=303)

                        target = next_url if is_safe_redirect_url(next_url) else role_home_url(authenticated_user["role"])
                        return redirect(target, code=303)

            except InvalidCredentialsError as exc:
                error = str(exc)
            except AccountDeactivatedError as exc:
                error = str(exc)
            except (sqlite3.Error, OSError) as exc:
                current_app.logger.exception("Login database query failed")
                error = "A database error occurred. Please try again later."

    return render_template(
        "login.html",
        error=error,
        notice=notice,
        identifier=request.form.get("identifier", ""),
        next=next_url,
    )


@auth_bp.route("/logout", methods=["GET", "POST"])
def logout():
    """Clear session and redirect to login page."""
    session.clear()
    return redirect(url_for("auth.login", logout="1"), code=303)


@auth_bp.route("/change-password", methods=["GET", "POST"])
@login_required
def change_password():
    """Mandatory or self-service password change route."""
    user = get_current_user()
    if not user:
        return redirect(url_for("auth.login"), code=303)

    error = None
    notice = None
    must_change = bool(user.get("must_change_password", False))

    if request.method == "POST":
        current_password = request.form.get("current_password", "")
        new_password = request.form.get("new_password", "")
        confirm_password = request.form.get("confirm_password", "")

        db_path_str = current_app.config.get("DATABASE_PATH")
        db_path = Path(db_path_str) if db_path_str else None

        if not db_path or not db_path.is_file():
            error = "Database is not available. Please try again later."
        else:
            try:
                with closing(connect_database(db_path)) as db:
                    change_user_password(
                        db,
                        user_id=user["user_id"],
                        current_password=current_password,
                        new_password=new_password,
                        confirm_password=confirm_password,
                    )

                # Clear must_change_password from session and request context
                session["must_change_password"] = False
                if hasattr(g, "_current_user") and g._current_user:
                    g._current_user["must_change_password"] = False

                flash("Your password has been changed successfully.", "notice")
                target = role_home_url(user["role"])
                return redirect(target, code=303)

            except (ValidationError, InvalidCredentialsError) as exc:
                error = str(exc)
            except (sqlite3.Error, OSError) as exc:
                current_app.logger.exception("Password update failed")
                error = "A database error occurred. Please try again later."

    return render_template(
        "change_password.html",
        user=user,
        must_change=must_change,
        error=error,
        notice=notice,
    )
