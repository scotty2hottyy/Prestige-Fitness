"""Dated family roster changes (Issue #14).

Storage service: calling routes must enforce staff-only roster editing.
Membership dates here do NOT determine paid/check-in eligibility.
"""
from datetime import timedelta

from database.connection import transaction
from services.subscriptions import (
    SubscriptionRuleError,
    _check_no_overlap,
    _date,
    _id,
    _row,
    _validate_member,
    get_subscription,
)

RELATIONSHIPS = {"spouse", "child", "other"}


def _effective_rows(db, subscription_id, on_date):
    return [
        dict(row) for row in db.execute(
            "SELECT * FROM SubscriptionMembers "
            "WHERE subscription_id=? AND joined_date<=? "
            "AND (left_date IS NULL OR left_date>=?) "
            "ORDER BY subscription_member_id",
            (subscription_id, on_date, on_date),
        ).fetchall()
    ]


def roster_on_date(db, subscription_id, on_date):
    """List household members covered by their roster dates only.

    This is NOT a check-in eligibility decision; subscription status, paid
    coverage, overdue-grace rules and member profile still need checking.
    """
    get_subscription(db, subscription_id)
    day = _date(on_date, "on_date")
    return _effective_rows(db, subscription_id, day.isoformat())


def _current_or_future_capacity(db, subscription_id, max_members, start_date):
    """Check capacity at effective boundaries, not just the current instant."""
    rows = db.execute(
        "SELECT joined_date,left_date FROM SubscriptionMembers "
        "WHERE subscription_id=?",
        (subscription_id,),
    ).fetchall()
    boundaries = {start_date}
    for row in rows:
        if row["joined_date"] >= start_date:
            boundaries.add(row["joined_date"])
        if row["left_date"] is not None:
            day_after = (_date(row["left_date"], "left_date")
                         + timedelta(days=1)).isoformat()
            if day_after >= start_date:
                boundaries.add(day_after)
    for boundary in sorted(boundaries):
        count = sum(row["joined_date"] <= boundary and (
            row["left_date"] is None or row["left_date"] >= boundary
        ) for row in rows)
        if count > max_members:
            raise SubscriptionRuleError(
                "Plan capacity exceeded on " + boundary
            )


def add_family_member(
    db, subscription_id, member_id, *, joined_date, relationship="other",
):
    """Enroll an additional member; leave prior memberships unchanged.

    Every insert and all validations occur in one transaction. Dates are
    inclusive; an individual can enter another subscription the day after
    the old roster's leave date.
    """
    subscription_id = _id(subscription_id, "subscription_id")
    member_id = _id(member_id, "member_id")
    joined = _date(joined_date, "joined_date")
    if relationship not in RELATIONSHIPS:
        raise SubscriptionRuleError("relationship must be spouse, child or other")

    with transaction(db):
        subscription = get_subscription(db, subscription_id)
        if subscription["subscription_status"] in ("canceled", "expired"):
            raise SubscriptionRuleError("Cannot add to a terminal subscription")
        plan = _row(db, "MembershipPlans", "plan_id", subscription["plan_id"])
        if plan["plan_category"] != "family":
            raise SubscriptionRuleError("Roster additions require a family plan")
        if joined < _date(subscription["start_date"], "start_date"):
            raise SubscriptionRuleError("joined_date precedes subscription start")
        end = (_date(subscription["end_date"], "end_date")
               if subscription["end_date"] else None)
        if end and joined > end:
            raise SubscriptionRuleError("joined_date exceeds subscription end")
        if member_id == subscription["primary_member_id"]:
            raise SubscriptionRuleError("Primary holder already belongs to roster")
        _validate_member(db, member_id)

        # A member may rejoin after a previous closed roster interval,
        # but historical dates for that member must never overlap.
        own_rows = db.execute(
            "SELECT joined_date,left_date FROM SubscriptionMembers "
            "WHERE subscription_id=? AND member_id=?",
            (subscription_id, member_id),
        ).fetchall()
        for row in own_rows:
            previous_start = _date(row["joined_date"], "joined_date")
            previous_end = (_date(row["left_date"], "left_date")
                            if row["left_date"] else None)
            if previous_end is None or joined <= previous_end:
                raise SubscriptionRuleError("Member already has an overlapping roster entry")
            if previous_start > joined:
                raise SubscriptionRuleError("Cannot insert overlapping historical membership")
        _check_no_overlap(db, [member_id], joined, end,
                          exclude_subscription_id=subscription_id)
        cursor = db.execute(
            "INSERT INTO SubscriptionMembers "
            "(subscription_id,member_id,family_relationship,joined_date) "
            "VALUES (?,?,?,?)",
            (subscription_id, member_id, relationship, joined.isoformat()),
        )
        _current_or_future_capacity(
            db, subscription_id, plan["max_members"], joined.isoformat()
        )
        record_id = cursor.lastrowid
    return dict(db.execute(
        "SELECT * FROM SubscriptionMembers WHERE subscription_member_id=?",
        (record_id,),
    ).fetchone())


def remove_family_member(db, subscription_id, member_id, *, left_date):
    """Close the most recent open non-primary roster row, preserving history.

    left_date is the LAST day the member belongs to this household. A
    different subscription can start on the following calendar day.
    """
    subscription_id = _id(subscription_id, "subscription_id")
    member_id = _id(member_id, "member_id")
    departure = _date(left_date, "left_date")

    with transaction(db):
        subscription = get_subscription(db, subscription_id)
        if member_id == subscription["primary_member_id"]:
            raise SubscriptionRuleError("Cannot remove a subscription primary holder")
        row = db.execute(
            "SELECT * FROM SubscriptionMembers "
            "WHERE subscription_id=? AND member_id=? AND left_date IS NULL "
            "ORDER BY subscription_member_id DESC LIMIT 1",
            (subscription_id, member_id),
        ).fetchone()
        if row is None:
            raise SubscriptionRuleError("Member has no open roster entry")
        joined = _date(row["joined_date"], "joined_date")
        if departure < joined:
            raise SubscriptionRuleError("left_date precedes joined_date")
        if (subscription["end_date"] is not None
                and departure > _date(subscription["end_date"], "end_date")):
            raise SubscriptionRuleError("left_date exceeds subscription end")
        db.execute(
            "UPDATE SubscriptionMembers SET left_date=? "
            "WHERE subscription_member_id=?",
            (departure.isoformat(), row["subscription_member_id"]),
        )
        record_id = row["subscription_member_id"]
    return dict(db.execute(
        "SELECT * FROM SubscriptionMembers WHERE subscription_member_id=?",
        (record_id,),
    ).fetchone())
