# Five grading SQL queries — Issue #10

**Source:** [database/grading_queries.sql](../database/grading_queries.sql)  
**Dataset:** deterministic [Issue #9 fixture](../database/seed_demo.py) (`--seed 4402`)  
**As-of date:** October 31, 2026. This fixed date ensures repeatable results. Currency is in **integer cents**.

These are the five executable `SELECT` queries requested in Issue #10, without application code, stored procedures or extra tables. The SQL file can be run in the SQLite command-line client or any editor that executes SQLite statements.

## Reproduce the sample results

From the repository root on SkyNet, with the project's virtual environment active:

```bash
python -m database.seed_demo --output database/demo.db --seed 4402
sqlite3 -header -column database/demo.db < database/grading_queries.sql
python -m unittest discover -s tests -p 'test_grading_queries.py' -v
```

If `database/demo.db` already exists, **skip the seed command**; the generator intentionally refuses overwrite. `sqlite3` is a separate system CLI and may need installation; Python's `sqlite3` package is included with Python. The unit tests create/use an independent temporary database.

## Reproducible sample outcomes

The expected results below follow from the fixed seed fixture and are asserted by `tests/test_grading_queries.py`. They describe the demo database; they are **not observed production data**.

| # | Query | Expected result |
|---|---|---|
| 1 | Active subscriptions | **94** rows (94 active demo subscriptions, including canceled renewals with paid-through access on Oct 31; **6 pending** subscriptions have no successful payment) |
| 2 | Family rosters | **85** rows across **35** family subscriptions: **35** primary holders and **50** additional family members |
| 3 | Unpaid/outstanding invoice balances | **50** outstanding invoices; all are overdue and past the 7-day grace period as of Oct 31 |
| 4 | Collected revenue by plan | **4** rows (Basic, Premium, Family, Family Plus). Invoice count sums to **300**. Total revenue must equal the sum of **successful** payment amounts in `Payments` |
| 5 | Attendance per member | **150** rows, one per member including zero-visit members; visit_count sums to **1,000** |

### How each query demonstrates SQL functionality

**1. Active subscriptions:** `JOIN` Subscriptions, Members and MembershipPlans, filter by subscription status and effective dates, sort by subscription ID. `auto_renew=0` is not itself a denial condition.

**2. Family roster:** Join subscriptions, plans, roster rows and members; filter category = family and roster dates in force, then order primary holder before additional members. The primary holder is determined by `Subscriptions.primary_member_id`, not a duplicate roster flag.

**3. Outstanding invoices:** Use a common table expression aggregating **successful** payments by invoice, then `LEFT JOIN` to Invoices. Compute `balance_cents`, overdue/partial/unpaid display status and a 7-day grace indicator using SQLite's `date()` function. A failed attempt does not reduce balance. No duplicated `invoice_status` column is introduced.

**4. Revenue by plan:** `LEFT JOIN` plans to their subscriptions, invoices and payments; group by plan and sum successful payment amounts only. Failed payments are excluded from revenue. The plan association reflects the stored current plan in this seeded example; historical plan-at-invoice reporting is a separate concern if plan switches later occur.

**5. Attendance:** `LEFT JOIN` members to CheckIns; use `COUNT`, `MIN`, `MAX` and `GROUP BY` to include members without recorded attendance.

## Verification and boundaries

- `tests/test_grading_queries.py` counts **exactly five complete SQL statements** and runs them with SQLite `PRAGMA query_only=ON` to guard against writes.
- Individual tests verify the row counts, family roles, outstanding balances, revenue reconciliation and attendance total.
- The tests use a **temporary** copy of the synthetic data; no live application database is modified.
- Business policy decisions, relationship cardinalities, and database constraints remain as documented in [Issues #1–#5](scope-and-workflows.md); no schema or backend-service changes are made for Issue #10.
- Monetary values are **cents**: divide by 100 only for display. Fixed dates are chosen for grading reproducibility, not to represent today's state.

## Issue #28 - Verification Record

The five grading SQL queries were executed agaisnt the deterministic synthetic demo database and verified using the automated test suite.

**Verification command:**

```bash
python -m unittest discover -s tests -p 'test_grading_queries.py' -v