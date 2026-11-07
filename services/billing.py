"""Invoice generation and account balances (Issue #15).

Explicit inclusive period dates avoid guessing unresolved month-end/leap-day
anniversary rules. This service does not record payments or grant gym access.
"""
from datetime import datetime, timedelta, timezone
import sqlite3

from database.connection import transaction
from services.subscriptions import _date, _id, get_subscription


class InvoiceNotFoundError(LookupError):
    pass


class BillingRuleError(ValueError):
    pass


def _invoice(db, invoice_id):
    invoice_id = _id(invoice_id, "invoice_id")
    row = db.execute("SELECT * FROM Invoices WHERE invoice_id=?", (invoice_id,)).fetchone()
    if row is None:
        raise InvoiceNotFoundError(f"Invoice {invoice_id} does not exist")
    return dict(row)


def _period_is_valid(start, end, frequency):
    """Validate a full calendar period without picking a 29th–31st convention.

    A period starting on the 1st covers an entire calendar month/year.
    Other starts from the 2nd–28th use the same day of next month/year.
    Ambiguous 29th–31st starts are deferred until the team approves rules.
    """
    if start.day > 28:
        raise BillingRuleError("Billing on the 29th-31st needs an approved month-end rule")
    if frequency == "monthly":
        year, month = (start.year + 1, 1) if start.month == 12 else (
            start.year, start.month + 1
        )
        following = start.replace(year=year, month=month)
    elif frequency == "annual":
        following = start.replace(year=start.year + 1)
    else:
        raise BillingRuleError("Unsupported billing frequency")
    if end != following - timedelta(days=1):
        raise BillingRuleError("Invoice end must be the last inclusive day of one billing period")


def generate_invoice(
    db, subscription_id, *, period_start, period_end, issued_date, due_date,
):
    """Create or return the exact same period invoice without duplicate billing.

    Dates are explicit ISO strings. Idempotence preserves original amounts,
    payment associations, and dates even after advertised plan prices change.
    """
    subscription_id = _id(subscription_id, "subscription_id")
    start = _date(period_start, "period_start")
    end = _date(period_end, "period_end")
    issued = _date(issued_date, "issued_date")
    due = _date(due_date, "due_date")
    if due < issued:
        raise BillingRuleError("due_date cannot precede issued_date")
    if issued > end:
        raise BillingRuleError("Invoice cannot be issued after its billing period ends")

    with transaction(db):
        sub = get_subscription(db, subscription_id)
        _period_is_valid(start, end, sub["billing_frequency"])
        if start < _date(sub["start_date"], "start_date"):
            raise BillingRuleError("Billing period begins before subscription")
        if sub["end_date"] is not None and end > _date(sub["end_date"], "end_date"):
            raise BillingRuleError("Billing period extends beyond subscription end")
        existing = db.execute(
            "SELECT * FROM Invoices WHERE subscription_id=? "
            "AND billing_period_start=? AND billing_period_end=?",
            (subscription_id, start.isoformat(), end.isoformat()),
        ).fetchone()
        if existing is not None:
            # Retrying an already-created bill is always read-only, even
            # after a later plan change or subscription cancellation.
            return dict(existing)
        if sub["subscription_status"] in ("canceled", "expired"):
            raise BillingRuleError("Cannot generate new invoices for a terminal subscription")
        if (sub["pending_plan_effective_date"] is not None and
                start >= _date(sub["pending_plan_effective_date"], "pending_plan_effective_date")):
            raise BillingRuleError("Pending plan change must be applied before billing")

        overlap = db.execute(
            "SELECT invoice_id FROM Invoices WHERE subscription_id=? "
            "AND billing_period_start<=? AND billing_period_end>=? LIMIT 1",
            (subscription_id, end.isoformat(), start.isoformat()),
        ).fetchone()
        if overlap is not None:
            raise BillingRuleError("Billing period overlaps an existing invoice")
        amount = sub["agreed_price_cents"]
        if type(amount) is not int or amount < 0:
            raise BillingRuleError("Invalid agreed-price snapshot")
        created = datetime.now(timezone.utc).isoformat(
            timespec="seconds"
        ).replace("+00:00", "Z")
        cursor = db.execute(
            "INSERT INTO Invoices "
            "(subscription_id,billing_period_start,billing_period_end,"
            "issued_date,due_date,total_cents,is_voided,created_at) "
            "VALUES (?,?,?,?,?,?,0,?)",
            (subscription_id, start.isoformat(), end.isoformat(),
             issued.isoformat(), due.isoformat(), amount, created),
        )
        invoice_id = cursor.lastrowid
    return _invoice(db, invoice_id)


def invoice_balance(db, invoice_id, *, as_of):
    """Calculate balance and derived status from recorded successful payments.

    Failed attempts never reduce debt. Overdue takes precedence over partial;
    voided invoices contribute zero outstanding balance.
    """
    snapshot = _date(as_of, "as_of")
    invoice = _invoice(db, invoice_id)
    paid = db.execute(
        "SELECT COALESCE(SUM(amount_cents),0) FROM Payments "
        "WHERE invoice_id=? AND payment_result='success'",
        (invoice["invoice_id"],),
    ).fetchone()[0]
    total = invoice["total_cents"]
    if paid > total:
        raise BillingRuleError("Recorded payments exceed invoice amount")
    balance = total - paid
    if invoice["is_voided"]:
        status = "voided"
        outstanding = 0
    elif balance == 0:
        status = "paid"
        outstanding = 0
    elif snapshot > _date(invoice["due_date"], "due_date"):
        status = "overdue"
        outstanding = balance
    elif paid:
        status = "partial"
        outstanding = balance
    else:
        status = "unpaid"
        outstanding = balance
    return {
        **invoice, "paid_cents": paid, "balance_cents": balance,
        "outstanding_cents": outstanding, "display_status": status,
    }


def subscription_balance(db, subscription_id, *, as_of):
    """Sum nonvoided outstanding invoices without mutating payment history."""
    get_subscription(db, subscription_id)
    _date(as_of, "as_of")
    rows = db.execute(
        "SELECT invoice_id FROM Invoices WHERE subscription_id=? ORDER BY invoice_id",
        (subscription_id,),
    ).fetchall()
    invoices = [
        invoice_balance(db, row["invoice_id"], as_of=as_of) for row in rows
    ]
    return {
        "subscription_id": subscription_id,
        "outstanding_cents": sum(row["outstanding_cents"] for row in invoices),
        "invoice_count": len(invoices),
        "invoices": invoices,
    }
