"""Simulated payment attempts and immutable payment history (Issue #16).

No real payment processing, account numbers, card details or credentials.
First successful payment earns the one pending signup commission atomically.
Paid-through access and subscription status transitions remain separate work.
"""
from datetime import datetime
import sqlite3

from database.connection import transaction
from services.billing import BillingRuleError, _invoice
from services.commissions import _earn_on_success


class PaymentRuleError(ValueError):
    """An invalid or disallowed simulated payment attempt."""


METHODS = frozenset({"cash", "card", "bank_transfer"})
RESULTS = frozenset({"success", "failure"})


def _positive_id(value, name):
    if type(value) is not int or value <= 0:
        raise PaymentRuleError(f"{name} must be a positive integer")
    return value


def _payment_timestamp(value):
    if not isinstance(value, str):
        raise PaymentRuleError("payment_at must be a UTC timestamp")
    try:
        parsed = datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError as exc:
        raise PaymentRuleError("payment_at must be YYYY-MM-DDTHH:MM:SSZ (UTC)") from exc
    if parsed.strftime("%Y-%m-%dT%H:%M:%SZ") != value:
        raise PaymentRuleError("payment_at must be canonical UTC")
    return value


def record_payment(
    db, invoice_id, *, recorded_by_staff_id, payment_at,
    amount_cents, payment_method, payment_result,
    transaction_reference=None,
):
    """Record one simulated attempt, rejecting overpayment atomically.

    Failed attempts are retained but never reduce debt. Successful attempts
    may pay all or part of a nonvoided invoice; they cannot exceed remaining
    balance, including earlier successful attempts. Inputs are parameterized.
    """
    invoice_id = _positive_id(invoice_id, "invoice_id")
    staff_id = _positive_id(recorded_by_staff_id, "recorded_by_staff_id")
    payment_at = _payment_timestamp(payment_at)
    if type(amount_cents) is not int or amount_cents <= 0:
        raise PaymentRuleError("amount_cents must be a positive integer")
    if type(payment_method) is not str or payment_method not in METHODS:
        raise PaymentRuleError("payment_method must be cash, card or bank_transfer")
    if type(payment_result) is not str or payment_result not in RESULTS:
        raise PaymentRuleError("payment_result must be success or failure")
    if transaction_reference is not None:
        if (type(transaction_reference) is not str or
                not transaction_reference.strip() or
                len(transaction_reference) > 128):
            raise PaymentRuleError("transaction_reference must be 1-128 nonblank characters")
        transaction_reference = transaction_reference.strip()

    with transaction(db):
        invoice = _invoice(db, invoice_id)
        if invoice["is_voided"]:
            raise PaymentRuleError("Cannot record payments against a voided invoice")
        staff = db.execute(
            "SELECT employment_status FROM Staff WHERE staff_id=?", (staff_id,)
        ).fetchone()
        if staff is None or staff["employment_status"] != "active":
            raise PaymentRuleError("Recording employee must be active")
        if transaction_reference is not None and db.execute(
            "SELECT 1 FROM Payments WHERE transaction_reference=?",
            (transaction_reference,),
        ).fetchone() is not None:
            raise PaymentRuleError("Duplicate transaction reference")

        successful_total = db.execute(
            "SELECT COALESCE(SUM(amount_cents),0) FROM Payments "
            "WHERE invoice_id=? AND payment_result='success'",
            (invoice_id,),
        ).fetchone()[0]
        balance = invoice["total_cents"] - successful_total
        if balance < 0:
            raise BillingRuleError("Existing payments exceed invoice amount")
        if payment_result == "success" and amount_cents > balance:
            raise PaymentRuleError("Successful payment exceeds invoice balance")

        try:
            cursor = db.execute(
                "INSERT INTO Payments "
                "(invoice_id,recorded_by_staff_id,payment_at,amount_cents,"
                "payment_method,transaction_reference,payment_result) "
                "VALUES (?,?,?,?,?,?,?)",
                (invoice_id, staff_id, payment_at, amount_cents, payment_method,
                 transaction_reference, payment_result),
            )
        except sqlite3.IntegrityError as exc:
            if "Payments.transaction_reference" in str(exc):
                raise PaymentRuleError("Duplicate transaction reference") from exc
            raise
        payment_id = cursor.lastrowid
        if payment_result == "success":
            subscription_id = invoice["subscription_id"]
            _earn_on_success(db, subscription_id, payment_at)
    return get_payment(db, payment_id)


def get_payment(db, payment_id):
    """Return a complete stored attempt; payments are not edited or deleted."""
    payment_id = _positive_id(payment_id, "payment_id")
    result = db.execute(
        "SELECT payment_id,invoice_id,recorded_by_staff_id,payment_at,"
        "amount_cents,payment_method,transaction_reference,payment_result "
        "FROM Payments WHERE payment_id=?", (payment_id,),
    ).fetchone()
    if result is None:
        raise LookupError(f"Payment {payment_id} not found")
    return dict(result)


def payment_history(db, invoice_id):
    """List all attempts for an invoice, including failures, oldest first."""
    invoice_id = _positive_id(invoice_id, "invoice_id")
    _invoice(db, invoice_id)
    return [
        dict(row) for row in db.execute(
            "SELECT payment_id,invoice_id,recorded_by_staff_id,payment_at,"
            "amount_cents,payment_method,transaction_reference,payment_result "
            "FROM Payments WHERE invoice_id=? ORDER BY payment_at,payment_id",
            (invoice_id,),
        ).fetchall()
    ]
