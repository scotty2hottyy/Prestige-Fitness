"""Issue #14: family roster dates, seat limits, overlap and history."""
from pathlib import Path
import tempfile
import unittest

from database.connection import initialize_database
from services.family_roster import (
    add_family_member, remove_family_member, roster_on_date,
)
from services.members import create_member
from services.subscriptions import (
    SubscriptionRuleError, create_subscription, get_roster,
)


class FamilyRosterTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db = initialize_database(Path(self.temp.name) / "roster.db")
        self.addCleanup(self.db.close)
        for plan_id, category, max_members in (
            (1, "individual", 1), (2, "family", 4),
            (3, "family", 6),
        ):
            self.db.execute(
                "INSERT INTO MembershipPlans(plan_id,plan_name,plan_category,"
                "monthly_price_cents,annual_price_cents,max_members,"
                "signup_commission_cents,is_available) "
                "VALUES (?,?,?,?,?,?,?,1)",
                (plan_id, f"Plan {plan_id}", category, 3000, 30000,
                 max_members, 3500),
            )
        self.db.execute(
            "INSERT INTO Staff(staff_id,first_name,last_name,email,role,"
            "employment_status) VALUES "
            "(1,'Front','Desk','staff@demo.example','front_desk','active')"
        )
        self.db.commit()
        self.members = [
            create_member(self.db, first_name=f"Member{n}", last_name="Example",
                          email=f"m{n}@demo.example", date_of_birth="1990-01-01")
            for n in range(1, 10)
        ]

    def enroll(self, primary=0, plan=2, members=None, start="2026-08-01",
               end=None):
        if members is None:
            members = [self.members[primary]]
        return create_subscription(
            self.db, plan_id=plan, primary_member_id=self.members[primary],
            signup_staff_id=1, billing_frequency="monthly",
            start_date=start, end_date=end, auto_renew=end is None,
            member_ids=members,
        )["subscription_id"]

    def test_add_member_with_relationship_and_dated_roster(self):
        sub = self.enroll()
        record = add_family_member(
            self.db, sub, self.members[1],
            joined_date="2026-09-01", relationship="child",
        )
        self.assertEqual(record["family_relationship"], "child")
        self.assertEqual(record["joined_date"], "2026-09-01")
        self.assertIsNone(record["left_date"])
        self.assertEqual(len(roster_on_date(self.db, sub, "2026-08-31")), 1)
        self.assertEqual(len(roster_on_date(self.db, sub, "2026-09-01")), 2)
        self.assertEqual(len(get_roster(self.db, sub)), 2)

    def test_capacity_counts_primary_and_rejects_fifth_seat(self):
        sub = self.enroll()
        for idx in (1, 2, 3):
            add_family_member(self.db, sub, self.members[idx],
                              joined_date="2026-09-01")
        with self.assertRaises(SubscriptionRuleError):
            add_family_member(self.db, sub, self.members[4],
                              joined_date="2026-09-01")
        self.assertEqual(len(get_roster(self.db, sub)), 4)
        self.assertEqual(len(roster_on_date(self.db, sub, "2026-09-01")), 4)

    def test_removal_preserves_historical_row_and_inclusive_last_day(self):
        sub = self.enroll()
        add_family_member(self.db, sub, self.members[1],
                          joined_date="2026-09-01")
        departed = remove_family_member(
            self.db, sub, self.members[1], left_date="2026-09-30"
        )
        self.assertEqual(departed["left_date"], "2026-09-30")
        self.assertEqual(len(roster_on_date(self.db, sub, "2026-09-30")), 2)
        self.assertEqual(len(roster_on_date(self.db, sub, "2026-10-01")), 1)
        self.assertEqual(len(get_roster(self.db, sub)), 2)
        self.assertEqual(self.db.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_reenroll_after_departure_keeps_two_dated_rows(self):
        sub = self.enroll()
        add_family_member(self.db, sub, self.members[1],
                          joined_date="2026-09-01")
        remove_family_member(self.db, sub, self.members[1],
                             left_date="2026-09-30")
        add_family_member(self.db, sub, self.members[1],
                          joined_date="2026-10-01", relationship="spouse")
        records = [row for row in get_roster(self.db, sub)
                   if row["member_id"] == self.members[1]]
        self.assertEqual(len(records), 2)
        self.assertEqual([row["left_date"] for row in records],
                         ["2026-09-30", None])
        self.assertEqual(len(roster_on_date(self.db, sub, "2026-10-01")), 2)

    def test_overlapping_new_family_enrollment_is_denied(self):
        first = self.enroll()
        second = self.enroll(primary=3)
        add_family_member(self.db, first, self.members[1],
                          joined_date="2026-08-15")
        with self.assertRaises(SubscriptionRuleError):
            add_family_member(self.db, second, self.members[1],
                              joined_date="2026-09-01")
        self.assertEqual(len(get_roster(self.db, second)), 1)

    def test_transfer_after_departure_is_allowed(self):
        first = self.enroll()
        second = self.enroll(primary=3)
        add_family_member(self.db, first, self.members[1],
                          joined_date="2026-08-15")
        remove_family_member(self.db, first, self.members[1],
                             left_date="2026-09-30")
        add_family_member(self.db, second, self.members[1],
                          joined_date="2026-10-01")
        self.assertEqual(len(roster_on_date(self.db, first, "2026-10-01")), 1)
        self.assertEqual(len(roster_on_date(self.db, second, "2026-10-01")), 2)

    def test_primary_cannot_be_added_or_removed(self):
        sub = self.enroll()
        with self.assertRaises(SubscriptionRuleError):
            add_family_member(self.db, sub, self.members[0],
                              joined_date="2026-09-01")
        with self.assertRaises(SubscriptionRuleError):
            remove_family_member(self.db, sub, self.members[0],
                                 left_date="2026-09-30")
        self.assertEqual(len(get_roster(self.db, sub)), 1)

    def test_invalid_dates_and_missing_members_are_rejected(self):
        sub = self.enroll(end="2026-12-31")
        for date_value in ("2026-07-31", "2026-02-30", "2027-01-01"):
            with self.subTest(date=date_value):
                with self.assertRaises(SubscriptionRuleError):
                    add_family_member(self.db, sub, self.members[1],
                                      joined_date=date_value)
        with self.assertRaises(SubscriptionRuleError):
            add_family_member(self.db, sub, 99999,
                              joined_date="2026-09-01")
        with self.assertRaises(SubscriptionRuleError):
            add_family_member(self.db, sub, self.members[1],
                              joined_date="2026-09-01", relationship="self")
        self.assertEqual(len(get_roster(self.db, sub)), 1)

    def test_cannot_add_to_individual_or_terminal_subscription(self):
        individual = self.enroll(plan=1)
        with self.assertRaises(SubscriptionRuleError):
            add_family_member(self.db, individual, self.members[1],
                              joined_date="2026-09-01")
        family = self.enroll(primary=3)
        self.db.execute(
            "UPDATE Subscriptions SET subscription_status='canceled',"
            "auto_renew=0 WHERE subscription_id=?", (family,)
        )
        self.db.commit()
        with self.assertRaises(SubscriptionRuleError):
            add_family_member(self.db, family, self.members[4],
                              joined_date="2026-09-01")
        self.assertEqual(len(get_roster(self.db, family)), 1)

    def test_invalid_removal_keeps_record_unchanged(self):
        sub = self.enroll()
        add_family_member(self.db, sub, self.members[1],
                          joined_date="2026-09-01")
        for last_date in ("2026-08-31", "not-a-date"):
            with self.subTest(last_date=last_date):
                with self.assertRaises(SubscriptionRuleError):
                    remove_family_member(
                        self.db, sub, self.members[1], left_date=last_date
                    )
        with self.assertRaises(SubscriptionRuleError):
            remove_family_member(self.db, sub, self.members[2],
                                 left_date="2026-09-30")
        self.assertIsNone(get_roster(self.db, sub)[1]["left_date"])

    def test_future_reservation_does_not_exceed_capacity(self):
        sub = self.enroll()
        for idx in (1, 2):
            add_family_member(self.db, sub, self.members[idx],
                              joined_date="2026-08-15")
        add_family_member(self.db, sub, self.members[3],
                          joined_date="2026-11-01")
        with self.assertRaises(SubscriptionRuleError):
            add_family_member(self.db, sub, self.members[4],
                              joined_date="2026-09-01")
        self.assertEqual(len(get_roster(self.db, sub)), 4)

    def test_seat_freed_after_leave_permits_replacement(self):
        sub = self.enroll()
        for idx in (1, 2, 3):
            add_family_member(self.db, sub, self.members[idx],
                              joined_date="2026-09-01")
        remove_family_member(self.db, sub, self.members[1],
                             left_date="2026-09-30")
        add_family_member(self.db, sub, self.members[4],
                          joined_date="2026-10-01")
        self.assertEqual(len(roster_on_date(self.db, sub, "2026-10-01")), 4)
        self.assertEqual(len(get_roster(self.db, sub)), 5)

    def test_member_profile_must_be_active(self):
        sub = self.enroll()
        self.db.execute("UPDATE Members SET profile_status='inactive' WHERE member_id=?",
                        (self.members[1],))
        self.db.commit()
        with self.assertRaises(SubscriptionRuleError):
            add_family_member(self.db, sub, self.members[1],
                              joined_date="2026-09-01")
        self.assertEqual(len(get_roster(self.db, sub)), 1)


if __name__ == "__main__":
    unittest.main()
