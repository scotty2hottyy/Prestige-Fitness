# Prestige Fitness

**Group:** Prestige Worldwide  
**Course:** CSC 4402 — Introduction to Database Management Systems, Fall 2026

A single-location fictional gym membership database project built with Flask and SQLite. The application supports member records, individual and family subscriptions, simulated billing, employee signup commissions, manager-reviewed member requests, and attendance. All demonstration data is fictional; payments are simulated. See [project scope](docs/scope-and-workflows.md) and [entity specification](docs/entity-attribute-specification.md).

## Current status

Role-based authentication and session authorization are active across the Flask application. Unauthenticated visitors are redirected to `/login`. Three account roles (**Admin**, **Staff**, and **User**) define server-side permissions:

- **Admin:** Full access to all staff modules, user account management (`/admin/users`, `/admin/users/new`), and system security settings (`/admin/settings`).
- **Staff:** Access to member profiles, subscription directory, billing invoices, and attendance workflows. Cannot access admin user management or administrative settings.
- **User (Member):** Access to self-service member portal (`/portal`), including personal profile, subscriptions, billing history, and attendance history. Cross-account data access is restricted to the authenticated member's records.

All state-changing operations are protected by anti-CSRF tokens. Password hashes use Werkzeug `scrypt`. Sessions are signed with persistent secret keys; secure cookies can be enabled for HTTPS deployment.

## Requirements

- Python **3.11 or newer** is the recommended setup target, with `pip`, `venv`, `sqlite3`, and `hashlib.scrypt` available. The source uses Python 3.10+ syntax; the setup and tests have been verified on Linux with Python 3.11 and 3.14. Other interpreter/platform combinations are not directly verified here.
- [Git](https://git-scm.com/downloads) for cloning and a web browser for the local application.
- [Python installers](https://www.python.org/downloads/) for Windows and macOS. On Windows, install the Python launcher (`py`) and enable the installer option to add Python to PATH. On macOS, ensure `python3` selects your installed interpreter.
- On Linux, install Python, pip, and venv support through your distribution's package manager. Debian/Ubuntu package names are `python3`, `python3-pip`, and `python3-venv`; other distributions may bundle them differently.
- SQLite is accessed through Python's standard `sqlite3` module; no database server is required. The separate `sqlite3` command-line program is optional, used only to display grading query results.

`requirements.txt` declares `Flask>=3.0,<4.0`; pip installs Flask's dependencies, including Werkzeug. Automated tests use Python's built-in `unittest`, so no separate test package is required. Dependencies are version ranges rather than a lockfile; installed versions can vary.

## Installation and local demonstration

Choose the instructions for your operating system. Run commands one at a time, stopping if a command fails. After cloning, run all project commands from the repository root with the virtual environment active. For an existing checkout, skip cloning and preserve any uncommitted work.

The seed command **initializes the ten-table schema and populates it** in `database/demo.db`; do not initialize that file separately. Migrations then add authentication tables and the temporary-password field. If `database/demo.db` already exists, skip seeding only if it is the intended demonstration database, or use an unused filename consistently in every seed, migration, account, and launch command. The generator never overwrites an existing file.

Account setup prompts for three locally chosen passwords (at least eight characters each); input is hidden and is not included in shell history. Remember these passwords for the `admin`, `staff`, and `member` accounts. There are no public default passwords. Re-running account setup preserves existing credentials and account status.

### Windows 10/11 — PowerShell

Use PowerShell, not Command Prompt or Git Bash, for this section. Check that `py -3 --version` reports a recommended Python version. If you have multiple installations, select one explicitly, for example `py -3.11 -m venv .venv`.

```powershell
git --version
py -3 --version
git clone https://github.com/scotty2hottyy/Prestige-Fitness.git
cd Prestige-Fitness
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
$env:PYTHONUTF8 = '1'
python -m database.seed_demo --output database/demo.db --seed 4402
python -m database.migrations --db database/demo.db
python -c "from getpass import getpass; from pathlib import Path; from scripts.create_demo_users import seed_demo_users; seed_demo_users(Path('database/demo.db'), admin_password=getpass('Admin password: '), staff_password=getpass('Staff password: '), user_password=getpass('Member password: '), verbose=False); print('Demo accounts ready.')"
python -m flask --app "app:create_app('database/demo.db')" run --host 127.0.0.1 --port 5000
```

If PowerShell blocks `Activate.ps1`, allow locally generated scripts for the current session, then retry activation before continuing:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy RemoteSigned
.\.venv\Scripts\Activate.ps1
```

If an organization policy prevents activation, use `.\.venv\Scripts\python.exe` in place of `python` for all remaining commands and skip `deactivate`; activation is optional when the interpreter path is explicit. `PYTHONUTF8` enables UTF-8 output for migration messages on Windows.

Keep the server terminal running. In a second PowerShell window, open the login page:

```powershell
Start-Process 'http://127.0.0.1:5000/login'
```

Stop the server with **Ctrl+C**, then run the tests in the original activated terminal:

```powershell
python -m unittest discover -s tests -v
deactivate
```

### macOS — Terminal (zsh or bash)

```sh
git --version
python3 --version
git clone https://github.com/scotty2hottyy/Prestige-Fitness.git
cd Prestige-Fitness
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m database.seed_demo --output database/demo.db --seed 4402
python -m database.migrations --db database/demo.db
python -c "from getpass import getpass; from pathlib import Path; from scripts.create_demo_users import seed_demo_users; seed_demo_users(Path('database/demo.db'), admin_password=getpass('Admin password: '), staff_password=getpass('Staff password: '), user_password=getpass('Member password: '), verbose=False); print('Demo accounts ready.')"
python -m flask --app "app:create_app('database/demo.db')" run --host 127.0.0.1 --port 5000
```

Keep the server terminal running. In a second Terminal window, open the login page:

```sh
open 'http://127.0.0.1:5000/login'
```

Stop the server with **Ctrl+C**, then run the tests in the original activated terminal:

```sh
python -m unittest discover -s tests -v
deactivate
```

### Linux — Terminal (bash)

```sh
git --version
python3 --version
git clone https://github.com/scotty2hottyy/Prestige-Fitness.git
cd Prestige-Fitness
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m database.seed_demo --output database/demo.db --seed 4402
python -m database.migrations --db database/demo.db
python -c "from getpass import getpass; from pathlib import Path; from scripts.create_demo_users import seed_demo_users; seed_demo_users(Path('database/demo.db'), admin_password=getpass('Admin password: '), staff_password=getpass('Staff password: '), user_password=getpass('Member password: '), verbose=False); print('Demo accounts ready.')"
python -m flask --app "app:create_app('database/demo.db')" run --host 127.0.0.1 --port 5000
```

Keep the server terminal running. In a second terminal on a Linux desktop, open the login page:

```sh
xdg-open 'http://127.0.0.1:5000/login'
```

If `xdg-open` is unavailable, enter the URL manually in a browser on the same computer. A headless terminal has no graphical browser to open.

Stop the server with **Ctrl+C**, then run the tests in the original activated terminal:

```sh
python -m unittest discover -s tests -v
deactivate
```

### Returning to the application and troubleshooting

In a new terminal, enter the repository directory, reactivate `.venv` using your platform's activation command, and repeat the Flask launch command. Do not reseed on every launch. Log in at `/login`: `admin` and `staff` reach the staff overview, and `member` reaches `/portal`.

- **Database selection:** The documented Flask command passes `database/demo.db` to `create_app`. Running `python app.py` instead selects `database/prestige_fitness.db`; there is no database-path environment override. Keep the seed, migration, account, and launch paths consistent.
- **Missing tables or login accounts:** Complete seeding, migration, and account provisioning in that order. Starting Flask does not initialize or seed a database.
- **Port already in use:** Change `--port 5000` to an available port such as `--port 5001`, and use the same port in the browser URL. `PRESTIGE_HOST` and `PRESTIGE_PORT` apply only to `python app.py`; the documented Flask CLI uses `--host` and `--port`.
- **Local HTTP login:** Leave `PRESTIGE_COOKIE_SECURE` unset or set to `0` for this loopback HTTP demo. Set it to `1` only with HTTPS, or browsers will not return the session cookie over HTTP.
- **Fixed demonstration date:** Seeded data represents October 31, 2026. Live pages use current dates, so historical subscriptions may no longer admit check-ins. The grading queries retain their fixed reference date and reproducible results.

Only the Linux workflow and Python tests were executed directly for this documentation update. Windows PowerShell and macOS commands were reviewed separately but require native-platform verification; graphical browser-opening commands were not exercised in the headless validation environment. See the official [virtual environment documentation](https://docs.python.org/3/library/venv.html) and [Flask CLI documentation](https://flask.palletsprojects.com/en/stable/cli/) for activation and app-factory syntax.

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

Authentication adds `UserAccounts` and the migration tracker `SchemaMigrations` without modifying the core ten gym schema tables. After initializing the core schema, apply pending migrations to the same database used by the application (the command is identical in PowerShell and Unix shells):

```bash
python -m database.migrations --db database/demo.db
```

The migration runner is **atomic and safely recoverable**:
- Statements are executed sequentially within a single SQLite transaction using `db.execute()`, avoiding `executescript()`'s implicit commits that prevent rollbacks.
- If a migration statement fails, the entire migration script is rolled back, leaving no partial tables or corrupted states.
- Applied migrations are recorded in `SchemaMigrations` only upon successful commit.

### Demo Account Setup

The platform setup commands call `seed_demo_users` from `scripts/create_demo_users.py` with hidden password prompts. The script also accepts `--admin-password`, `--staff-password`, and `--user-password`, or the environment variables below. Prefer the interactive prompts for local setup to keep passwords out of shell history. **Explicitly supplied passwords are required; public default passwords are never used.**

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

### Security and provider-independent deployment

The local Flask server is for development and demonstration. For a hosted deployment, use a production WSGI server compatible with the target operating system and HTTPS termination. WSGI server packages are not included in `requirements.txt`. Configure the WSGI application through `app:create_app` with the intended database path, or use `app:app` for the default `database/prestige_fitness.db`. Provision the schema and accounts explicitly before serving traffic.

1. **Persistent secret key:** Supply a strong, stable `PRESTIGE_SECRET_KEY` (or `SECRET_KEY`) through the process environment or deployment secret store. If unset, local development creates `.secret_key` (ignored by Git) and reuses it when readable. Ensure the directory is writable for persistence; keep the same key across workers. Do not commit keys or passwords. A `.env` file alone is insufficient: `python-dotenv` is not a declared dependency, and `python app.py` does not explicitly load one.
2. **Session cookies:** `HttpOnly=True` prevents JavaScript from reading the cookie, and `SameSite=Lax` limits cross-site sending. Set `PRESTIGE_COOKIE_SECURE=1` for HTTPS. These settings supplement the application's CSRF validation.
3. **Trusted proxy boundary:** `ProxyFix` trusts one forwarded value for each of `X-Forwarded-For`, `X-Forwarded-Proto`, `X-Forwarded-Host`, and `X-Forwarded-Prefix`. The deployment must match that trust model: restrict direct backend access and have the trusted proxy overwrite forwarded headers. Do not assume arbitrary incoming headers are trustworthy.
4. **CSRF protection and redirects:** State-changing requests (`POST`, `PUT`, `DELETE`, `PATCH`) compare supplied tokens to session tokens using constant-time comparison; missing or invalid tokens return HTTP 400. Login `next` redirects are limited to safe relative local paths.
5. **Database and account protection:** Keep SQLite files and `.secret_key` outside publicly served static files, restrict filesystem access, back up the database, and apply migrations deliberately. This academic demo uses fictional records and simulated payments; review its authorization and operational requirements before considering real data.

For HTTPS deployments, set the cookie flag in the shell that starts the server:

```powershell
# Windows PowerShell
$env:PRESTIGE_COOKIE_SECURE = '1'
```

```sh
# macOS / Linux
export PRESTIGE_COOKIE_SECURE=1
```

## Member management interface (Issue #22)

On the local Flask server, open `/members`. Staff demonstration workflows now support:

- **Register:** `/members/new` provides a complete form for required name, date of birth and email, plus optional contact/address/emergency contact. After valid registration, redirect to the new profile.
- **Search:** `/members` uses the existing parameterized member search. Each displayed member ID links to their detail page; the checkbox includes inactive accounts.
- **View/edit:** `/members/<member_id>` displays a saved profile and links to `/members/<member_id>/edit`. Server-side validation uses `services.members.update_member`; duplicate emails, invalid dates, missing names and oversized input produce errors without changing the original record.
- **Deactivate:** An explicit confirmation and POST to `/members/<member_id>/deactivate` soft-deactivates an account. Existing subscriptions, billing records and history remain intact. Inactive profiles can still be viewed, but the demo form does not edit or reactivate them.

All form submissions use validated field allowlists, server-side domain checks, and an app-session anti-CSRF token. The signing key persists across restarts when the configured environment key or local keyfile is retained. Reload forms after a session expires or the key changes. Every database connection is closed, database queries use the existing parameterized member service, and GET does not create or seed a database. Unknown member IDs return 404; missing database setup returns 503.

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
python -m unittest discover -s tests -p 'test_subscription_interface.py' -v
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
python -m unittest discover -s tests -p 'test_billing_interface.py' -v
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
  - **Manager Attribution Validation:** The review service requires the selected reviewer to be active staff with the `manager` role; selecting a front-desk reviewer returns HTTP 400. The current route accepts that reviewer ID from the form, so this validation does not itself establish that the signed-in account is the selected manager.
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
python -m unittest discover -s tests -p 'test_admin_reports_and_portal.py' -v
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

Launch with the platform-specific Flask command above, then log in as `admin` or `staff`. Five primary sections share an accessible responsive layout, navigation, data tables, and validation messages:

| Page | URL | Current functionality |
|---|---|---|
| Overview | `/` | Totals for members, subscriptions, invoices, payment attempts, visits |
| Members | `/members` | Search by name, email or ID; optional inactive profiles; paginated at 50 records per page |
| Subscriptions | `/subscriptions` | Subscriptions directory with plans, status, and billing frequency; paginated at 50 records per page |
| Billing | `/billing` | Invoice totals, successful paid amounts and outstanding balances; paginated at 50 records per page |
| Attendance | `/attendance` | Member check-in, check-out, visit history, and member directory; paginated at 50 records per page |

**Database source:** The web application reads `database/prestige_fitness.db` by default or a selected path passed to `create_app(database_path=...)`. The setup commands explicitly select `database/demo.db`. The application **never seeds, resets, or initializes** a database through GET requests; complete the setup before logging in.

Member search is the existing parameterized `services.members.search_members` operation, with a 100-character server-side limit, escaped output, and a maximum of 50 results. Page queries are fixed SQL with no user-interpolated table names, WHERE clauses or sort keys. No user-provided card/bank details are accepted or stored.

**Access and workflows:** These sections require authentication and Staff or Admin permissions. Their forms support member registration and editing, subscription/family management, simulated payments, and attendance as described above. The User role accesses its own data through the separate member portal.

Focused tests:

```bash
python -m unittest discover -s tests -p 'test_staff_layout.py' -v
```

## Test

From the repository root with the virtual environment active, **first create the pristine `database/demo.db` using the setup above**, then run the full suite. Pagination integration tests read that exact file and fail when it is missing, even if the application uses a different database. This command and all focused `unittest` commands below work in PowerShell, bash, and zsh:

```bash
python -m unittest discover -s tests -v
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

Tests cover authentication, role restrictions, member isolation, temporary passwords, application interfaces, business services, pagination, schema constraints, migrations, deterministic seed data, grading queries, and database integrity. Most tests use in-memory or temporary SQLite databases. Pagination tests read `database/demo.db`, and a grading test compares it with the pristine seed fixture. Run tests before changing demo records through the UI, or seed a fresh checkout for verification. Authentication migrations and demonstration login accounts do not change the core seed records. Tests do not modify the local application or demo database.

## Database initialization and lifecycle

For an **empty application database** rather than the populated demonstration, run this from the repository root (PowerShell, bash, or zsh). This alternative is not a prerequisite for the demo workflow:

```bash
python -c "from database.connection import initialize_database; db=initialize_database(); db.close()"
python -m database.migrations --db database/prestige_fitness.db
```

The initializer **rejects databases that already contain tables**. It never overwrites existing records. All application connections should use `database.connection.connect_database()`, which enables SQLite foreign-key enforcement on every connection. `transaction(db)` commits successful writes and rolls back on errors; avoid `executescript()` inside the transaction context.

A **destructive reset is only for an explicitly named, non-default development/test database**. The `reset_database(path, confirm=True)` helper requires an existing healthy database containing exactly the ten approved tables and refuses the default application database. It also refuses databases with authentication/migration tables. Reset **deletes all data in the selected database**; creating a fresh demo under an unused filename is the supported way to repeat the setup above. SQL constraints are supplemented by the business services for family capacity, commission earning, payment overages, and manager review validation.

## Reproducible synthetic demonstration data (Issue #9)

From the repository root, with the virtualenv active:

```bash
python -m database.seed_demo --output database/demo.db --seed 4402
```

This creates a **new, local, ignored SQLite file** with 150 members, 4 plans, 8 staff, 100 subscriptions, 150 roster entries, 300 invoices, 295 payment attempts, 100 commissions, 30 requests and 1,000 completed visits. Data is **entirely fictional** with stable records (reference date October 31, 2026). It includes paid, partially paid, overdue, failed and unpaid billing cases; 90 monthly and 10 annual subscriptions; individual and family plan enrollment.

**Safety:** The generator refuses to overwrite an existing output file or the default application database `database/prestige_fitness.db`. If `database/demo.db` already exists, provide a different unused output filename. No live data is touched. To test repeatability, the automated suite creates separate temporary databases and compares their logical contents.

The generator creates the ten approved core tables. Authentication migrations add their own tables afterward. Billing and check-in rules are implemented by the services documented below; the seed snapshot does not automatically advance with the current date.

## Five executable grading queries and verified results (Issues #10 & #28)

File: `database/grading_queries.sql`. Exactly five read-only SQL statements:

1. Active subscriptions (primary holder, plan, billing)
2. Current family rosters (primary holder and dependents)
3. Outstanding invoice balances and overdue/grace status
4. Collected revenue by plan (successful payments only)
5. Attendance totals per member, including members with zero visits

The queries execute against the **fixed October 31, 2026 demo snapshot** (`database/demo.db`, seed `4402`) to ensure 100% reproducible results; monetary values are returned as integer cents.

Generate the demonstration dataset using the platform setup above, or run the following once if the file does not exist:

```bash
python -m database.seed_demo --output database/demo.db --seed 4402
```

If `database/demo.db` already exists, **skip the seed command** (the generator refuses to overwrite it). To display the results with the optional SQLite CLI, use the command for your shell. Read-only mode prevents creating a database accidentally when the path is wrong.

Windows PowerShell:

```powershell
sqlite3 -readonly -header -column database/demo.db '.read database/grading_queries.sql'
```

macOS / Linux:

```sh
sqlite3 -readonly -header -column database/demo.db < database/grading_queries.sql
```

PowerShell does not support Unix input redirection with `<`; `.read` is a SQLite CLI command. If the CLI is unavailable, the focused Python test command below executes and verifies all five queries using the built-in `sqlite3` module, without installing extra packages.

Complete documentation, exact SQL statements, sample outcome tables (all 94 active subscriptions, 85 family roster rows, 50 overdue invoices, 4 plan revenue rows, and 150 member attendance records), and business-logic verification are recorded in [docs/grading-sql-queries.md](docs/grading-sql-queries.md).

Run the focused query verification test suite:

```bash
python -m unittest discover -s tests -p 'test_grading_queries.py' -v
```

## Database integrity and regression verification (Issue #11)

Run the complete test suite from the repository root with the virtual environment active and the pristine `database/demo.db` prepared as described in [Test](#test):

```bash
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

**Authorization boundary:** These functions are a storage layer. The member management routes restrict profile maintenance to Staff/Admin accounts, and the portal limits contact edits to the authenticated member's record. Direct service calls do not establish a login identity. Physical member deletion is unsupported.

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

`update_lifecycle(db, id, status=..., end_date=..., auto_renew=...)` permits validated status transitions: pending→active/canceled, active→suspended/canceled/expired, suspended→active/canceled/expired; canceled/expired are terminal. **Activation requires at least one recorded successful payment**. Ending or canceling cannot erase invoice or payment history, and turning off auto-renewal alone does not revoke paid-through access. Plan changes, request review, invoice generation, and eligibility checks use the separate services below. Automatic paid-through accounting remains an unresolved policy.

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

**Authorization and eligibility boundary:** Subscription routes restrict roster changes to Staff/Admin accounts. `roster_on_date` establishes *roster membership only*, not entry permission: `services.attendance.checkin_eligibility` separately checks subscription status, paid-through coverage, and the seven-day overdue grace period.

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

No card numbers, bank account details, CVVs, credentials, or real payment processor requests are accepted or stored. Only the simulated method label is stored. This is **not** a live payment integration. Operations use database transactions; history is not edited or deleted. The payment service earns the signup commission on the first successful payment as described below. Billing routes provide the Staff/Admin interface; recording a payment does not automatically advance paid-through coverage or activate the subscription.

Run isolated tests:

```bash
python -m unittest discover -s tests -p 'test_payments.py' -v
```

## Signup commissions (Issue #17)

The `Subscriptions` signup service creates **exactly one** pending `Commissions` record in the same transaction as the new subscription and primary/family roster. The amount comes from the plan's signup commission rate, snapshotted in integer cents: **Basic $10 (1000), Premium $20 (2000), Family $35 (3500), Family Plus $50 (5000)**. A four-member family receives **one** commission, not four. It belongs to `signup_staff_id`, **not** whoever later records the payment.

The `services/commissions.py` helper `get_commission(db, subscription_id)` retrieves the record. The existing `services/payments.py` workflow now **atomically** changes that commission from `pending` to `earned` and sets `earned_at` when the **first successful simulated payment** is recorded against any of the subscription's invoices. A partial payment qualifies; failed payment attempts do not. Subsequent successful payments do not create another commission, change the original amount, or reset `earned_at`.

**Canceled signup policy:** Canceling a subscription **before any successful payment** changes an unearned `pending` commission to `voided`. A canceled signup that has already earned its commission **keeps** the commission `earned` (or `paid`) forever, as approved. Disabling automatic renewal by itself does **not** void the commission. Previously failed payment attempts remain in history. If a canceled account later pays an existing outstanding invoice, that payment is still recorded but its **voided signup commission is not revived**. Neither member deactivation nor later plan-price/rate changes overwrite the historical commission. This implementation makes no payroll transfer and does not implement refunds, payouts, paid-through accounting, or subscription access.

The reports interface currently permits both Staff and Admin accounts to view commission reports; it does not impose a separate manager-only restriction. The helper routines are internal database operations; calling them directly is not a permission boundary.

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

**Scope:** Review, approval/rejection writes, review audit fields, and scheduled subscription changes are implemented in `services.membership_reviews` below. The member portal enforces the requesting member's identity; staff request routes handle review. Members have no approval operation.

Run isolated tests:

```bash
python -m unittest discover -s tests -p 'test_membership_requests.py' -v
```

## Manager review and subscription changes (Issue #19)

`services/membership_reviews.py` implements two database-layer operations using the existing ten-table schema:

- `review_membership_request(db, request_id, reviewed_by_staff_id=..., decision="approved"|"rejected", reviewed_at="YYYY-MM-DDTHH:MM:SSZ")` validates an **active manager** (`Staff.role='manager'`), and changes exactly one previously pending request to approved or rejected, with reviewer and review timestamp. A rejected request leaves the subscription unchanged. An approved upgrade/downgrade schedules `pending_plan_id` and `pending_plan_effective_date` using the recorded `Subscriptions.next_billing_date`. It **does not** immediately change the plan, price, invoices, or access. Approval is rejected without a valid future next billing date, if the destination plan is unavailable, or if the family roster would exceed plan capacity. A front-desk employee or inactive manager cannot approve/reject.
- `apply_scheduled_plan(db, subscription_id, effective_date="YYYY-MM-DD", period_end="YYYY-MM-DD", issued_date="YYYY-MM-DD", due_date="YYYY-MM-DD")` atomically changes the plan and agreed price **on the exact approved next billing date**, creates the first invoice for that new full monthly/annual inclusive period at the destination plan's then-current price, clears the scheduled change, and moves `next_billing_date` to the day after the new invoice ends. The operation rejects conflicting periods, invalid dates, unavailable plans, or insufficient roster seats, and rolls back every write on failure. Earlier invoices, original signup staff attribution, and the original signup commission remain unchanged. The 29th–31st billing-date convention is still unresolved and blocked by the existing billing-period validator.

**Cancellation approval** sets `auto_renew=0` but does not immediately change `subscription_status`, `paid_through_date`, existing payment debt or commission state; already-paid access is not revoked solely for cancellation. This intentionally differs from immediate terminal status cancellation, which is a separate lifecycle operation. Future renewal billing must respect `auto_renew`.

**Role boundary:** These functions validate the supplied staff role and ID in the database; the Flask request routes enforce Staff/Admin login. As noted in the request interface section, reviewer attribution is form-selected and is not bound to the signed-in staff ID. Payment recording and access eligibility use separate services. Automatic renewal scheduling is not implemented.

Run focused tests:

```bash
python -m unittest discover -s tests -p 'test_membership_reviews.py' -v
```

## Check-in eligibility and attendance (Issue #20)

`services/attendance.py` adds `checkin_eligibility(db, member_id, on_date="YYYY-MM-DD")`, `record_checkin(db, member_id, recorded_by_staff_id=..., checkin_at="YYYY-MM-DDTHH:MM:SSZ")`, `record_checkout(db, checkin_id, recorded_by_staff_id=..., checkout_at="YYYY-MM-DDTHH:MM:SSZ")`, `get_checkin(db, checkin_id)`, and `attendance_history(db, member_id)`.

Admission requires an active member profile; membership in the subscription's primary/family roster on that **inclusive** date; active subscription status within its start/end dates; and **paid_through_date covering that day**. A suspended or expired subscription is denied. Turning off `auto_renew` (including after approved cancellation) does **not** by itself remove already-paid access. Previously closed roster entries and expired coverage do not grant access.

**Overdue policy:** An outstanding invoice does not block entry through its due date or its next **seven full calendar grace days**. An unresolved positive balance blocks starting the **eighth day after due_date** (due November 10 → allowed through November 17; denied November 18), even for a partially paid invoice. Failed payments do not reduce balances; voided invoices do not contribute debt. Settling the balance removes that restriction, subject to other eligibility checks. No staff/manager override is permitted.

**Outstanding policy decision:** The design does not specify never-paid initial signup access or when `paid_through_date` advances after partial/full payment. To avoid inventing access entitlement, this service requires **an explicit valid paid-through date**, even within invoice grace, and never automatically modifies it. This conservative behavior requires owner approval or a later revision before a complete end-user workflow is claimed. This service also does not automatically transition subscription status to active after payment.

Check-in and check-out require an active recording employee, use database transactions, and reject duplicate open visits, reverse timestamps or repeated checkout. Historical attendance is retained when a member deactivates. Attendance routes enforce Staff/Admin login; the member portal restricts attendance history to the authenticated member.

Run isolated tests:

```bash
python -m unittest discover -s tests -p 'test_attendance.py' -v
```

## Repository layout

```text
app.py                     Flask app factory, authentication hooks and staff overview
*_routes.py                Authentication, staff, admin, reports and member portal routes
requirements.txt           Flask dependency range
templates/                 Staff workflows, authentication and member portal templates
static/style.css           Shared responsive application styling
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
services/auth.py            Account creation, password hashing and authentication
services/pagination.py      Shared pagination calculations
database/schema.sql         10-table SQLite schema and lookup indexes
database/connection.py      Connection, transaction, init and safe reset helpers
database/seed_demo.py       Reproducible synthetic-data generator
database/migrations.py      Atomic authentication migration runner
database/migrations/        Authentication and temporary-password SQL migrations
database/grading_queries.sql Five executable grading SQL statements
database/.gitkeep          Directory reserved for local SQLite file
scripts/create_demo_users.py Explicit demonstration account provisioning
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

Local SQLite files live in `database/` and are ignored by Git during development; the final populated demonstration database must be packaged for submission separately.

## Collaboration

GitHub is the source of truth. Issues stay unassigned until a team member chooses to work on one. Use short-lived branches and PRs when practical, and avoid unrelated changes to approved database architecture.

## Submission

The assignment requires a PDF report and code ZIP containing the populated demonstration database, application, tests, and instructions. Preserve the approved ten-table core schema, reproducible synthetic dataset, and exactly five SQL verification queries and their documented results. See the [ER diagram](docs/er-diagram.md), [relational schema](docs/relational-schema.md), [business rules](docs/billing-eligibility-commission-rules.md), and [SQL verification report](docs/grading-sql-queries.md). Exclude local environments, secret keys, and real credentials from submission artifacts. The assignment file has an inconsistent year on its deadline; confirm the due date with the instructor.
