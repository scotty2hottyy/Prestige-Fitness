"""Script to capture screenshots demonstrating subscription interface and family-limit enforcement."""
import os
from pathlib import Path
import sqlite3
import subprocess

from app import create_app
from database.connection import initialize_database
from database.migrations import apply_migrations
from services.auth import hash_password
from services.billing import generate_invoice
from services.members import create_member
from services.payments import record_payment
from services.subscriptions import create_subscription, update_lifecycle


def main():
    repo_root = Path(__file__).resolve().parents[1]
    screenshots_dir = repo_root / "docs" / "screenshots"
    screenshots_dir.mkdir(parents=True, exist_ok=True)
    screenshot_limit_path = screenshots_dir / "subscription_family_limit_enforcement.png"
    screenshot_form_path = screenshots_dir / "subscription_creation_form.png"

    db_path = Path("/tmp/screenshot_demo.db")
    if db_path.exists():
        db_path.unlink()

    db = initialize_database(db_path)
    apply_migrations(db)

    # Insert plans
    db.execute(
        """
        INSERT INTO MembershipPlans
        (plan_id, plan_name, plan_category, monthly_price_cents, annual_price_cents,
         max_members, signup_commission_cents, is_available)
        VALUES
        (1, 'Basic Individual', 'individual', 3000, 30000, 1, 1000, 1),
        (2, 'Family Standard', 'family', 7000, 70000, 3, 3500, 1),
        (3, 'Family Plus', 'family', 11000, 110000, 5, 5000, 1)
        """
    )

    # Insert staff
    db.execute(
        """
        INSERT INTO Staff
        (staff_id, first_name, last_name, email, role, employment_status)
        VALUES
        (1, 'Alex', 'Staffer', 'alex.staffer@prestige.example', 'front_desk', 'active'),
        (2, 'Morgan', 'Vance', 'morgan.vance@prestige.example', 'manager', 'active')
        """
    )

    # Insert user account for staff
    pw_hash = hash_password("DemoPassword2026!")
    db.execute(
        """
        INSERT INTO UserAccounts
        (user_id, username, email, password_hash, role, staff_id, member_id, is_active, must_change_password, created_at)
        VALUES
        (1, 'staff_alex', 'alex.staffer@prestige.example', ?, 'staff', 1, NULL, 1, 0, '2026-11-01T00:00:00Z')
        """,
        (pw_hash,),
    )
    db.commit()

    # Create members
    m1 = create_member(
        db,
        first_name="Jordan",
        last_name="Prestige",
        date_of_birth="1985-04-12",
        email="jordan.prestige@example.org",
        phone="555-0199",
    )
    m2 = create_member(
        db,
        first_name="Taylor",
        last_name="Prestige",
        date_of_birth="1987-08-23",
        email="taylor.prestige@example.org",
        phone="555-0198",
    )
    m3 = create_member(
        db,
        first_name="Riley",
        last_name="Prestige",
        date_of_birth="2012-01-15",
        email="riley.prestige@example.org",
        phone="555-0197",
    )
    m4 = create_member(
        db,
        first_name="Casey",
        last_name="Miller",
        date_of_birth="1995-11-30",
        email="casey.miller@example.org",
        phone="555-0196",
    )

    # Create family subscription at capacity (3 of 3 members enrolled)
    sub = create_subscription(
        db,
        plan_id=2,  # Family Standard: max 3 members
        primary_member_id=m1,
        signup_staff_id=1,
        start_date="2026-11-01",
        billing_frequency="monthly",
        member_ids=[m1, m2, m3],
    )
    sub_id = sub["subscription_id"]

    inv = generate_invoice(
        db,
        sub_id,
        period_start="2026-11-01",
        period_end="2026-11-30",
        issued_date="2026-11-01",
        due_date="2026-11-10",
    )
    record_payment(
        db,
        inv["invoice_id"],
        recorded_by_staff_id=1,
        payment_at="2026-11-02T10:00:00Z",
        amount_cents=7000,
        payment_method="card",
        payment_result="success",
    )
    update_lifecycle(db, sub_id, status="active")
    db.close()

    # Create Flask test client and capture screens
    app = create_app(database_path=db_path)
    client = app.test_client()
    with client.session_transaction() as sess:
        sess["user_id"] = 1
        sess["username"] = "staff_alex"
        sess["role"] = "staff"
        sess["staff_id"] = 1
        sess["must_change_password"] = False
        sess["_csrf_token"] = "screenshot_csrf_token"

    chrome_bin = Path.home() / ".cache/ms-playwright/chromium-1254/chrome-linux64/chrome"
    css_abs = (repo_root / "static" / "style.css").as_uri()

    # 1. Capture Creation Form
    res_form = client.get("/subscriptions/new")
    html_form = res_form.data.decode("utf-8").replace('/static/style.css', css_abs)
    temp_form_html = Path("/tmp/subscription_new_form.html")
    temp_form_html.write_text(html_form, encoding="utf-8")

    subprocess.run([
        str(chrome_bin),
        "--headless",
        "--no-sandbox",
        "--disable-gpu",
        f"--screenshot={screenshot_form_path}",
        "--window-size=1280,950",
        temp_form_html.as_uri(),
    ], check=True)
    print(f"Captured: {screenshot_form_path} ({screenshot_form_path.stat().st_size} bytes)")

    # 2. Trigger family limit enforcement error on add
    res = client.post(
        f"/subscriptions/{sub_id}/roster/add",
        data={
            "csrf_token": "screenshot_csrf_token",
            "member_id": m4,
            "relationship": "other",
            "joined_date": "2026-11-16",
        },
    )
    assert res.status_code == 400
    html_content = res.data.decode("utf-8")
    assert "Plan capacity exceeded on 2026-11-16" in html_content
    html_content = html_content.replace('/static/style.css', css_abs)

    temp_html = Path("/tmp/subscription_family_limit.html")
    temp_html.write_text(html_content, encoding="utf-8")

    subprocess.run([
        str(chrome_bin),
        "--headless",
        "--no-sandbox",
        "--disable-gpu",
        f"--screenshot={screenshot_limit_path}",
        "--window-size=1280,1150",
        temp_html.as_uri(),
    ], check=True)
    print(f"Captured: {screenshot_limit_path} ({screenshot_limit_path.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
