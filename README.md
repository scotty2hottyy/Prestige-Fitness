# Prestige Fitness

**Group:** Prestige Worldwide  
**Course:** CSC 4402 — Introduction to Database Management Systems, Fall 2026

A single-location fictional gym membership database project. The planned system supports member records, individual and family subscriptions, simulated billing, employee signup commissions, manager-reviewed member requests, and attendance. See [project scope](docs/scope-and-workflows.md) and [entity specification](docs/entity-attribute-specification.md).

## Current status

**Issue #7:** The application still serves one placeholder page. The 10-table SQLite schema is now available in `database/schema.sql`; database initialization, seed data, member/staff interfaces, and business workflows are **not implemented yet**.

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

Tests now cover the placeholder Flask page/CSS and SQLite schema constraints. They use in-memory SQLite and do not create or modify the local gym database.

To initialize an empty local database manually on SkyNet or macOS with Python (run from the repository root):

```bash
python -c 'import sqlite3; from pathlib import Path; p=Path("database/prestige_fitness.db"); db=sqlite3.connect(p); db.executescript(Path("database/schema.sql").read_text()); print("Created",p); db.close()'
```

**Important:** Any application database connection must execute `PRAGMA foreign_keys=ON`; `database/schema.sql` sets it for its own connection only. Schema-level constraints do not enforce cross-table business rules (family capacity, commission earning, payment overages or manager approval); those are deferred to service implementation.

## Repository layout

```text
app.py                     Flask app factory and placeholder / route
requirements.txt           Minimal Flask dependency
templates/index.html       Placeholder homepage
static/style.css           Minimal styling
services/__init__.py       Future business service package
database/schema.sql         10-table SQLite schema (Issue #7)
database/.gitkeep          Directory reserved for local SQLite file
tests/test_app.py          Flask smoke tests
tests/test_schema.py       SQLite schema constraint tests
docs/                      Project requirements, ER and schema documentation
scripts/setup-milestones.sh Milestone helper script
```

The local SQLite database will eventually live in `database/` and is ignored by Git during development; the final populated demonstration database will be packaged for submission separately.

## Collaboration

GitHub is the source of truth. Issues stay unassigned until a team member chooses to work on one. Use short-lived branches and PRs when practical, and avoid unrelated changes to approved database architecture.

## Submission

The assignment requires a PDF report and code ZIP containing the database, application, tests, and instructions. Later issues will produce those artifacts. The assignment file has an inconsistent year on its deadline; confirm the due date with the instructor.
