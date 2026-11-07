"""Deterministic, entirely fictitious gym demo data for Issue #9.

Run from repo root: python -m database.seed_demo --output database/demo.db
Never changes the default application database or an existing file.
"""
import argparse
from datetime import date, datetime, timedelta
from pathlib import Path
import random

from database.connection import DEFAULT_DB_PATH, initialize_database

SEED = 4402
REFERENCE_DATE = date(2026, 10, 31)
COUNTS = {
    "Members": 150, "MembershipPlans": 4, "Staff": 8,
    "Subscriptions": 100, "SubscriptionMembers": 150,
    "Invoices": 300, "Payments": 295, "Commissions": 100,
    "MembershipRequests": 30, "CheckIns": 1000,
}
FIRST_NAMES = ("Alex", "Jamie", "Jordan", "Taylor", "Casey", "Morgan",
               "Riley", "Avery", "Sam", "Cameron", "Drew", "Charlie",
               "Robin", "Kendall", "Skyler", "Parker")
LAST_NAMES = ("Bennett", "Chen", "Davis", "Ellis", "Flores", "Garcia",
              "Harris", "Irwin", "Jones", "Kim", "Lopez", "Morris",
              "Nguyen", "Owens", "Patel", "Reed", "Singh", "Turner")


def timestamp(day, hour=10, minute=0):
    return f"{day.isoformat()}T{hour:02d}:{minute:02d}:00Z"


def next_month(day):
    if day.month == 12:
        return date(day.year + 1, 1, 1)
    return date(day.year, day.month + 1, 1)


def make_demo(path, seed=SEED):
    """Create and populate an absent, explicit demo DB; return table counts.

    Never overwrites an existing DB and never targets the default live DB.
    On failure, removes a newly created incomplete demo file.
    """
    dest = Path(path).expanduser().resolve()
    if dest == DEFAULT_DB_PATH.resolve():
        raise ValueError("Refusing to seed the default application database")
    if dest.exists():
        raise FileExistsError(f"Refusing to overwrite {dest}")
    if not dest.parent.is_dir():
        raise FileNotFoundError(f"Output directory does not exist: {dest.parent}")

    rng = random.Random(seed)
    db = None
    try:
        db = initialize_database(dest)
        db.execute("BEGIN")

        plans = [
            ("Basic", "individual", 3000, 30000, 1, 1000),
            ("Premium", "individual", 5000, 50000, 1, 2000),
            ("Family", "family", 7000, 70000, 4, 3500),
            ("Family Plus", "family", 10000, 100000, 6, 5000),
        ]
        for name, category, monthly, annual, capacity, commission in plans:
            db.execute(
                "INSERT INTO MembershipPlans "
                "(plan_name,description,plan_category,monthly_price_cents,"
                "annual_price_cents,max_members,signup_commission_cents,is_available)"
                " VALUES (?,?,?,?,?,?,?,1)",
                (name, f"Fictional {name} gym plan", category, monthly,
                 annual, capacity, commission),
            )

        for n in range(1, 9):
            db.execute(
                "INSERT INTO Staff(first_name,last_name,email,role,employment_status)"
                " VALUES (?,?,?,?,?)",
                (FIRST_NAMES[n], LAST_NAMES[n], f"staff{n}@prestige.example",
                 "manager" if n in (1, 2) else "front_desk", "active"),
            )

        # 100 primary members; 50 additional members share their household surname.
        groups = {n: [] for n in range(1, 101)}
        dependent_id = 101
        for primary in range(66, 101):
            num_dependents = 1 if primary <= 85 else 2
            groups[primary] = list(range(dependent_id, dependent_id + num_dependents))
            dependent_id += num_dependents
        assert dependent_id == 151

        household_for = {primary: primary for primary in range(1, 101)}
        for primary, dependents in groups.items():
            for dependent in dependents:
                household_for[dependent] = primary
        for member_id in range(1, 151):
            household = household_for[member_id]
            first = FIRST_NAMES[(member_id + rng.randrange(len(FIRST_NAMES))) % len(FIRST_NAMES)]
            last = LAST_NAMES[(household * 7) % len(LAST_NAMES)]
            year = (1980 + rng.randrange(26)) if member_id <= 100 else (2004 + rng.randrange(18))
            birthday = f"{year:04d}-{1 + rng.randrange(12):02d}-{1 + rng.randrange(28):02d}"
            db.execute(
                "INSERT INTO Members "
                "(first_name,last_name,date_of_birth,email,phone,city,state,"
                "emergency_contact_name,emergency_contact_phone,registered_at,profile_status)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (first, last, birthday, f"member{member_id:03d}@prestige.example",
                 f"225555{member_id:04d}", "Baton Rouge", "LA",
                 "Demo Emergency Contact", "2255550199",
                 timestamp(date(2026, 7, 1)), "active"),
            )

        # Exactly 20 four-period monthly, 70 three-period monthly and
        # 10 one-period annual subscriptions = 300 invoices.
        # Of 100 final invoices: 40 full, 10 split, 20 partial,
        # 15 failed, 15 unpaid; the first 200 invoices are fully paid.
        final_kinds = (["full"] * 40 + ["split"] * 10 + ["partial"] * 20
                       + ["failed"] * 15 + ["unpaid"] * 15)
        rng.shuffle(final_kinds)
        for n in (1, 2, 3):  # approved cancellations have paid access
            if final_kinds[n - 1] not in ("full", "split"):
                other = next(i for i in range(3, 100)
                             if final_kinds[i] in ("full", "split"))
                final_kinds[n - 1], final_kinds[other] = (
                    final_kinds[other], final_kinds[n - 1])

        payment_id = 0
        paid_member_ids = []
        for subscription_id in range(1, 101):
            plan_id = (1 if subscription_id <= 35 else
                       2 if subscription_id <= 65 else
                       3 if subscription_id <= 85 else 4)
            annual = subscription_id > 90
            frequency = "annual" if annual else "monthly"
            start = date(2026, 7, 1) if annual or subscription_id <= 20 else date(2026, 8, 1)
            periods = 1 if annual else 4 if subscription_id <= 20 else 3
            plan = plans[plan_id - 1]
            price_cents = plan[3] if annual else plan[2]
            staff_id = 1 + (subscription_id % 8)
            signup_time = timestamp(start, 9)
            db.execute(
                "INSERT INTO Subscriptions "
                "(plan_id,primary_member_id,signup_staff_id,start_date,billing_frequency,"
                "agreed_price_cents,subscription_status,auto_renew,created_at) "
                "VALUES (?,?,?,?,?,'pending',1,?)".replace(
                    "VALUES (?,?,?,?,?,'pending',1,?)",
                    "VALUES (?,?,?,?,?,?,'pending',1,?)"),
                (plan_id, subscription_id, staff_id, start.isoformat(),
                 frequency, price_cents, signup_time),
            )
            roster = [subscription_id] + groups[subscription_id]
            for position, member_id in enumerate(roster):
                db.execute(
                    "INSERT INTO SubscriptionMembers"
                    "(subscription_id,member_id,family_relationship,joined_date) "
                    "VALUES (?,?,?,?)",
                    (subscription_id, member_id,
                     "self" if position == 0 else "spouse" if position == 1 else "child",
                     start.isoformat()),
                )
            db.execute(
                "INSERT INTO Commissions "
                "(subscription_id,staff_id,amount_cents,commission_status,created_at)"
                " VALUES (?,?,?,'pending',?)",
                (subscription_id, staff_id, plan[5], signup_time),
            )

            paid_through = None
            first_payment_at = None
            cursor = start
            for period in range(periods):
                if annual:
                    following = date(start.year + 1, start.month, start.day)
                else:
                    following = next_month(cursor)
                period_end = following - timedelta(days=1)
                issued = cursor
                due = cursor + timedelta(days=4)
                db.execute(
                    "INSERT INTO Invoices(subscription_id,billing_period_start,"
                    "billing_period_end,issued_date,due_date,total_cents,is_voided,created_at)"
                    " VALUES (?,?,?,?,?,?,0,?)",
                    (subscription_id, cursor.isoformat(), period_end.isoformat(),
                     issued.isoformat(), due.isoformat(), price_cents, timestamp(issued, 8)),
                )
                invoice_id = db.execute("SELECT last_insert_rowid()").fetchone()[0]
                kind = final_kinds[subscription_id - 1] if period == periods - 1 else "full"
                if kind == "full":
                    amounts = [(price_cents, "success")]
                elif kind == "split":
                    first_part = max(1, price_cents // 3)
                    amounts = [(first_part, "success"), (price_cents - first_part, "success")]
                elif kind == "partial":
                    amounts = [(max(1, price_cents // 3), "success")]
                elif kind == "failed":
                    amounts = [(price_cents, "failure")]
                else:
                    amounts = []
                for index, (amount, result) in enumerate(amounts):
                    payment_id += 1
                    payment_time = timestamp(issued + timedelta(days=1 + index), 11)
                    db.execute(
                        "INSERT INTO Payments(invoice_id,recorded_by_staff_id,payment_at,"
                        "amount_cents,payment_method,transaction_reference,payment_result)"
                        " VALUES (?,?,?,?,?,?,?)",
                        (invoice_id, 3 + (subscription_id % 6), payment_time,
                         amount, ("cash", "card", "bank_transfer")[payment_id % 3],
                         f"DEMO-{seed}-{payment_id:05d}", result),
                    )
                    if result == "success" and first_payment_at is None:
                        first_payment_at = payment_time
                if kind in ("full", "split"):
                    paid_through = period_end.isoformat()
                cursor = following

            if first_payment_at is not None:
                db.execute(
                    "UPDATE Commissions SET commission_status='earned',earned_at=? "
                    "WHERE subscription_id=?",
                    (first_payment_at, subscription_id),
                )
                if paid_through is not None:
                    paid_member_ids.extend(roster)
            db.execute(
                "UPDATE Subscriptions SET paid_through_date=?, next_billing_date=?, "
                "subscription_status=? WHERE subscription_id=?",
                (paid_through, cursor.isoformat(),
                 "active" if first_payment_at else "pending", subscription_id),
            )

        # 30 primary-account requests: approved, rejected and pending.
        for request_id in range(1, 31):
            subscription_id = 36 if request_id == 5 else request_id
            if request_id <= 3:
                kind, status, target = "cancellation", "approved", None
            elif request_id == 4:
                kind, status, target = "upgrade", "approved", 2
            elif request_id == 5:
                kind, status, target = "downgrade", "approved", 1
            elif request_id <= 15:
                kind, status, target = "cancellation", "rejected", None
            else:
                kind, status, target = "upgrade", "pending", 2
            reviewed = status != "pending"
            sub_time = timestamp(date(2026, 10, 20), 14)
            effective = "2026-11-01" if status == "approved" else None
            db.execute(
                "INSERT INTO MembershipRequests("
                "subscription_id,requested_by_member_id,request_type,requested_plan_id,"
                "reason,request_status,submitted_at,reviewed_by_staff_id,reviewed_at,effective_date)"
                " VALUES (?,?,?,?,?,?,?,?,?,?)",
                (subscription_id, subscription_id, kind, target,
                 "Fictitious demonstration request", status, sub_time,
                 1 if reviewed else None,
                 timestamp(date(2026, 10, 21), 14) if reviewed else None,
                 effective),
            )
            if status == "approved":
                if kind == "cancellation":
                    db.execute(
                        "UPDATE Subscriptions SET auto_renew=0,end_date=paid_through_date "
                        "WHERE subscription_id=?", (subscription_id,))
                else:
                    db.execute(
                        "UPDATE Subscriptions SET pending_plan_id=?,"
                        "pending_plan_effective_date='2026-11-01' "
                        "WHERE subscription_id=?", (target, subscription_id))

        # Historical visits, after start date and within paid coverage.
        # Every visit has a checkout (no artificial permanently open visits).
        for _ in range(1000):
            member_id = rng.choice(paid_member_ids)
            day = date(2026, 8, 1) + timedelta(days=rng.randrange(58))
            hour = 6 + rng.randrange(15)
            minute = rng.choice((0, 15, 30, 45))
            start_time = datetime(day.year, day.month, day.day, hour, minute)
            finish = start_time + timedelta(minutes=30 + rng.randrange(91))
            db.execute(
                "INSERT INTO CheckIns(member_id,recorded_by_staff_id,checkin_at,checkout_at)"
                " VALUES (?,?,?,?)",
                (member_id, 3 + rng.randrange(6),
                 start_time.strftime("%Y-%m-%dT%H:%M:00Z"),
                 finish.strftime("%Y-%m-%dT%H:%M:00Z")),
            )

        counts = {table: db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                  for table in COUNTS}
        if counts != COUNTS:
            raise AssertionError(f"Unexpected seed counts: {counts}")
        if db.execute("PRAGMA foreign_key_check").fetchall():
            raise AssertionError("Foreign key violations in demo seed")
        db.commit()
        return counts
    except BaseException:
        if db is not None:
            db.rollback()
            db.close()
            db = None
        if dest.is_file():
            dest.unlink()
        raise
    finally:
        if db is not None:
            db.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", default="database/demo.db",
                        help="New SQLite file path (must not already exist)")
    parser.add_argument("--seed", type=int, default=SEED)
    args = parser.parse_args()
    counts = make_demo(args.output, args.seed)
    for table, count in counts.items():
        print(f"{table}: {count}")
    print(f"Created synthetic demo database: {args.output}")


if __name__ == "__main__":
    main()
