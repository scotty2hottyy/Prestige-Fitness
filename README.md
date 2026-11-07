# Prestige Fitness

**Group:** Prestige Worldwide  
**Course:** CSC 4402 — Introduction to Database Management Systems, Fall 2026

A single-location fictional gym membership database project. The planned system supports member records, individual and family subscriptions, simulated billing, employee signup commissions, manager-reviewed member requests, and attendance. See [project scope](docs/scope-and-workflows.md) and [entity specification](docs/entity-attribute-specification.md).

## Current status

**Issue #8:** The placeholder Flask page and approved 10-table SQLite schema are available. Connection/transaction helpers, explicit initialization/reset, lookup indexes and isolated tests are now included. Seed data, member/staff interfaces and business workflows are **not implemented yet**.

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

## Test

With the virtual environment active:

```bash
python -m unittest discover -s tests -v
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

## Repository layout

```text
app.py                     Flask app factory and placeholder / route
requirements.txt           Minimal Flask dependency
templates/index.html       Placeholder homepage
static/style.css           Minimal styling
services/__init__.py       Future business service package
database/schema.sql         10-table SQLite schema and lookup indexes
database/connection.py      Connection, transaction, init and safe reset helpers
database/.gitkeep          Directory reserved for local SQLite file
tests/test_app.py          Flask smoke tests
tests/test_schema.py       SQLite schema constraint tests
tests/test_connection.py   SQLite lifecycle, FK and index tests
docs/                      Project requirements, ER and schema documentation
scripts/setup-milestones.sh Milestone helper script
```

The local SQLite database will eventually live in `database/` and is ignored by Git during development; the final populated demonstration database will be packaged for submission separately.

## Collaboration

GitHub is the source of truth. Issues stay unassigned until a team member chooses to work on one. Use short-lived branches and PRs when practical, and avoid unrelated changes to approved database architecture.

## Submission

The assignment requires a PDF report and code ZIP containing the database, application, tests, and instructions. Later issues will produce those artifacts. The assignment file has an inconsistent year on its deadline; confirm the due date with the instructor.
