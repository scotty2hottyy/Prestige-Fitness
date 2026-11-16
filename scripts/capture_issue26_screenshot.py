"""Script to capture screenshots demonstrating admin reports, member portal, and request management (Issue #26)."""
from datetime import datetime, timezone
from pathlib import Path
import subprocess

from app import create_app
from database.connection import initialize_database
from database.migrations import apply_migrations
from services.auth import create_user_account, hash_password, ROLE_ADMIN, ROLE_STAFF, ROLE_USER
from services.billing import generate_invoice
from services.members import create_member
from services.membership_requests import submit_membership_request
from services.payments import record_payment
from services.subscriptions import create_subscription


def main():
    repo_root = Path(__file__).resolve().parents[1]
    screenshots_dir = repo_root / "docs" / "screenshots"
    screenshots_dir.mkdir(parents=True, exist_ok=True)

    screenshot_reports = screenshots_dir / "admin_reports_overview.png"
    screenshot_portal_req = screenshots_dir / "member_portal_subscriptions_and_request.png"
    screenshot_req_review = screenshots_dir / "staff_request_management_review.png"
    screenshot_req_dir = screenshots_dir / "staff_requests_directory.png"

    db_path = Path("/tmp/screenshot_demo_issue26.db")
    if db_path.exists():
        db_path.unlink()

    db = initialize_database(db_path)
    apply_migrations(db)

    # 1. Insert plans
    db.execute(
        """
        INSERT INTO MembershipPlans
        (plan_id, plan_name, plan_category, monthly_price_cents, annual_price_cents,
         max_members, signup_commission_cents, is_available)
        VALUES
        (1, 'Basic Individual', 'individual', 5000, 50000, 1, 1500, 1),
        (2, 'Premium Individual', 'individual', 7500, 75000, 1, 2500, 1),
        (3, 'Family Standard', 'family', 8000, 80000, 3, 3500, 1),
        (4, 'Family Plus', 'family', 12000, 120000, 5, 5000, 1)
        """
    )

    # 2. Insert Staff
    db.execute(
        """
        INSERT INTO Staff
        (staff_id, first_name, last_name, email, role, employment_status)
        VALUES
        (1, 'Morgan', 'Vance', 'morgan.vance@prestige.example', 'manager', 'active'),
        (2, 'Alex', 'Staffer', 'alex.staffer@prestige.example', 'front_desk', 'active')
        """
    )
    db.commit()

    # 3. Create members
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
        date_of_birth="1988-08-23",
        email="taylor.prestige@example.org",
        phone="555-0198",
    )
    m3 = create_member(
        db,
        first_name="Casey",
        last_name="Miller",
        date_of_birth="1995-11-30",
        email="casey.miller@example.org",
        phone="555-0197",
    )

    # 4. User accounts
    create_user_account(
        db,
        username="admin_morgan",
        email="morgan.vance@prestige.example",
        password="AdminPassword123!",
        role=ROLE_ADMIN,
        staff_id=1,
        must_change_password=0,
    )
    create_user_account(
        db,
        username="jordan_user",
        email="jordan.prestige@example.org",
        password="JordanPassword123!",
        role=ROLE_USER,
        member_id=m1,
        must_change_password=0,
    )

    # 5. Subscriptions
    sub1 = create_subscription(
        db,
        plan_id=3,  # Family Standard: $80/mo
        primary_member_id=m1,
        signup_staff_id=1,
        start_date="2026-10-01",
        billing_frequency="monthly",
        member_ids=[m1, m2],
    )
    sub2 = create_subscription(
        db,
        plan_id=1,  # Basic Individual: $50/mo
        primary_member_id=m3,
        signup_staff_id=2,
        start_date="2026-10-01",
        billing_frequency="monthly",
        member_ids=[m3],
    )

    # Invoices & Payments
    inv1 = generate_invoice(
        db,
        sub1["subscription_id"],
        period_start="2026-10-01",
        period_end="2026-10-31",
        issued_date="2026-10-01",
        due_date="2026-10-10",
    )
    record_payment(
        db,
        inv1["invoice_id"],
        recorded_by_staff_id=1,
        payment_at="2026-10-05T12:00:00Z",
        amount_cents=8000,
        payment_method="card",
        payment_result="success",
        transaction_reference="SIM-PAY-1001",
    )

    inv2 = generate_invoice(
        db,
        sub1["subscription_id"],
        period_start="2026-11-01",
        period_end="2026-11-30",
        issued_date="2026-11-01",
        due_date="2026-11-20",
    )
    record_payment(
        db,
        inv2["invoice_id"],
        recorded_by_staff_id=2,
        payment_at="2026-11-04T10:00:00Z",
        amount_cents=4000,  # Partial payment
        payment_method="cash",
        payment_result="success",
        transaction_reference="CASH-REC-1002",
    )

    inv3 = generate_invoice(
        db,
        sub2["subscription_id"],
        period_start="2026-10-01",
        period_end="2026-10-31",
        issued_date="2026-10-01",
        due_date="2026-10-10",  # Overdue
    )

    # Attendance
    db.execute(
        "INSERT INTO CheckIns (member_id, recorded_by_staff_id, checkin_at, checkout_at) "
        "VALUES (?, 1, '2026-10-15T08:00:00Z', '2026-10-15T09:30:00Z')",
        (m1,),
    )
    db.execute(
        "INSERT INTO CheckIns (member_id, recorded_by_staff_id, checkin_at, checkout_at) "
        "VALUES (?, 1, '2026-10-20T14:00:00Z', '2026-10-20T15:15:00Z')",
        (m1,),
    )
    db.execute(
        "INSERT INTO CheckIns (member_id, recorded_by_staff_id, checkin_at, checkout_at) "
        "VALUES (?, 2, '2026-11-16T10:00:00Z', NULL)",
        (m3,),
    )
    db.commit()

    # Change requests
    req1 = submit_membership_request(
        db,
        sub1["subscription_id"],
        requested_by_member_id=m1,
        request_type="upgrade",
        requested_plan_id=4,  # Family Plus
        reason="Upgrading our family plan to invite extended relatives.",
        submitted_at="2026-11-16T11:00:00Z",
    )

    db.commit()
    db.close()

    app = create_app(database_path=db_path)
    chrome_bin = Path.home() / ".cache/ms-playwright/chromium-1254/chrome-linux64/chrome"
    css_abs = (repo_root / "static" / "style.css").as_uri()

    # 1. Admin Reports Overview Screenshot
    admin_client = app.test_client()
    with admin_client.session_transaction() as sess:
        sess["user_id"] = 1
        sess["username"] = "admin_morgan"
        sess["role"] = "admin"
        sess["staff_id"] = 1
        sess["_csrf_token"] = "csrf_token_secret"

    res_reports = admin_client.get("/reports")
    html_reports = res_reports.data.decode("utf-8").replace('/static/style.css', css_abs)
    temp_reports_html = Path("/tmp/screenshot_reports.html")
    temp_reports_html.write_text(html_reports, encoding="utf-8")

    subprocess.run([
        str(chrome_bin),
        "--headless",
        "--no-sandbox",
        "--disable-gpu",
        f"--screenshot={screenshot_reports}",
        "--window-size=1280,1200",
        temp_reports_html.as_uri(),
    ], check=True)
    print(f"Captured: {screenshot_reports} ({screenshot_reports.stat().st_size} bytes)")

    # 2. Member Portal Request Form Screenshot
    member_client = app.test_client()
    with member_client.session_transaction() as sess:
        sess["user_id"] = 2
        sess["username"] = "jordan_user"
        sess["role"] = "user"
        sess["member_id"] = m1
        sess["_csrf_token"] = "csrf_token_secret"

    res_portal_req = member_client.get(f"/portal/subscriptions/{sub1['subscription_id']}/request")
    html_portal_req = res_portal_req.data.decode("utf-8").replace('/static/style.css', css_abs)
    temp_portal_req_html = Path("/tmp/screenshot_portal_req.html")
    temp_portal_req_html.write_text(html_portal_req, encoding="utf-8")

    subprocess.run([
        str(chrome_bin),
        "--headless",
        "--no-sandbox",
        "--disable-gpu",
        f"--screenshot={screenshot_portal_req}",
        "--window-size=1280,950",
        temp_portal_req_html.as_uri(),
    ], check=True)
    print(f"Captured: {screenshot_portal_req} ({screenshot_portal_req.stat().st_size} bytes)")

    # 3. Staff Request Review Screenshot
    res_req_review = admin_client.get(f"/subscriptions/requests/{req1['request_id']}")
    html_req_review = res_req_review.data.decode("utf-8").replace('/static/style.css', css_abs)
    temp_req_review_html = Path("/tmp/screenshot_req_review.html")
    temp_req_review_html.write_text(html_req_review, encoding="utf-8")

    subprocess.run([
        str(chrome_bin),
        "--headless",
        "--no-sandbox",
        "--disable-gpu",
        f"--screenshot={screenshot_req_review}",
        "--window-size=1280,1100",
        temp_req_review_html.as_uri(),
    ], check=True)
    print(f"Captured: {screenshot_req_review} ({screenshot_req_review.stat().st_size} bytes)")

    # 4. Staff Requests Directory Screenshot
    res_req_dir = admin_client.get("/subscriptions/requests")
    html_req_dir = res_req_dir.data.decode("utf-8").replace('/static/style.css', css_abs)
    temp_req_dir_html = Path("/tmp/screenshot_req_dir.html")
    temp_req_dir_html.write_text(html_req_dir, encoding="utf-8")

    subprocess.run([
        str(chrome_bin),
        "--headless",
        "--no-sandbox",
        "--disable-gpu",
        f"--screenshot={screenshot_req_dir}",
        "--window-size=1280,950",
        temp_req_dir_html.as_uri(),
    ], check=True)
    print(f"Captured: {screenshot_req_dir} ({screenshot_req_dir.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
