# Prestige Fitness

**Group:** Prestige Worldwide  
**Course:** CSC 4402 — Introduction to Database Management Systems, Fall 2026

## 1. Project Overview

Prestige Fitness is a completed database application for a fictional, single-location gym. It uses **Python**, **Flask**, and **SQLite**, with server-rendered HTML/CSS interfaces. All demonstration records are synthetic, and all payments are simulated.

The application provides:

- Member registration, search, profile editing, and deactivation with history retention.
- Individual and family subscriptions, household rosters, capacity checks, and subscription lifecycle management.
- Invoices, balances, successful/partial/failed simulated payments, and signup commissions.
- Primary-holder membership change requests, staff review with manager attribution, and scheduled plan changes.
- Attendance eligibility checks, check-in/check-out, and membership, financial, commission, and attendance reports.
- Admin, Staff, and Member interfaces with authentication, password hashing, CSRF protection, and temporary-password changes.

The database and application are complete within the course project scope. Remaining work concerns the **academic deliverables**: a PDF report and a code ZIP containing the application, populated demonstration database, tests, and instructions. Include the five SQL query results linked below; exclude virtual environments, local secret keys, and real credentials. Confirm the submission deadline with the instructor because the assignment document contains an inconsistent year.

## 2. System Requirements

| Requirement | Details |
|---|---|
| Operating system | Windows 10/11 with PowerShell; macOS with Terminal (zsh/bash); Linux with Terminal (bash) |
| Python | Use Python 3.11 or newer. Python 3.11.15 and 3.14.4 were verified on Linux. The source requires Python 3.10+ syntax; other interpreter/platform combinations were not directly tested. |
| Python modules | `pip`, `venv`, `sqlite3`, and `hashlib.scrypt` must be available in the Python installation. |
| Dependencies | [requirements.txt](requirements.txt) declares `Flask>=3.0,<4.0`. pip installs its dependencies, including Werkzeug. The tests use built-in `unittest`. |
| Tools | [Git](https://git-scm.com/downloads), a terminal, and a web browser |
| Optional SQL tool | The [SQLite command-line program](https://www.sqlite.org/download.html) can display query results. A Python-only alternative is provided in Section 6. |

Install Python from [python.org](https://www.python.org/downloads/) or your operating system's package manager. On Windows, enable the Python launcher (`py`) and the installer option to add Python to PATH. On macOS/Linux, confirm `python3` selects a suitable version. Linux distributions may package venv separately; Debian/Ubuntu use `python3`, `python3-pip`, and `python3-venv`.

No database server, ORM, Node.js, or external payment service is required. Dependency versions are ranges rather than a lockfile, so resolved versions can vary.

## 3. Installation and Database Setup

Choose your operating system below. Run commands one at a time and stop if a command fails. After cloning, run all commands from the repository root. Use a fresh checkout for reproducible grading; do not overwrite existing work or databases.

The setup follows this order:

1. Create and activate a virtual environment, then install dependencies.
2. Use the submitted, populated `database/demo.db`; it already contains the ten core tables and synthetic records.
3. The submitted database already has both authentication migrations applied. Rerun the migration command if setting up a different database.
4. Create local demonstration login accounts using locally chosen passwords.

The included deterministic dataset was generated with seed **4402** and reference date **October 31, 2026**. `database/seed_demo.py` is included to regenerate synthetic data when needed. The generator refuses to overwrite an existing output file or seed the default application database, `database/prestige_fitness.db`; use a fresh checkout or a different unused output path. The committed `database/demo.db` is the pristine fixture expected by the grading queries and tests.

### Windows 10/11 — PowerShell

```powershell
git --version
py -3 --version
git clone https://github.com/scotty2hottyy/Prestige-Fitness.git
cd Prestige-Fitness
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
$env:PYTHONUTF8 = '1'
python -m database.migrations --db database/demo.db
python -c "from getpass import getpass; from pathlib import Path; from scripts.create_demo_users import seed_demo_users; seed_demo_users(Path('database/demo.db'), admin_password=getpass('Admin password: '), staff_password=getpass('Staff password: '), user_password=getpass('Member password: '), verbose=False); print('Demo accounts ready.')"
```

If multiple Python versions are installed, select one explicitly when creating the environment, for example `py -3.11 -m venv .venv`. `PYTHONUTF8` enables UTF-8 output for migration messages.

If PowerShell blocks activation, allow locally generated scripts in the current session, then retry activation before continuing:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy RemoteSigned
.\.venv\Scripts\Activate.ps1
```

If an organization policy prevents activation, use `.\.venv\Scripts\python.exe` instead of `python` in subsequent commands. An explicit interpreter path does not require activation.

### macOS — Terminal (zsh or bash)

```sh
git --version
python3 --version
git clone https://github.com/scotty2hottyy/Prestige-Fitness.git
cd Prestige-Fitness
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m database.migrations --db database/demo.db
python -c "from getpass import getpass; from pathlib import Path; from scripts.create_demo_users import seed_demo_users; seed_demo_users(Path('database/demo.db'), admin_password=getpass('Admin password: '), staff_password=getpass('Staff password: '), user_password=getpass('Member password: '), verbose=False); print('Demo accounts ready.')"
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
python -m database.migrations --db database/demo.db
python -c "from getpass import getpass; from pathlib import Path; from scripts.create_demo_users import seed_demo_users; seed_demo_users(Path('database/demo.db'), admin_password=getpass('Admin password: '), staff_password=getpass('Staff password: '), user_password=getpass('Member password: '), verbose=False); print('Demo accounts ready.')"
```

### Demonstration accounts

The final command in each setup block calls the existing [account provisioning script](scripts/create_demo_users.py). Enter a separate password of **at least eight characters** for each role. Input is hidden and passwords are not stored in shell history. Remember the passwords you choose; there are no public defaults.

| Login username | Application role | Demonstration record |
|---|---|---|
| `admin` | Admin | Staff #1 (manager) |
| `staff` | Staff | Staff #3 (front desk) |
| `member` | Member (`user` internally) | Member #1 |

Re-running account provisioning preserves existing passwords and active/disabled status. Migrations are also safe to rerun: already applied migrations are skipped. These demo accounts do not require a first-login password change; accounts provisioned through the Admin interface can require one.

## 4. Running the Application

Run the complete test suite in Section 7 before changing demonstration records through the interface. This preserves the deterministic grading fixture.

From the repository root, activate the environment and start Flask using the command for your platform. The factory argument explicitly selects the database created in Section 3.

### Windows PowerShell

```powershell
.\.venv\Scripts\Activate.ps1
python -m flask --app "app:create_app('database/demo.db')" run --host 127.0.0.1 --port 5000
```

In a second PowerShell window:

```powershell
Start-Process 'http://127.0.0.1:5000/login'
```

### macOS Terminal

```sh
source .venv/bin/activate
python -m flask --app "app:create_app('database/demo.db')" run --host 127.0.0.1 --port 5000
```

In a second Terminal window:

```sh
open 'http://127.0.0.1:5000/login'
```

### Linux Terminal

```sh
source .venv/bin/activate
python -m flask --app "app:create_app('database/demo.db')" run --host 127.0.0.1 --port 5000
```

In a second terminal on a Linux desktop:

```sh
xdg-open 'http://127.0.0.1:5000/login'
```

Alternatively, enter **http://127.0.0.1:5000/login** in a browser on the same computer. Keep the server terminal open. A headless environment has no graphical browser to launch.

### Login and interfaces

Enter a demonstration username and the password you chose during setup. Admin and Staff logins open the staff overview; Member login opens `/portal`. Use **Log out** before switching accounts.

| Interface | Where to go | Available workflows |
|---|---|---|
| Admin | `/`, plus `/admin/users` and `/admin/settings` | All staff workflows; account creation, account administration, temporary-password resets, and administrative settings |
| Staff | `/members`, `/subscriptions`, `/billing`, `/attendance`, `/reports` | Member and subscription management, family rosters, invoices and simulated payments, attendance, reports, and membership request review |
| Member | `/portal` | Own profile/contact information, subscriptions, household roster, billing and attendance history; primary holders can submit membership change requests |

Member accounts cannot access staff or account-administration pages. Staff accounts cannot access Admin account management/settings. Reports, including commissions, are available to both Staff and Admin. Request review validates the selected reviewer as an active manager; that attribution is selected on the form rather than bound to the signed-in staff account.

The dataset is a historical snapshot. Reports can be viewed at `/reports?as_of=2026-10-31`; current-day eligibility can differ from the grading snapshot. Billing periods start on days 1–28. Recording payment does not automatically activate a subscription or advance its paid-through date; attendance uses the recorded coverage and overdue grace rules.

### Stop and restart

Press **Ctrl+C** in the server terminal to stop Flask. To restart, return to the repository root, reactivate the environment if necessary, and repeat your platform's startup command. Do not reseed on each launch. Run `deactivate` when finished with an activated environment.

`python app.py` uses `database/prestige_fitness.db`, **not** the demonstration database. Use the explicit factory command above for this guide; no database-path environment override is implemented.

### Security and deployment context

- The documented server is for local demonstration. Hosted operation requires an operating-system-compatible production WSGI server and HTTPS; neither hosting nor a WSGI server package is required for grading.
- Passwords use Werkzeug `scrypt`. Signed sessions and CSRF tokens protect application forms. Keep `.secret_key` and SQLite files private and outside publicly served static files.
- The application persists a local signing key in `.secret_key` when writable. Hosted processes should receive a stable `PRESTIGE_SECRET_KEY` or `SECRET_KEY` through their environment. A `.env` file alone is insufficient because `python-dotenv` is not a declared dependency.
- Enable `PRESTIGE_COOKIE_SECURE=1` for HTTPS only. The configured proxy middleware trusts one forwarded value per supported header; a hosted deployment must restrict backend access and use a trusted proxy that overwrites those headers.

## 5. Database Documentation

The core model contains **ten tables and 17 foreign-key relationships**. Authentication migrations add `UserAccounts` and the `SchemaMigrations` tracker without replacing the core model.

| Tables | Purpose and relationships |
|---|---|
| `Members`, `MembershipPlans`, `Staff` | Member profiles, plan catalog, and employees referenced by subscriptions and operational records |
| `Subscriptions` | Each agreement references its plan, primary member, and signup employee; an optional pending plan records an approved change |
| `SubscriptionMembers` | Junction between members and subscriptions; preserves household roster history over time |
| `Invoices`, `Payments` | A subscription has invoices; each invoice has payment attempts attributed to recording staff |
| `Commissions` | At most one signup commission per subscription, attributed to staff |
| `MembershipRequests` | Subscription change requests reference the requesting member, optional target plan, and reviewer |
| `CheckIns` | Member visits reference recording staff and optional checkout timestamps |

Primary/foreign keys, `NOT NULL`, `UNIQUE`, and `CHECK` constraints enforce required values, allowed statuses, integer-cent amounts, and date ordering. Partial unique indexes prevent duplicate open roster entries and simultaneous open visits. Application connections enable SQLite foreign-key enforcement. Transactions and service validation additionally enforce family capacity, nonoverlapping billing periods, overpayment rejection, and request rules. Deactivation and dated roster changes retain historical records.

| File or directory | Purpose |
|---|---|
| [database/schema.sql](database/schema.sql) | Executable core schema and indexes |
| [database/connection.py](database/connection.py) | Schema initialization, foreign-key-enabled connections, and transactions |
| [database/seed_demo.py](database/seed_demo.py) | Deterministic schema creation and synthetic data generation |
| [database/demo.db](database/demo.db) | Populated, migrated synthetic demonstration database included in the submission; contains no user accounts or passwords |
| [database/migrations.py](database/migrations.py), [database/migrations/](database/migrations/) | Migration runner and authentication/temporary-password SQL |
| [database/grading_queries.sql](database/grading_queries.sql) | Exactly five required read-only queries |

The pristine seed contains **150 members, 4 plans, 8 staff, 100 subscriptions, 150 roster entries, 300 invoices, 295 payment attempts, 100 commissions, 30 requests, and 1,000 completed visits**. Monetary values are integer cents; dates and timestamps use ISO 8601 text. Authentication migrations are applied; `UserAccounts` is intentionally empty until a grader provisions local fictional logins with the password prompts in Section 3.

Detailed references remain in their existing locations:

- [Entity and attribute specification](docs/entity-attribute-specification.md)
- [Entity–relationship diagram](docs/er-diagram.md) and [Mermaid source](docs/prestige-fitness-er.mmd)
- [Relational schema and normalization](docs/relational-schema.md)
- [Billing, eligibility, and commission rules](docs/billing-eligibility-commission-rules.md)
- [Project scope and workflows](docs/scope-and-workflows.md)

## 6. Executing the Five Required SQL Test Queries

[database/grading_queries.sql](database/grading_queries.sql) contains exactly five read-only SQL statements. Use the pristine `database/demo.db` generated with seed **4402** in Section 3. The queries use the fixed **2026-10-31** snapshot, independent of the current date. Migrations and demonstration account creation do not alter their core data.

Run the queries before making changes through the interface. If the demo has been edited, repeat setup in a fresh checkout; the generator intentionally refuses to overwrite it.

### Windows PowerShell — SQLite CLI

If the optional `sqlite3` executable is on PATH:

```powershell
sqlite3 -readonly -header -column database/demo.db '.read database/grading_queries.sql'
```

### macOS and Linux — SQLite CLI

```sh
sqlite3 -readonly -header -column database/demo.db < database/grading_queries.sql
```

PowerShell does not support Unix `<` input redirection; use the `.read` form there. Read-only mode prevents accidental creation of a database if the path is wrong.

### All platforms — Python alternative

No SQLite CLI installation is needed for this alternative. With the virtual environment active, copy the entire multiline command into PowerShell, bash, or zsh. It executes the same five statements and prints each query's column names and all rows as CSV:

```text
python -c "from contextlib import closing
from pathlib import Path
import csv, sqlite3, sys
from database.migrations import split_sql_statements
queries = split_sql_statements(Path('database/grading_queries.sql').read_text(encoding='utf-8'))
assert len(queries) == 5
writer = csv.writer(sys.stdout)
with closing(sqlite3.connect('file:database/demo.db?mode=ro', uri=True)) as db:
    for number, query in enumerate(queries, 1):
        cursor = db.execute(query)
        print('Query', number)
        writer.writerow([column[0] for column in cursor.description])
        writer.writerows(cursor.fetchall())"
```

### Expected results

| Query | Subject | Expected output for the pristine snapshot |
|---|---|---|
| 1 | Active subscriptions | **94 rows**; six unpaid pending subscriptions excluded |
| 2 | Current family rosters | **85 rows** across 35 family subscriptions: 35 primary holders and 50 dependents |
| 3 | Outstanding invoice balances | **50 rows**, all overdue and past grace; total outstanding **850,340 cents ($8,503.40)** |
| 4 | Collected revenue by plan | **4 rows** covering 300 invoices; total successful payments **1,544,660 cents ($15,446.60)** |
| 5 | Attendance per member | **150 rows**, totaling **1,000 visits**; includes 21 members with zero visits |

The [verified SQL results report](docs/grading-sql-queries.md) contains all five statements, full result tables, per-plan revenue totals, and explanations. Query output reports monetary values in cents. Section 7 provides the automated query-verification command.

## 7. Automated Testing

Run tests from the repository root with the virtual environment active and a **pristine `database/demo.db`** prepared using Section 3. Pagination tests read that exact file; a grading test compares it with the deterministic fixture. Most other tests use temporary or in-memory databases. Tests do not modify the local demo/application database.

### Windows PowerShell

```powershell
.\.venv\Scripts\Activate.ps1
python -m unittest discover -s tests -v
```

### macOS and Linux

```sh
source .venv/bin/activate
python -m unittest discover -s tests -v
```

Run just the five-query verification tests (same command on all platforms):

```text
python -m unittest discover -s tests -p 'test_grading_queries.py' -v
```

Run an individual test module, for example the authentication tests:

```text
python -m unittest discover -s tests -p 'test_auth.py' -v
```

Run one named test method:

```text
python -m unittest discover -s tests -p 'test_grading_queries.py' -k test_q1_active_subscriptions -v
```

Replace the filename or method name with an existing test from [tests/](tests/). Coverage includes schema integrity, migrations, deterministic data, business rules, interfaces, authentication, account isolation, pagination, and SQL results.

A successful complete run ends with **`Ran 334 tests`** and **`OK`**. `FAIL` indicates an assertion mismatch; `ERROR` indicates an exception or setup problem. Read the traceback and confirm the interpreter, dependencies, working directory, and pristine demo fixture. A skipped demo-comparison test is not equivalent to complete fixture verification.

**Verification:** The full suite, database setup, demonstration logins, Flask startup, and SQL execution were verified on Linux with Python 3.11.15 and 3.14.4. Windows PowerShell and macOS commands were reviewed separately but were not executed on those operating systems. Graphical browser-opening commands were not tested in the headless environment.

## 8. Troubleshooting

| Symptom | Resolution |
|---|---|
| `git`, `py`, or `python3` is not found | Install the required tool, reopen the terminal, and check its version. On Windows, enable the launcher/PATH installer options. If `py` is absent but `python` is the correct installed version, use `python -m venv .venv`. |
| `venv` or `ensurepip` is missing on Linux | Install your distribution's venv support package (for example, `python3-venv` on Debian/Ubuntu), then recreate the environment. |
| PowerShell refuses `Activate.ps1` | Use the process-scoped `RemoteSigned` command in Section 3, or call `.\.venv\Scripts\python.exe` directly without activation. |
| `No module named flask` or another dependency | Activate the project environment and rerun `python -m pip install -r requirements.txt`. Confirm `python --version`. |
| `No module named database`, or a file cannot be found | Run commands from the repository root, which contains `app.py`, `requirements.txt`, and `database/`. |
| Seeding says the output exists | The overwrite protection is intentional. Reuse a known pristine fixture or create a fresh checkout; do not initialize the demo before running the seed command. |
| Login reports a missing database or authentication table | Complete seeding, migrations, and account provisioning in order. Start with the factory command selecting `database/demo.db`. Starting Flask does not initialize the database. |
| Demo password is rejected | Use the password supplied at first provisioning. Rerunning setup does not reset passwords or reactivate disabled accounts. An Admin can issue a temporary password through account management. |
| Login immediately returns to the login page over local HTTP | Ensure `PRESTIGE_COOKIE_SECURE` is unset or `0`, then restart Flask. Use `$env:PRESTIGE_COOKIE_SECURE = '0'` in PowerShell or `export PRESTIGE_COOKIE_SECURE=0` in bash/zsh. |
| A form returns HTTP 400 | Reload the page to obtain a current CSRF token; check the displayed field-validation message. Expired sessions or a changed signing key invalidate old forms. |
| Port 5000 is already in use | Change the launch option to `--port 5001` and browse to `http://127.0.0.1:5001/login`. `PRESTIGE_PORT` applies only to `python app.py`, not the documented CLI command. |
| Browser command fails | Enter the login URL manually on the same computer. `xdg-open` requires a Linux desktop session; headless terminals cannot open a graphical browser. |
| Check-in is denied for a seeded member | The seed is dated October 31, 2026. Current access depends on recorded status, roster dates, paid-through coverage, and the seven-day overdue grace period; historical data does not renew itself. |
| SQL totals or pagination tests differ | Use the original seed 4402 fixture before editing records. Ensure tests can read `database/demo.db`, even if another database is used for manual exploration. |
| `sqlite3` is not found | Use the Python SQL-execution command in Section 6; Python's built-in SQLite module is sufficient. |

For shell and startup details, see the official [Python virtual environment documentation](https://docs.python.org/3/library/venv.html) and [Flask CLI documentation](https://flask.palletsprojects.com/en/stable/cli/).
