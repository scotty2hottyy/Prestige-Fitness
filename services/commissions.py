"""Signup commission lifecycle (Issue #17).

The signup service creates exactly one pending commission per subscription.
These helpers run INSIDE callers' existing transactions; they never commit.
"""
class CommissionNotFoundError(LookupError):
    """A subscription does not have its required commission record."""


class CommissionRuleError(ValueError):
    """An invalid attempt to change a commission."""


def get_commission(db, subscription_id):
    """Return the single commission for a subscription."""
    if type(subscription_id) is not int or subscription_id <= 0:
        raise CommissionRuleError("subscription_id must be a positive integer")
    row = db.execute(
        "SELECT c.* FROM Commissions c WHERE c.subscription_id=?",
        (subscription_id,),
    ).fetchone()
    if row is None:
        existing = db.execute(
            "SELECT 1 FROM Subscriptions WHERE subscription_id=?",
            (subscription_id,),
        ).fetchone()
        if existing is None:
            raise CommissionNotFoundError(f"Subscription {subscription_id} not found")
        raise CommissionNotFoundError(
            f"Subscription {subscription_id} has no commission record"
        )
    return dict(row)


def _earn_on_success(db, subscription_id, payment_at):
    """Earn once upon first successful payment; preserve original staff/amount.

    A later success never changes earned_at, including for already paid
    commissions. A voided commission cannot be revived.
    """
    commission = get_commission(db, subscription_id)
    if commission["commission_status"] == "pending":
        db.execute(
            "UPDATE Commissions SET commission_status='earned',earned_at=? "
            "WHERE commission_id=? AND commission_status='pending'",
            (payment_at, commission["commission_id"]),
        )
    elif commission["commission_status"] == "voided":
        raise CommissionRuleError("Voided signup commission cannot be earned")
    return get_commission(db, subscription_id)


def _void_unearned_on_cancellation(db, subscription_id):
    """Void an unearned commission when signup is canceled.

    Earned/paid commissions stay unchanged, as approved. A previously voided
    commission stays voided. No historical invoice or payment is changed.
    """
    commission = get_commission(db, subscription_id)
    if commission["commission_status"] == "pending":
        db.execute(
            "UPDATE Commissions SET commission_status='voided' "
            "WHERE commission_id=? AND commission_status='pending'",
            (commission["commission_id"],),
        )
    return get_commission(db, subscription_id)
