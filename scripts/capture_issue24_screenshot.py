"""Script to capture screenshots demonstrating billing invoice management and payment history."""
from datetime import datetime, timezone
from pathlib import Path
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
    screenshot_detail_path = screenshots_dir / "billing_invoice_detail_and_payments.png"
    screenshot_creation_path = screenshots_dir / "billing_invoice_creation.png"
    screenshot_directory_path = screenshots_dir / "billing_directory.png"

    db_path = Path("/tmp/screenshot_demo_billing.db")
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
        (1, 'Basic Individual', 'individual', 5000, 50000, 1, 1500, 1),
        (2, 'Family Standard', 'family', 7000, 70000, 3, 3500, 1)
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
        last_name="Swift",
        date_of_birth="1989-12-13",
        email="taylor.swift@example.org",
        phone="555-0198",
    )

    # Create subscriptions
    sub1 = create_subscription(
        db,
        plan_id=2,  # Family Standard: $70.00 / month
        primary_member_id=m1,
        signup_staff_id=1,
        start_date="2026-10-01",
        billing_frequency="monthly",
    )
    sub2 = create_subscription(
        db,
        plan_id=1,  # Basic Individual: $50.00 / month
        primary_member_id=m2,
        signup_staff_id=2,
        start_date="2026-10-01",
        billing_frequency="monthly",
    )

    # 1. Invoice 1 (Partially paid)
    inv1 = generate_invoice(
        db,
        sub1["subscription_id"],
        period_start="2026-11-01",
        period_end="2026-11-30",
        issued_date="2026-11-01",
        due_date="2026-11-25",
    )
    record_payment(
        db,
        inv1["invoice_id"],
        recorded_by_staff_id=1,
        payment_at="2026-11-05T14:30:00Z",
        amount_cents=3500,  # $35.00 partial payment
        payment_method="card",
        payment_result="success",
        transaction_reference="SIM-CARD-8812",
    )
    # Record a failed payment attempt for audit history
    record_payment(
        db,
        inv1["invoice_id"],
        recorded_by_staff_id=2,
        payment_at="2026-11-08T09:15:00Z",
        amount_cents=3500,
        payment_method="bank_transfer",
        payment_result="failure",
        transaction_reference="ACH-DECLINE-01",
    )

    # 2. Invoice 2 (Fully paid)
    inv2 = generate_invoice(
        db,
        sub2["subscription_id"],
        period_start="2026-10-01",
        period_end="2026-10-31",
        issued_date="2026-10-01",
        due_date="2026-10-15",
    )
    record_payment(
        db,
        inv2["invoice_id"],
        recorded_by_staff_id=1,
        payment_at="2026-10-05T11:00:00Z",
        amount_cents=5000,
        payment_method="cash",
        payment_result="success",
        transaction_reference="CASH-REC-104",
    )

    # 3. Invoice 3 (Overdue)
    inv3 = generate_invoice(
        db,
        sub1["subscription_id"],
        period_start="2026-10-01",
        period_end="2026-10-31",
        issued_date="2026-10-01",
        due_date="2026-10-10",  # In the past
    )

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

    # 1. Capture Invoice Detail & Payments View
    res_detail = client.get(f"/billing/invoices/{inv1['invoice_id']}")
    html_detail = res_detail.data.decode("utf-8").replace('/static/style.css', css_abs)
    temp_detail_html = Path("/tmp/billing_invoice_detail.html")
    temp_detail_html.write_text(html_detail, encoding="utf-8")

    subprocess.run([
        str(chrome_bin),
        "--headless",
        "--no-sandbox",
        "--disable-gpu",
        f"--screenshot={screenshot_detail_path}",
        "--window-size=1280,1200",
        temp_detail_html.as_uri(),
    ], check=True)
    print(f"Captured: {screenshot_detail_path} ({screenshot_detail_path.stat().st_size} bytes)")

    # 2. Capture Invoice Creation Form
    res_creation = client.get(f"/billing/invoices/new?subscription_id={sub1['subscription_id']}")
    html_creation = res_creation.data.decode("utf-8").replace('/static/style.css', css_abs)
    temp_creation_html = Path("/tmp/billing_invoice_creation.html")
    temp_creation_html.write_text(html_creation, encoding="utf-8")

    subprocess.run([
        str(chrome_bin),
        "--headless",
        "--no-sandbox",
        "--disable-gpu",
        f"--screenshot={screenshot_creation_path}",
        "--window-size=1280,950",
        temp_creation_html.as_uri(),
    ], check=True)
    print(f"Captured: {screenshot_creation_path} ({screenshot_creation_path.stat().st_size} bytes)")

    # 3. Capture Billing Directory
    res_dir = client.get("/billing")
    html_dir = res_dir.data.decode("utf-8").replace('/static/style.css', css_abs)
    temp_dir_html = Path("/tmp/billing_directory.html")
    temp_dir_html.write_text(html_dir, encoding="utf-8")

    subprocess.run([
        str(chrome_bin),
        "--headless",
        "--no-sandbox",
        "--disable-gpu",
        f"--screenshot={screenshot_directory_path}",
        "--window-size=1280,950",
        temp_dir_html.as_uri(),
    ], check=True)
    print(f"Captured: {screenshot_directory_path} ({screenshot_directory_path.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
