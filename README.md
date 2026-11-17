# Prestige Fitness

**Group:** Prestige Worldwide  
**Course:** CSC 4402 — Introduction to Database Management Systems, Fall 2026

A single-location fictional gym membership database project. The planned system supports member records, individual and family subscriptions, simulated billing, employee signup commissions, manager-reviewed member requests, and attendance. See [project scope](docs/scope-and-workflows.md) and [entity specification](docs/entity-attribute-specification.md).

## Current status

**Issue #26 (Secure Authentication & Access Control):** Full role-based authentication and session authorization are now active across the Flask application. Unauthenticated visitors are redirected to `/login`. Three distinct account roles (**Admin**, **Staff**, and **User**) enforce strict server-side permissions:
- **Admin:** Full access to all staff modules, user account management (`/admin/users`, `/admin/users/new`), and system security settings (`/admin/settings`).
- **Staff:** Access to member profiles, subscription directory, billing invoices, and attendance workflows. Cannot access admin user management or administrative settings.
- **User (Member):** Access to self-service member portal (`/portal`), including personal profile, subscriptions, billing history, and visit check-ins. Cross-account data access is strictly prevented.

All state-changing operations are protected by anti-CSRF tokens. Password hashes use Werkzeug `scrypt`. Sessions are signed with persistent secret keys and hardened for HTTPS / Cloudflare Tunnel deployment.

## Requirements

- Python 3 and `venv` support, with `pip`
- Git for cloning
- Browser to view the local starter page
- SQLite comes with Python's standard `sqlite3` module; no database server is required.

Check your Python installation with `python3 --version`. Verify dependency compatibility on the environment you use; Python 3.11+ is a reasonable development target, but the project's actual server interpreter has not been verified.

## Setup (SkyNet Ubuntu shell or other Linux/macOS terminal)

If the project already exists locally, fetch and switch to the GitHub version; do **not** overwrite uncommitted local files.

For a fresh checkout:

```bash
git clone https://github.com/scotty2hottyy/Prestige-Fitness.git
cd Prestige-Fitness
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

## Run

```bash
python app.py
```

Open `http://127.0.0.1:5000/` **on the same host**. `PRESTIGE_HOST` and `PRESTIGE_PORT` can override host and port (defaults: `127.0.0.1` and `5000`). By default the application only listens on loopback and is not exposed on the LAN.

To view the SkyNet-hosted site from your Mac without opening the service to the entire network, use an SSH tunnel from the **Mac terminal**:

```bash
ssh -L 5000:127.0.0.1:5000 scott@skynetserver
```

Then use `http://127.0.0.1:5000/` on the Mac. The SSH hostname must resolve from the Mac; otherwise use the verified SSH host or IP. Stop the server with Ctrl+C.

## Secure Login & Authentication System

The application features a secure, multi-role authentication and authorization architecture with session management, CSRF protection, and server-side role enforcement.

### Account Roles & Permissions

| Capability | Admin | Staff | User (Gym Member) |
|---|:---:|:---:|:---:|
| Staff Overview & Database Totals (`/`) | Yes | Yes | No (403) |
| Member Directory & Search (`/members`) | Yes | Yes | No (403) |
| Register, Edit, Deactivate Members | Yes | Yes | No (403) |
| View Subscriptions & Rosters (`/subscriptions`) | Yes | Yes | Own only (`/portal/subscriptions`) |
| View Billing & Balances (`/billing`) | Yes | Yes | Own only (`/portal/billing`) |
| Record Check-In / Check-Out (`/attendance`) | Yes | Yes | No (403) |
| Personal Member Portal (`/portal`) | Yes | No | Yes (own records only) |
| Edit Personal Contact Info (`/portal/profile/edit`) | Yes | No | Yes (own record only) |
| User Account Management (`/admin/users`) | Yes | No (403) | No (403) |
| Provision New Accounts (`/admin/users/new`) | Yes | No (403) | No (403) |
| Administrative Settings (`/admin/settings`) | Yes | No (403) | No (403) |

- **Unauthenticated requests** to any protected route are automatically redirected to `/login` with a safe relative `next` redirect target.
- **Unauthorized requests** (e.g. Member attempting to view staff directory, or Staff attempting to view admin user management) display an accessible HTTP 403 access-denied page.
- **Cross-account data isolation:** Member portal endpoints strictly query by the authenticated `session['member_id']`. Members cannot inspect or manipulate other members' profile, subscription, invoice, or attendance records.

### Database Migration

Authentication adds the `UserAccounts` table without modifying the core ten gym schema tables. Apply migrations to any SQLite database:

```bash
# Migrate the application database:
python -m database.migrations --db database/prestige_fitness.db

# Or migrate the demo database:
python -m database.migrations --db database/demo.db
```

The migration runner is **atomic and safely recoverable**:
- Statements are executed sequentially within a single SQLite transaction using `db.execute()`, avoiding `executescript()`'s implicit commits that prevent rollbacks.
- If a migration statement fails, the entire migration script is rolled back, leaving no partial tables or corrupted states.
- Applied migrations are recorded in `SchemaMigrations` only upon successful commit.

### Demo Account Setup

Initial demonstration accounts for all three roles can be created using the demo account script. **Explicitly supplied passwords are required; public default passwords are never used:**

```bash
# Using CLI arguments:
python scripts/create_demo_users.py --db database/demo.db \
  --admin-password "YourAdminPassword123!" \
  --staff-password "YourStaffPassword123!" \
  --user-password "YourMemberPassword123!"

# Or using environment variables:
DEMO_ADMIN_PASSWORD="YourAdminPassword123!" \
DEMO_STAFF_PASSWORD="YourStaffPassword123!" \
DEMO_USER_PASSWORD="YourMemberPassword123!" \
python scripts/create_demo_users.py --db database/demo.db
```

**Demonstration Accounts Overview:**

| Role | Username | Email | Password Requirement | Linkage |
|---|---|---|---|---|
| **Admin** | `admin` | `admin@prestige.example` | Explicit (`--admin-password` or `DEMO_ADMIN_PASSWORD`) | Staff #1 (Manager) |
| **Staff** | `staff` | `staff3@prestige.example` | Explicit (`--staff-password` or `DEMO_STAFF_PASSWORD`) | Staff #3 (Front Desk) |
| **User (Member)** | `member` | `member001@prestige.example` | Explicit (`--user-password` or `DEMO_USER_PASSWORD`) | Member #1 (Gym Member) |

**Idempotence & Safety Invariant:**
Re-running `scripts/create_demo_users.py` on an already-seeded database will **never silently reset existing passwords or reactivate disabled accounts**. Existing accounts are safely preserved without modification.

*Note: Real passwords or private keys must never be committed to git. Plaintext passwords are never stored in the database; all credentials use Werkzeug `scrypt` hashing.*

### Temporary Passwords & Mandatory First-Login Password Changes

The application supports administrative temporary password provisioning and mandatory first-login password changes across all three account roles (Admin, Staff, and User):

1. **New Account Provisioning with Temporary Password:**
   - Administrators provisioning accounts at `/admin/users/new` can set an initial password and check **"Require password change on first login"** (enabled by default).
   - This sets `must_change_password = 1` in the database.
2. **Immediate First-Login Redirection & Feature Lockdown:**
   - When a user signs in with a temporary password, authentication succeeds, sets `session['must_change_password'] = True`, and immediately redirects the user to `/change-password`.
   - **Strict server-side feature lockdown:** An application-wide `before_request` hook intercepts all requests from users flagged with `must_change_password`. Access to any other application feature (`/`, `/members`, `/subscriptions`, `/billing`, `/attendance`, `/portal`, etc.) or state-changing submission is blocked and redirected to `/change-password`.
   - Only `/change-password`, `/logout`, and static assets remain accessible during lockdown.
   - The navigation sidebar is locked, showing only the "Change Password" destination and a logout button.
3. **Password Change & Difference Validation:**
   - The user must provide their current temporary password, a new permanent password, and confirmation.
   - **Requirement:** The new password must differ from the temporary password (`ValidationError` raised if identical).
   - Minimum length of 8 characters is enforced.
   - Upon successful change, `must_change_password` is set to `0` in the database and cleared in the active session, restoring full role-specific application access without requiring re-login.
4. **Administrative Temporary Password Resets:**
   - Administrators can reset any existing user's password to a temporary password via `/admin/users/<user_id>/reset-password`.
   - Resetting sets `must_change_password = 1` in the database, forcing the user to complete another password change upon their next sign-in.
   - Account status badges in `/admin/users` distinguish accounts with **Temporary** vs **Permanent** passwords.
5. **Non-Destructive Database Migration:**
   - Migration `database/migrations/002_temporary_passwords.sql` adds the `must_change_password` column with `DEFAULT 0` and `CHECK(must_change_password IN (0, 1))`.
   - All existing accounts, passwords, roles, and gym records are preserved without disruption.

### Security & HTTPS Deployment (Cloudflare Tunnel)

1. **Persistent Secret Key:** Set `PRESTIGE_SECRET_KEY` or `SECRET_KEY` in your environment (e.g. systemd service file or `.env`). If unset in local development, a secure keyfile (`.secret_key`, ignored by git) is automatically generated and retained across restarts.
2. **Session Cookie Hardening:**
   - `HttpOnly = True` prevents client-side script theft of session cookies.
   - `SameSite = Lax` protects against cross-site request forgery.
   - `PRESTIGE_COOKIE_SECURE = 1` enforces the `Secure` flag for HTTPS deployment.
3. **Cloudflare Tunnel Proxy Headers:** The application is wrapped in Werkzeug's `ProxyFix` middleware (`x_for=1, x_proto=1, x_host=1, x_prefix=1`), properly recognizing client IP and HTTPS termination from Cloudflare Tunnel headers.
4. **Anti-CSRF Protection:** All state-changing requests (`POST`, `PUT`, `DELETE`, `PATCH`) validate HMAC session CSRF tokens. Form submissions without a valid token are rejected with HTTP 400.
5. **Open Redirect Defense:** The login redirection parameter (`next`) is validated with `is_safe_redirect_url` to restrict redirects strictly to relative local paths.

## Member management interface (Issue #22)

On the local Flask server, open `/members`. Staff demonstration workflows now support:

- **Register:** `/members/new` provides a complete form for required name, date of birth and email, plus optional contact/address/emergency contact. After valid registration, redirect to the new profile.
- **Search:** `/members` uses the existing parameterized member search. Each displayed member ID links to their detail page; the checkbox includes inactive accounts.
- **View/edit:** `/members/<member_id>` displays a saved profile and links to `/members/<member_id>/edit`. Server-side validation uses `services.members.update_member`; duplicate emails, invalid dates, missing names and oversized input produce errors without changing the original record.
- **Deactivate:** An explicit confirmation and POST to `/members/<member_id>/deactivate` soft-deactivates an account. Existing subscriptions, billing records and history remain intact. Inactive profiles can still be viewed, but the demo form does not edit or reactivate them.

All form submissions use validated field allowlists, server-side domain checks, and an app-session anti-CSRF token. On app restart, the ephemeral local-demo session key changes and existing forms must be reloaded. Every database connection is closed, database queries use the existing parameterized member service, and GET does not create or seed a database. Unknown member IDs return 404; missing database setup returns 503.

**Authentication & Authorization:** All member management endpoints require an authenticated session and are restricted to Staff and Administrator accounts via server-side role-based access control. All state-changing form submissions validate session anti-CSRF tokens. Physical deletion is intentionally unsupported; the approved lifecycle uses deactivation instead.

Run focused tests:

```bash
python -m unittest discover -s tests -p 'test_member_interface.py' -v
```

**Browser verification evidence:** Visit `/members`, register a fictional member, edit its profile and then deactivate it. Capture screenshots showing the search results, editable form, saved profile and inactive status for the Issue #22 acceptance checklist. Automated tests cover these flows; no screenshots were claimed or created by the GitHub file commits.

## Subscription and family management interface (Issue #23)

Staff and administrators can manage subscriptions and household family rosters via `/subscriptions`:

- **Create Subscription:** `/subscriptions/new` provides a plan selection and enrollment form. Staff select from available membership plans (individual or family), select active primary members, attribute the signup staff employee, configure billing frequency (monthly or annual), start/end dates, auto-renewal, and optional initial family members.
- **Manage Subscription & Overview:** `/subscriptions/<subscription_id>` displays comprehensive subscription details:
  - Primary member details (name, member ID with link to profile, email, profile status)
  - Signup employee attribution (name, staff ID, role)
  - Membership plan details, family limits, billing frequency, and agreed snapshot price
  - Current subscription status badge (`pending`, `active`, `suspended`, `canceled`, `expired`)
  - Coverage dates, renewal status, and signup commission attribution
- **Family Roster Management:**
  - View full household roster including member names, family relationships (`spouse`, `child`, `other`), joined date, left date, and status.
  - **Add family member:** Enroll active gym members into a family plan roster with relationship attribution and effective joined date.
  - **Remove family member:** Record member departure with an effective left date. Historical records are strictly preserved. The primary subscription holder cannot be removed.
- **Family Limit Enforcement:**
  - Automatically enforces membership plan family-size limits (`max_members`) via existing business logic (`services.family_roster.add_family_member`).
  - Attempts to add members beyond plan capacity or onto individual plans are rejected with user-facing validation errors (`Plan capacity exceeded on YYYY-MM-DD` or `Roster additions require a family plan`).
- **Subscription Lifecycle & Status Updates:**
  - Authorized staff can update subscription statuses following approved state transitions (`pending` → `active`/`canceled`, `active` → `suspended`/`canceled`/`expired`, etc.).
  - Enforces prerequisite payment verification before activating pending subscriptions.
  - Cancellation automatically voids unearned pending commissions and disables auto-renewal while preserving access history.
- **Role-Based Access Control & Security:**
  - Restricted to Staff and Administrator roles via `@login_required` and `@role_required("admin", "staff")`.
  - Member portal users (`user` role) are forbidden (403) from accessing staff subscription management.
  - Unauthenticated visitors are redirected (302) to `/login`.
  - All form submissions enforce session anti-CSRF validation.

Run focused tests:

```bash
PYTHONPATH=. .venv/bin/pytest tests/test_subscription_interface.py -v
```

**Verification Evidence & Screenshots:**
- Plan selection and enrollment interface: `docs/screenshots/subscription_creation_form.png`
- Family limit enforcement with capacity error and attribution display: `docs/screenshots/subscription_family_limit_enforcement.png`

## Billing and payment management interface (Issue #24)

Staff and administrators can manage billing invoices, balances, and simulated payment transactions via `/billing`:

- **Billing Directory (`/billing`):**
  - Displays recent invoices with subscription ID, due date, total cents, paid cents, outstanding balance cents, derived status badge, and "Manage" action link.
  - Clear derived payment statuses: `UNPAID` (zero paid, before due date), `PARTIAL` (partially paid, before due date), `PAID` (fully settled, zero balance), `OVERDUE` (unsettled balance past due date), and `VOIDED` (canceled/voided invoice).
  - Action buttons: "Create simulated invoice" and "Record simulated payment".
  - Maintains 50 records per page database-level pagination with query count and page navigation controls.
- **Create Simulated Invoice (`/billing/invoices/new`):**
  - Allows staff to generate billing period invoices for active or pending subscriptions.
  - Automatically snapshots the agreed subscription price in integer cents.
  - Form validation enforces calendar billing period conventions (monthly/annual spanning complete period, 1st–28th start dates), issued date, and due date validation (`due_date >= issued_date`, `issued_date <= period_end`).
  - Enforces duplicate prevention and period non-overlap rules (`Billing period overlaps an existing invoice`).
  - Preselects subscription when navigating from subscription detail shortcut link.
- **Invoice Overview & Payment History (`/billing/invoices/<invoice_id>`):**
  - Displays full invoice breakdown: invoice ID, associated subscription (with link), primary member name and email (with profile link), billing period, frequency, issued date, due date, total amount, total paid, and outstanding balance.
  - **Payment History Table:** Chronological record of all payment attempts for the invoice, displaying payment ID, UTC timestamp, formatted amount, tender method, transaction reference, recording staff name and role, and result badge (`SUCCESS` / `FAILURE`).
  - **Embedded Payment Form:** Allows staff to quickly enter full or partial simulated payments directly on the invoice view while remaining balance is positive. Fully paid invoices display a completion notice.
- **Record Simulated Payment (`/billing/payments/new` and `/billing/invoices/<invoice_id>/pay`):**
  - Supports simulated payment recording with invoice selection (filtered to open invoices with balance > 0), payment amount in dollars/cents, tender method (`card`, `cash`, `bank_transfer`), payment date/timestamp, recording staff attribution, and payment result (`success` or `failure`).
  - **Partial Payments:** Supports partial amounts; recalculates remaining balance and updates invoice status to `PARTIAL`.
  - **Full Settlement:** Payments meeting the remaining balance reduce outstanding balance to `$0.00` and advance status to `PAID`. Overpayments exceeding balance are strictly rejected with HTTP 400.
  - **Failed Payment Handling:** Failed payment attempts are permanently recorded in the audit trail for staff visibility, but never alter outstanding debt or advance status.
  - **Commission Trigger:** The first successful payment on a subscription automatically transitions its pending signup commission to `earned` for the attributing signup employee.
- **Strict Security & Compliance:**
  - Prestige Fitness is strictly simulated and never collects or stores sensitive payment credentials.
  - Endpoints reject credit card numbers, CVVs, expiration dates, PANs, and security codes with HTTP 400.
- **Role-Based Access Control & Security:**
  - Restricted to Staff and Administrator roles via `@login_required` and `@role_required("admin", "staff")`.
  - Member portal users (`user` role) are forbidden (403) from accessing staff billing interfaces.
  - Unauthenticated visitors are redirected (302) to `/login`.
  - All form submissions enforce session anti-CSRF validation.
- **Subscription Management Integration:**
  - Recent invoices table on `/subscriptions/<subscription_id>` links directly to invoice detail and features a shortcut to create an invoice for that subscription.

Run focused tests:

```bash
PYTHONPATH=. .venv/bin/pytest tests/test_billing_interface.py -v
```

**Verification Evidence & Screenshots:**
- Invoice summary, partial payment, balance, payment history, and payment recording form: `docs/screenshots/billing_invoice_detail_and_payments.png`
- Simulated invoice creation form with subscription selection: `docs/screenshots/billing_invoice_creation.png`
- Billing directory with status badges and quick actions: `docs/screenshots/billing_directory.png`

## Administrative reports, member portal, and request management (Issue #26)

Staff, administrators, and gym members can manage operational reports, self-service membership changes, and managerial review workflows:

- **Administrative Reports (`/reports` & `/admin/reports`):**
  - **Executive KPI Cards:** Real-time summary statistics for active subscriptions, total enrolled members, collected revenue, outstanding balances, employee commissions, and total gym visits.
  - **Membership Plans & Active Subscriptions:** Plan performance breakdown (active subscriptions count, enrolled members count, agreed recurring value) and full active subscriptions table matching grading query Q1.
  - **Revenue & Invoices:** Plan-by-plan collected revenue breakdown matching Q4, total invoiced/collected/outstanding amounts, and open/overdue invoices table with 7-day grace period tracking matching Q3.
  - **Employee Signup Commissions:** Staff commission performance table (pending, earned, paid, voided, total) and detailed recent commission audit records.
  - **Attendance Statistics:** Check-in analytics (total visits, unique members, completed visits, open visits) and top attending members ranking matching Q5.
  - **Date Filter & Tabs:** Supports snapshot date filtering (`as_of=YYYY-MM-DD`) for historical audits and tabbed navigation (`overview`, `plans`, `financials`, `commissions`, `attendance`).
- **Role-Restricted Member Portal (`/portal`):**
  - Authenticated members (`role: user`) view only their own membership profile, active subscriptions, household roster, invoices, payment history, and check-in records.
  - Cross-account access is strictly prevented at the database and session layer.
  - **Member Change Request Submission (`/portal/subscriptions/<id>/request`):**
    - Primary account holders can submit plan changes (upgrade to higher-tier plan, downgrade to lower-tier plan, or cancellation of renewal).
    - Dependent family members and non-primary users are forbidden (403) from submitting change requests.
    - Validates against duplicate pending requests, identical plan selections, or requests on terminal subscriptions.
    - Real-time request tracking on `/portal/subscriptions` displaying status badges (`PENDING REVIEW`, `APPROVED`, `REJECTED`) and full request history.
- **Staff Request Management (`/subscriptions/requests` & `/subscriptions/requests/<id>`):**
  - Staff and administrators can view and manage all member-submitted change requests.
  - Filter by status (`all`, `pending`, `approved`, `rejected`) with database-level pagination (50 records per page).
  - Detailed request review page displaying primary member profile links, subscription details, plan comparisons, and household capacity validation (alerts if household roster exceeds destination plan capacity).
  - **Manager Authorization Enforcement:** Only active staff with the `manager` role are authorized to review and decide change requests; front-desk staff attempts are rejected with HTTP 400.
  - **Automated Lifecycle Processing:**
    - Approving an upgrade or downgrade schedules `pending_plan_id` and `pending_plan_effective_date = next_billing_date`.
    - Approving a cancellation disables `auto_renew = 0` while preserving paid-through gym access.
    - Rejecting a request updates request status to `rejected` without modifying the subscription.
  - **Scheduled Plan Application:** Staff can apply scheduled plan changes on their effective date via `/subscriptions/<id>/apply-plan`, atomically updating subscription agreed rates and generating the new period invoice.
- **Security & Access Control:**
  - Reports and staff request management are strictly restricted to Staff and Admin accounts (`@role_required("admin", "staff")`). Member users receive 403 Forbidden; unauthenticated requests redirect (302) to `/login`.
  - All state-modifying POST requests enforce session anti-CSRF token verification.

Run focused tests:

```bash
PYTHONPATH=. .venv/bin/pytest tests/test_admin_reports_and_portal.py -v
```

**Verification Evidence & Screenshots:**
- Operational and financial reports dashboard: `docs/screenshots/admin_reports_overview.png`
- Member portal subscription view and change request submission form: `docs/screenshots/member_portal_subscriptions_and_request.png`
- Manager request review interface with roster capacity check and decision form: `docs/screenshots/staff_request_management_review.png`
- Staff membership change requests directory: `docs/screenshots/staff_requests_directory.png`




## Database-Level Pagination

All four primary database tabs (**Members**, **Subscriptions**, **Billing**, and **Attendance**) feature server-side database-level pagination:

- **50 records per page:** Queries execute with SQL `LIMIT` and `OFFSET` to efficiently paginate large datasets without loading entire tables into memory.
- **Previous, Next, and Numbered Navigation:** Accessible pagination controls show the total record count and current page (e.g., `Page 1 of 4`) with numbered buttons and boundary handling.
- **Preserved Search Terms and Filters:** Search queries (`q`), filter toggles (`inactive`), and selected member contexts (`member_id`) are preserved across page changes.
- **Deterministic Sorting:** Queries enforce unique primary-key tie-breakers (`ORDER BY member_id ASC`, `ORDER BY s.subscription_id DESC`, `ORDER BY i.invoice_id DESC`, `ORDER BY c.checkin_at DESC, c.checkin_id DESC`) to prevent duplicate or omitted records between pages.
- **Resilient Boundary Handling:** Safely handles empty query results (`Page 1 of 1`), non-integer or negative page arguments (defaults to page 1), and page numbers exceeding the total count (clamps to the final page).

## Shared staff interface shell (Issue #21)

Launch with `python app.py`, then open the local Flask site. Five read-only pages share an accessible responsive layout, navigation, data tables, and validation messages:

| Page | URL | Current functionality |
|---|---|---|
| Overview | `/` | Totals for members, subscriptions, invoices, payment attempts, visits |
| Members | `/members` | Search by name, email or ID; optional inactive profiles; paginated at 50 records per page |
| Subscriptions | `/subscriptions` | Subscriptions directory with plans, status, and billing frequency; paginated at 50 records per page |
| Billing | `/billing` | Invoice totals, successful paid amounts and outstanding balances; paginated at 50 records per page |
| Attendance | `/attendance` | Member check-in, check-out, visit history, and member directory; paginated at 50 records per page |

**Database source:** The web application reads `database/prestige_fitness.db` by default or a selected path passed to `create_app(database_path=...)` for tests. It **never seeds, resets, or initializes** a database through GET requests. If no initialized database exists, the UI displays a setup notice or useful database error without writing data. For a disposable demo database in a standalone local Python launcher, construct `create_app(database_path="database/demo.db")` after generating the demo with the documented seed command; no setting or environment override is implied for `python app.py`.

Member search is the existing parameterized `services.members.search_members` operation, with a 100-character server-side limit, escaped output, and a maximum of 50 results. Page queries are fixed SQL with no user-interpolated table names, WHERE clauses or sort keys. No user-provided card/bank details are accepted or stored.

**Scope boundary:** These GET pages are **not authenticated** and must be used only for the local fictional database demo; do not expose the starter app publicly or connect it to actual member records. Member CRUD, subscription/family editing, payment entry, check-in forms and role-specific navigation belong to later issues. All POST requests to these read-only pages return 405. The five pages are a common shell, not five completed transactional interfaces.

Focused tests:

```bash
python -m unittest discover -s tests -p 'test_staff_layout.py' -v
```

## Test

With the virtual environment active, run the full test suite (211 automated tests):

```bash
python -m unittest discover -s tests -v
# Or with pytest:
pytest
```

Run focused authentication and security test suites:

```bash
# Authentication, password hashing, session handling, CSRF:
python -m unittest discover -s tests -p 'test_auth.py' -v

# Role restrictions & permission matrix enforcement:
python -m unittest discover -s tests -p 'test_role_restrictions.py' -v

# Cross-account data isolation & anti-IDOR tests:
python -m unittest discover -s tests -p 'test_member_isolation.py' -v
```

Tests cover the Flask placeholder page/CSS, schema constraints and connection/reset/index utilities. Schema tests use in-memory SQLite; connection tests use temporary isolated files. Neither modifies the real gym database.

To initialize an empty local database from the repository root:

```bash
python -c 'from database.connection import initialize_database; db=initialize_database(); print("Initialized database"); db.close()'
```

The initializer **rejects databases that already contain tables**. It never overwrites existing records. All application connections should use `database.connection.connect_database()`, which enables SQLite foreign-key enforcement on every connection. `transaction(db)` commits successful writes and rolls back on errors; avoid `executescript()` inside the transaction context.

A **destructive reset is only for an explicitly named, non-default development/test database**; the helper requires `confirm=True`, validates the ten-table schema and refuses to reset `database/prestige_fitness.db`. For example:

```bash
python -c 'from database.connection import reset_database; db=reset_database("/tmp/prestige_test.db", confirm=True); db.close()'
```

The specified test database must already exist and have exactly the ten expected tables. Reset **deletes all data in it**. Do not use the reset helper on real gym data. SQL-level constraints do not enforce business rules such as family capacity, commission earning, payment overages or manager approval; those remain for service implementation.

## Reproducible synthetic demonstration data (Issue #9)

From the repository root, with the virtualenv active:

```bash
python -m database.seed_demo --output database/demo.db --seed 4402
```

This creates a **new, local, ignored SQLite file** with 150 members, 4 plans, 8 staff, 100 subscriptions, 150 roster entries, 300 invoices, 295 payment attempts, 100 commissions, 30 requests and 1,000 completed visits. Data is **entirely fictional** with stable records (reference date October 31, 2026). It includes paid, partially paid, overdue, failed and unpaid billing cases; 90 monthly and 10 annual subscriptions; individual and family plan enrollment.

**Safety:** The generator refuses to overwrite an existing output file or the default application database `database/prestige_fitness.db`. If `database/demo.db` already exists, provide a different unused output filename. No live data is touched. To test repeatability, the automated suite creates separate temporary databases and compares their logical contents.

The schema remains the same ten approved tables. This is demo data only; service-level billing/check-in enforcement belongs to later issues.

## Five executable grading queries and verified results (Issues #10 & #28)

File: `database/grading_queries.sql`. Exactly five read-only SQL statements:

1. Active subscriptions (primary holder, plan, billing)
2. Current family rosters (primary holder and dependents)
3. Outstanding invoice balances and overdue/grace status
4. Collected revenue by plan (successful payments only)
5. Attendance totals per member, including members with zero visits

The queries execute against the **fixed October 31, 2026 demo snapshot** (`database/demo.db`, seed `4402`) to ensure 100% reproducible results; monetary values are returned as integer cents.

To generate the demonstration dataset and run the queries from the repository root:

```bash
python -m database.seed_demo --output database/demo.db --seed 4402
sqlite3 -header -column database/demo.db < database/grading_queries.sql
```

If `database/demo.db` already exists, **skip the seed command** (the generator refuses to overwrite it). If the `sqlite3` CLI is unavailable, statements execute via Python's `sqlite3` module.

Complete documentation, exact SQL statements, sample outcome tables (all 94 active subscriptions, 85 family roster rows, 50 overdue invoices, 4 plan revenue rows, and 150 member attendance records), and business-logic verification are recorded in [docs/grading-sql-queries.md](docs/grading-sql-queries.md).

Run the focused query verification test suite:

```bash
python -m unittest discover -s tests -p 'test_grading_queries.py' -v
# Or with pytest:
PYTHONPATH=. .venv/bin/pytest tests/test_grading_queries.py -v
```

## Database integrity and regression verification (Issue #11)

Run the complete isolated test suite from the repository root:

```bash
source .venv/bin/activate
python -m unittest discover -s tests -v
```

For the Issue #11 database-only regression checks:

```bash
python -m unittest discover -s tests -p 'test_database_regression.py' -v
```

`tests/test_database_regression.py` creates a fresh **temporary** database with the fixed 4402 seed. It checks all ten table counts and 17 foreign keys, SQLite integrity, unique/CHECK/FK rejection, primary holder and family capacity, the five SQL grading outputs, independent revenue/balance/attendance aggregation, and query behavior after reversible test mutations. The modifications are rolled back and the five original query results rechecked. The tests do not connect to or modify `database/demo.db` or the default application database.

## Member profile service (Issue #12)

`services/members.py` provides database-backed **create, get, search, update and deactivate** operations. It does not expose web routes or implement authentication.

- `create_member(db, first_name=..., last_name=..., date_of_birth=..., email=..., **contact)` returns the new integer member ID. New accounts start as `active`; registration date is set in UTC.
- `get_member(db, member_id)` returns an active or inactive member profile (or raises `MemberNotFoundError`).
- `search_members(db, query="", include_inactive=False, limit=100)` searches by name, email and exact member ID; results are capped at 500.
- `update_member(db, member_id, **changes)` edits validated name, DOB, contact and emergency fields, returning the updated profile. It cannot alter identity, registration timestamp or profile status.
- `deactivate_member(db, member_id)` marks the member `inactive` without deleting the member, subscriptions, invoices, payments or roster history; repeated calls are harmless.

Emails are lowercased/trimmed and unique case-insensitively, including across deactivated members. Birthdates must be real `YYYY-MM-DD` dates no later than the current UTC date. SQL values are parameterized. All write operations use the Issue #8 transaction helper and require a connection returned by `database.connection.connect_database`.

**Authorization boundary:** These functions are a storage layer, not secure user-facing APIs. Future Flask routes must enforce the approved staff/member role rules: members can update their own contact details, and staff can maintain profiles. Do not expose this service as an unrestricted web endpoint. This issue does **not** implement member deletion, subscriptions, authentication, or UI.

Run the focused tests (they use temporary databases only):

```bash
python -m unittest discover -s tests -p 'test_members.py' -v
```

## Subscription enrollment and lifecycle service (Issue #13)

`services/subscriptions.py` exposes database-backed `create_subscription`, `get_subscription`, `get_roster`, and `update_lifecycle`. It accepts a connection created by `database.connection.connect_database`; **it does not add Flask routes or authorization**.

`create_subscription(db, plan_id=..., primary_member_id=..., signup_staff_id=..., start_date="YYYY-MM-DD", billing_frequency="monthly"|"annual", member_ids=[...], end_date=None, auto_renew=True)`:

- Requires an available plan, active staff, active members, explicit primary holder in roster, valid inclusive start/end dates, and an individual or family roster within plan capacity.
- Rejects overlapping enrollments and duplicate roster IDs.
- Atomically creates the **pending** subscription, current member roster, and one **pending** signup commission credited to the signing staff member; failure rolls back all three.
- Copies monthly/annual plan price and commission amount into immutable historical signup records. Subsequent plan catalog updates do not change these existing amounts.
- A fixed end date requires auto-renewal off. Without a fixed end, enrollment can be open-ended.

`update_lifecycle(db, id, status=..., end_date=..., auto_renew=...)` permits validated status transitions: pending→active/canceled, active→suspended/canceled/expired, suspended→active/canceled/expired; canceled/expired are terminal. **Activation requires at least one recorded successful payment**. Ending or canceling cannot erase invoice or payment history, and turning off auto-renewal alone does not revoke paid-through access. This method does not change plans, approved request handling, invoice dates, paid-through accounting or eligibility; those belong to later issues.

`get_subscription` and `get_roster` provide lookup for existing subscriptions. Service consumers must enforce approved staff/manager permissions before calling any writes.

Run the focused isolated tests:

```bash
python -m unittest discover -s tests -p 'test_subscriptions.py' -v
```

## Family roster management (Issue #14)

`services/family_roster.py` provides transactional operations for existing family subscriptions:

- `add_family_member(db, subscription_id, member_id, joined_date="YYYY-MM-DD", relationship="spouse"|"child"|"other")` adds an active-profile household member within plan capacity and prevents overlapping membership in another subscription.
- `remove_family_member(db, subscription_id, member_id, left_date="YYYY-MM-DD")` closes the member's latest open roster interval. It **does not delete** that row; the specified date remains the final inclusive membership date.
- `roster_on_date(db, subscription_id, on_date="YYYY-MM-DD")` returns rows effective on a given day, including the primary account holder. Historical rows are still accessible through `get_roster` in `services/subscriptions.py`.

The primary account holder **cannot be removed** through roster operations, counts toward family plan capacity, and cannot be re-added as a dependent. The service counts future-dated members when validating capacity, permits a new enrollment only after the previous inclusive leave date, validates dates, and rolls back failed edits. An individual subscription does not accept additional members.

**Authorization and eligibility boundary:** These are database services intended for staff-managed roster changes. Future routes must enforce the approved roles. `roster_on_date` establishes *roster membership only*, not entry permission: subscription status, paid-through coverage and 7-day overdue grace must be checked by the later eligibility service. No current service bypasses overdue access restrictions.

Run focused isolated tests:

```bash
python -m unittest discover -s tests -p 'test_family_roster.py' -v
```

## Invoices and account balances (Issue #15)

`services/billing.py` adds three database-only operations: `generate_invoice`, `invoice_balance` and `subscription_balance`.

- `generate_invoice(db, subscription_id, period_start="YYYY-MM-DD", period_end="YYYY-MM-DD", issued_date="YYYY-MM-DD", due_date="YYYY-MM-DD")` creates one invoice for an **explicit inclusive monthly or annual period**, using the stored `Subscriptions.agreed_price_cents` integer-cents snapshot. An identical period request returns the existing invoice without changing its price, due date or payments. Overlapping periods, invalid dates, periods outside subscription start/end and new invoices after terminal status are rejected.
- `invoice_balance(db, invoice_id, as_of="YYYY-MM-DD")` calculates `paid_cents`, `balance_cents`, `outstanding_cents` and `display_status` from recorded payment attempts. Only successful payments count. Status precedence is **voided → paid → overdue → partial → unpaid**. An overdue partially paid invoice displays `overdue` while retaining its remaining cents balance; voided invoices have zero outstanding debt.
- `subscription_balance(db, subscription_id, as_of="YYYY-MM-DD")` aggregates outstanding amounts across nonvoided invoices. These are read-only calculations; the service does not execute or fabricate payments.

**Unresolved billing-date convention:** The approved design explicitly leaves month-end anniversaries and leap-day renewals open. To avoid silently choosing a convention, this issue supports full periods whose starts are on the 1st–28th; the 29th–31st are rejected until the team approves exact behavior. Callers must supply period boundaries rather than relying on an automatic renewal scheduler. A pending plan change must be applied before creating an invoice at or after its effective date; existing invoices are never retroactively recalculated. This does not change `paid_through_date`, commission status, or check-in eligibility, and does not implement payment entry.

Run its isolated tests:

```bash
python -m unittest discover -s tests -p 'test_billing.py' -v
```

## Simulated payment recording and history (Issue #16)

`services/payments.py` provides three storage-layer operations for the approved `Payments` table (no schema changes):

- `record_payment(db, invoice_id, recorded_by_staff_id=..., payment_at="YYYY-MM-DDTHH:MM:SSZ", amount_cents=..., payment_method="cash"|"card"|"bank_transfer", payment_result="success"|"failure", transaction_reference=None)` records a simulated attempt against a nonvoided invoice by an active employee. The amount must be a positive **integer number of cents**. Successful payments cannot exceed the remaining balance; attempted overpayments are rejected and rolled back. Failed attempts are stored in history but **do not reduce the balance**, even when their attempted amount exceeds the current balance.
- `get_payment(db, payment_id)` retrieves an individual attempt.
- `payment_history(db, invoice_id)` returns all successful and unsuccessful attempts chronologically. References, if provided, must be unique, short opaque identifiers; duplicate references are rejected rather than recording a second attempt.

No card numbers, bank account details, CVVs, credentials, or real payment processor requests are accepted or stored. Only the simulated method label is stored. This is **not** a live payment integration. Operations use database transactions; history is not edited or deleted. The subsequent commission issue handles earning the signup commission after first successful payment; paid-through accounting, subscription activation, role authorization and the web UI are not changed by this issue.

Run isolated tests:

```bash
python -m unittest discover -s tests -p 'test_payments.py' -v
```

## Signup commissions (Issue #17)

The `Subscriptions` signup service creates **exactly one** pending `Commissions` record in the same transaction as the new subscription and primary/family roster. The amount comes from the plan's signup commission rate, snapshotted in integer cents: **Basic $10 (1000), Premium $20 (2000), Family $35 (3500), Family Plus $50 (5000)**. A four-member family receives **one** commission, not four. It belongs to `signup_staff_id`, **not** whoever later records the payment.

The `services/commissions.py` helper `get_commission(db, subscription_id)` retrieves the record. The existing `services/payments.py` workflow now **atomically** changes that commission from `pending` to `earned` and sets `earned_at` when the **first successful simulated payment** is recorded against any of the subscription's invoices. A partial payment qualifies; failed payment attempts do not. Subsequent successful payments do not create another commission, change the original amount, or reset `earned_at`.

**Canceled signup policy:** Canceling a subscription **before any successful payment** changes an unearned `pending` commission to `voided`. A canceled signup that has already earned its commission **keeps** the commission `earned` (or `paid`) forever, as approved. Disabling automatic renewal by itself does **not** void the commission. Previously failed payment attempts remain in history. If a canceled account later pays an existing outstanding invoice, that payment is still recorded but its **voided signup commission is not revived**. Neither member deactivation nor later plan-price/rate changes overwrite the historical commission. This implementation makes no payroll transfer and does not implement refunds, payouts, paid-through accounting, or subscription access.

Future Flask routes still need to enforce staff/manager visibility; front-desk staff cannot view management commission reports. The helper routines are internal database operations; calling them directly is not a permission boundary.

Focused verification:

```bash
python -m unittest discover -s tests -p 'test_commissions.py' -v
```

## Primary-holder membership change requests (Issue #18)

`services/membership_requests.py` supplies three storage-layer functions:

- `submit_membership_request(db, subscription_id, requested_by_member_id=..., request_type="upgrade"|"downgrade"|"cancellation", submitted_at="YYYY-MM-DDTHH:MM:SSZ", requested_plan_id=..., reason=None)`: creates a **pending** request only when the requester is the subscription's **primary_member_id**. Cancellations must omit `requested_plan_id`; plan changes must specify a distinct available plan. Upgrade/downgrade is classified by the **current catalog prices** for the subscription billing frequency, without repricing the agreement until staff approval.
- `get_membership_request(db, request_id)`: reads a request in **pending**, **approved**, or **rejected** status, including the submitted timestamp and any review attribution.
- `list_membership_requests(db, subscription_id)`: returns all historical requests, ordered by submission time and ID. Approved/rejected requests are retained.

Only **one pending request** per subscription is permitted; a duplicate or conflicting request (e.g. simultaneous upgrade and cancellation) is rejected transactionally. Further requests are blocked when a prior approved plan change is already scheduled, when the subscription is canceled/expired, or when cancellation requests would disable renewal that is already off. Family dependents and unrelated members cannot submit requests for a primary holder. Submitting a request **never changes plan, pricing, status, renewal, access or commission state**.

**Scope:** Actual manager review, approval/rejection writes, review audit fields and applying a change to the subscription are reserved for **Issue #19**. The tests read example approved/rejected records but do not expose any member-facing approval operation. Future web routes must enforce role/identity selection; this is not production authentication.

Run isolated tests:

```bash
python -m unittest discover -s tests -p 'test_membership_requests.py' -v
```

## Manager review and subscription changes (Issue #19)

`services/membership_reviews.py` implements two database-layer operations using the existing ten-table schema:

- `review_membership_request(db, request_id, reviewed_by_staff_id=..., decision="approved"|"rejected", reviewed_at="YYYY-MM-DDTHH:MM:SSZ")` validates an **active manager** (`Staff.role='manager'`), and changes exactly one previously pending request to approved or rejected, with reviewer and review timestamp. A rejected request leaves the subscription unchanged. An approved upgrade/downgrade schedules `pending_plan_id` and `pending_plan_effective_date` using the recorded `Subscriptions.next_billing_date`. It **does not** immediately change the plan, price, invoices, or access. Approval is rejected without a valid future next billing date, if the destination plan is unavailable, or if the family roster would exceed plan capacity. A front-desk employee or inactive manager cannot approve/reject.
- `apply_scheduled_plan(db, subscription_id, effective_date="YYYY-MM-DD", period_end="YYYY-MM-DD", issued_date="YYYY-MM-DD", due_date="YYYY-MM-DD")` atomically changes the plan and agreed price **on the exact approved next billing date**, creates the first invoice for that new full monthly/annual inclusive period at the destination plan's then-current price, clears the scheduled change, and moves `next_billing_date` to the day after the new invoice ends. The operation rejects conflicting periods, invalid dates, unavailable plans, or insufficient roster seats, and rolls back every write on failure. Earlier invoices, original signup staff attribution, and the original signup commission remain unchanged. The 29th–31st billing-date convention is still unresolved and blocked by the existing billing-period validator.

**Cancellation approval** sets `auto_renew=0` but does not immediately change `subscription_status`, `paid_through_date`, existing payment debt or commission state; already-paid access is not revoked solely for cancellation. This intentionally differs from immediate terminal status cancellation, which is a separate lifecycle operation. Future renewal billing must respect `auto_renew`.

**Role boundary:** These functions validate staff role and ID in the database, but are not an authentication system. Future Flask routes must enforce simulated login identity/roles before passing a staff ID. Full payment, access eligibility, and renewal schedulers remain outside this issue.

Run focused tests:

```bash
python -m unittest discover -s tests -p 'test_membership_reviews.py' -v
```

## Check-in eligibility and attendance (Issue #20)

`services/attendance.py` adds `checkin_eligibility(db, member_id, on_date="YYYY-MM-DD")`, `record_checkin(db, member_id, recorded_by_staff_id=..., checkin_at="YYYY-MM-DDTHH:MM:SSZ")`, `record_checkout(db, checkin_id, recorded_by_staff_id=..., checkout_at="YYYY-MM-DDTHH:MM:SSZ")`, `get_checkin(db, checkin_id)`, and `attendance_history(db, member_id)`.

Admission requires an active member profile; membership in the subscription's primary/family roster on that **inclusive** date; active subscription status within its start/end dates; and **paid_through_date covering that day**. A suspended or expired subscription is denied. Turning off `auto_renew` (including after approved cancellation) does **not** by itself remove already-paid access. Previously closed roster entries and expired coverage do not grant access.

**Overdue policy:** An outstanding invoice does not block entry through its due date or its next **seven full calendar grace days**. An unresolved positive balance blocks starting the **eighth day after due_date** (due November 10 → allowed through November 17; denied November 18), even for a partially paid invoice. Failed payments do not reduce balances; voided invoices do not contribute debt. Settling the balance removes that restriction, subject to other eligibility checks. No staff/manager override is permitted.

**Outstanding policy decision:** The design does not specify never-paid initial signup access or when `paid_through_date` advances after partial/full payment. To avoid inventing access entitlement, this service requires **an explicit valid paid-through date**, even within invoice grace, and never automatically modifies it. This conservative behavior requires owner approval or a later revision before a complete end-user workflow is claimed. This service also does not automatically transition subscription status to active after payment.

Check-in and check-out require an active recording employee, use database transactions, and reject duplicate open visits, reverse timestamps or repeated checkout. Historical attendance is retained when a member deactivates. Staff roles and member identity still require enforcement by future Flask routes, not production authentication.

Run isolated tests:

```bash
python -m unittest discover -s tests -p 'test_attendance.py' -v
```

## Repository layout

```text
app.py                     Flask app factory and placeholder / route
requirements.txt           Minimal Flask dependency
templates/index.html       Placeholder homepage
static/style.css           Minimal styling
services/__init__.py       Business service package
services/members.py        Member-profile CRUD and logical deactivation
services/subscriptions.py  Subscription signup, roster, commission and lifecycle
services/family_roster.py  Dated family seat and roster changes
services/billing.py        Idempotent invoices and derived account balances
services/payments.py       Simulated payment attempts and payment history
services/commissions.py    Signup commission earning and cancellation handling
services/membership_requests.py Primary-holder change request submission/history
services/membership_reviews.py  Manager review and scheduled plan changes
services/attendance.py        Check-in eligibility and attendance history
database/schema.sql         10-table SQLite schema and lookup indexes
database/connection.py      Connection, transaction, init and safe reset helpers
database/seed_demo.py       Reproducible synthetic-data generator
database/grading_queries.sql Five executable grading SQL statements
database/.gitkeep          Directory reserved for local SQLite file
tests/test_app.py          Flask smoke tests
tests/test_schema.py       SQLite schema constraint tests
tests/test_connection.py   SQLite lifecycle, FK and index tests
tests/test_seed_demo.py    Seed counts, reproducibility and business-case checks
tests/test_grading_queries.py Five-query integration tests
tests/test_database_regression.py SQL integrity and rollback regression suite
tests/test_members.py       Member-profile CRUD and history retention tests
tests/test_subscriptions.py Subscription enrollment and lifecycle tests
tests/test_family_roster.py Family capacity, overlap and historical roster tests
tests/test_billing.py       Invoice generation, idempotence and balance tests
tests/test_payments.py      Payment partial/full/failure and overpay tests
tests/test_commissions.py   Commission snapshots, earning and cancel-policy tests
tests/test_membership_requests.py Primary-holder and conflict request tests
tests/test_membership_reviews.py Manager approvals, scheduled changes and rollback tests
tests/test_attendance.py      Grace periods, roster dates, paid access and check-out tests
docs/                      Project requirements, ER and schema documentation
scripts/setup-milestones.sh Milestone helper script
```

The local SQLite database will eventually live in `database/` and is ignored by Git during development; the final populated demonstration database will be packaged for submission separately.

## Collaboration

GitHub is the source of truth. Issues stay unassigned until a team member chooses to work on one. Use short-lived branches and PRs when practical, and avoid unrelated changes to approved database architecture.

## Submission

The assignment requires a PDF report and code ZIP containing the database, application, tests, and instructions. Later issues will produce those artifacts. The assignment file has an inconsistent year on its deadline; confirm the due date with the instructor.
