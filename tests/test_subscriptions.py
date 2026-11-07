"""Issue #13: isolated tests for subscription enrollment and lifecycle."""
from pathlib import Path
import tempfile
import unittest

from database.connection import initialize_database
from services.members import create_member
from services.subscriptions import (
    SubscriptionNotFoundError, SubscriptionRuleError,
    create_subscription, get_roster, get_subscription, update_lifecycle,
)


class SubscriptionServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db = initialize_database(Path(self.temp.name) / "subscriptions.db")
        self.addCleanup(self.db.close)
        for plan_id, category, monthly, annual, max_members, commission in (
            (1, "individual", 3000, 30000, 1, 1000),
            (2, "family", 7000, 70000, 4, 3500),
        ):
            self.db.execute(
                "INSERT INTO MembershipPlans "
                "(plan_id,plan_name,plan_category,monthly_price_cents,"
                "annual_price_cents,max_members,signup_commission_cents,is_available)"
                " VALUES (?,?,?,?,?,?,?,1)",
                (plan_id, "Basic" if plan_id == 1 else "Family",
                 category, monthly, annual, max_members, commission),
            )
        self.db.execute(
            "INSERT INTO Staff(staff_id,first_name,last_name,email,role,"
            "employment_status) VALUES "
            "(1,'Front','Desk','front@demo.example','front_desk','active')"
        )
        self.db.commit()
        self.members = [
            create_member(
                self.db, first_name=f"Test{i}", last_name="Person",
                date_of_birth="1990-01-01", email=f"test{i}@demo.example",
            )
            for i in range(1, 7)
        ]

    def enroll(self, *, plan_id=1, primary_member_id=None,
               billing_frequency="monthly", member_ids=None, **options):
        return create_subscription(
            self.db, plan_id=plan_id,
            primary_member_id=self.members[0] if primary_member_id is None
            else primary_member_id,
            signup_staff_id=1, start_date="2026-10-01",
            billing_frequency=billing_frequency, member_ids=member_ids, **options,
        )

    def test_individual_signup_creates_primary_and_pending_commission(self):
        sub = self.enroll()
        roster = get_roster(self.db, sub["subscription_id"])
        self.assertEqual(sub["subscription_status"], "pending")
        self.assertEqual(sub["primary_member_id"], self.members[0])
        self.assertEqual(sub["signup_staff_id"], 1)
        self.assertEqual(sub["agreed_price_cents"], 3000)
        self.assertEqual(sub["billing_frequency"], "monthly")
        self.assertEqual(sub["auto_renew"], 1)
        self.assertEqual(len(roster), 1)
        self.assertEqual(roster[0]["family_relationship"], "self")
        commission = self.db.execute(
            "SELECT staff_id,amount_cents,commission_status FROM Commissions "
            "WHERE subscription_id=?", (sub["subscription_id"],)
        ).fetchone()
        self.assertEqual(tuple(commission), (1, 1000, "pending"))

    def test_family_signup_capacity_and_annual_pricing(self):
        sub = self.enroll(
            plan_id=2, billing_frequency="annual",
            member_ids=self.members[:4],
        )
        self.assertEqual(sub["agreed_price_cents"], 70000)
        roster = get_roster(self.db, sub["subscription_id"])
        self.assertEqual(len(roster), 4)
        self.assertEqual(
            {row["member_id"] for row in roster},
            set(self.members[:4]),
        )
        self.assertEqual(
            self.db.execute("SELECT amount_cents FROM Commissions "
                            "WHERE subscription_id=?", (sub["subscription_id"],)
            ).fetchone()[0], 3500,
        )

    def test_price_snapshots_survive_plan_price_changes(self):
        sub = self.enroll()
        self.db.execute(
            "UPDATE MembershipPlans SET monthly_price_cents=4500 WHERE plan_id=1"
        )
        self.db.commit()
        self.assertEqual(get_subscription(self.db, sub["subscription_id"])[
            "agreed_price_cents"], 3000)
        self.assertEqual(
            self.enroll(primary_member_id=self.members[1])["agreed_price_cents"],
            4500,
        )

    def test_invalid_family_rosters_roll_back_all_records(self):
        cases = [
            (1, self.members[:2]),
            (2, self.members[:5]),
            (2, [self.members[1]]),
            (2, [self.members[0], self.members[0]]),
            (2, [self.members[0], 9999]),
        ]
        for plan_id, roster in cases:
            with self.subTest(plan=plan_id, roster=roster):
                with self.assertRaises(SubscriptionRuleError):
                    self.enroll(plan_id=plan_id, member_ids=roster)
                for table in ("Subscriptions", "SubscriptionMembers", "Commissions"):
                    self.assertEqual(
                        self.db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0],
                        0,
                    )

    def test_overlapping_enrollment_rejected_for_any_family_member(self):
        first = self.enroll(plan_id=2, member_ids=self.members[:3])
        with self.assertRaises(SubscriptionRuleError):
            self.enroll(primary_member_id=self.members[1])
        with self.assertRaises(SubscriptionRuleError):
            self.enroll(plan_id=2, primary_member_id=self.members[4],
                        member_ids=[self.members[4], self.members[2]])
        self.assertEqual(self.db.execute(
            "SELECT COUNT(*) FROM Subscriptions").fetchone()[0], 1)
        self.assertEqual(self.db.execute(
            "SELECT COUNT(*) FROM Commissions").fetchone()[0], 1)
        self.assertEqual(len(get_roster(self.db, first["subscription_id"])), 3)

    def test_nonoverlapping_historical_enrollment_is_permitted(self):
        self.enroll(end_date="2026-10-31", auto_renew=False)
        later = create_subscription(
            self.db, plan_id=1, primary_member_id=self.members[0],
            signup_staff_id=1, start_date="2026-11-01",
            billing_frequency="monthly",
        )
        self.assertEqual(later["start_date"], "2026-11-01")

    def test_invalid_dates_frequency_and_renewal_rejected(self):
        cases = (
            {"end_date": "2026-09-30", "auto_renew": False},
            {"end_date": "2026-99-01", "auto_renew": False},
            {"start_date": "2026-02-30"},
            {"billing_frequency": "weekly"},
            {"auto_renew": 1},
            {"end_date": "2026-10-31"},
        )
        for options in cases:
            with self.subTest(options=options):
                params = dict(
                    plan_id=1, primary_member_id=self.members[0],
                    signup_staff_id=1, start_date="2026-10-01",
                    billing_frequency="monthly",
                )
                params.update(options)
                with self.assertRaises(SubscriptionRuleError):
                    create_subscription(self.db, **params)
        self.assertEqual(self.db.execute(
            "SELECT COUNT(*) FROM Subscriptions"
        ).fetchone()[0], 0)

    def test_missing_inactive_and_unavailable_records_rejected(self):
        with self.assertRaises(SubscriptionRuleError):
            self.enroll(plan_id=999)
        self.db.execute(
            "UPDATE MembershipPlans SET is_available=0 WHERE plan_id=1"
        )
        self.db.commit()
        with self.assertRaises(SubscriptionRuleError):
            self.enroll()
        self.db.execute(
            "UPDATE MembershipPlans SET is_available=1 WHERE plan_id=1"
        )
        self.db.execute(
            "UPDATE Members SET profile_status='inactive' WHERE member_id=?",
            (self.members[0],),
        )
        self.db.commit()
        with self.assertRaises(SubscriptionRuleError):
            self.enroll()
        self.db.execute(
            "UPDATE Members SET profile_status='active' WHERE member_id=?",
            (self.members[0],),
        )
        self.db.execute("UPDATE Staff SET employment_status='inactive' WHERE staff_id=1")
        self.db.commit()
        with self.assertRaises(SubscriptionRuleError):
            self.enroll()
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM Subscriptions").fetchone()[0], 0)

    def test_lifecycle_cancellation_auto_renew_and_end_date(self):
        sub = self.enroll()
        sub_id = sub["subscription_id"]
        canceled = update_lifecycle(
            self.db, sub_id, status="canceled",
            end_date="2026-12-31", auto_renew=False,
        )
        self.assertEqual(canceled["subscription_status"], "canceled")
        self.assertEqual(canceled["end_date"], "2026-12-31")
        self.assertEqual(canceled["auto_renew"], 0)
        self.assertEqual(canceled["agreed_price_cents"], sub["agreed_price_cents"])
        self.assertEqual(update_lifecycle(
            self.db, sub_id, auto_renew=False
        )["subscription_status"], "canceled")
        with self.assertRaises(SubscriptionRuleError):
            update_lifecycle(self.db, sub_id, status="active")

    def test_transition_requires_successful_payment_and_preserves_history(self):
        sub = self.enroll()
        sub_id = sub["subscription_id"]
        with self.assertRaises(SubscriptionRuleError):
            update_lifecycle(self.db, sub_id, status="active")
        self.db.execute(
            "INSERT INTO Invoices(subscription_id,billing_period_start,"
            "billing_period_end,issued_date,due_date,total_cents,created_at)"
            " VALUES (?,?,?,?,?,?,?)",
            (sub_id, "2026-10-01", "2026-10-31", "2026-10-01",
             "2026-10-05", 3000, "2026-10-01T08:00:00Z"),
        )
        invoice_id = self.db.execute("SELECT last_insert_rowid()").fetchone()[0]
        self.db.execute(
            "INSERT INTO Payments(invoice_id,recorded_by_staff_id,payment_at,"
            "amount_cents,payment_method,payment_result)"
            " VALUES (?,?,?,?,?,?)",
            (invoice_id, 1, "2026-10-02T08:00:00Z", 3000, "cash", "success"),
        )
        self.db.commit()
        active = update_lifecycle(self.db, sub_id, status="active")
        self.assertEqual(active["subscription_status"], "active")
        self.assertEqual(update_lifecycle(
            self.db, sub_id, status="suspended"
        )["subscription_status"], "suspended")
        self.assertEqual(update_lifecycle(
            self.db, sub_id, status="active"
        )["subscription_status"], "active")
        with self.assertRaises(SubscriptionRuleError):
            update_lifecycle(self.db, sub_id, status="pending")
        self.assertEqual(self.db.execute(
            "SELECT COUNT(*) FROM Payments").fetchone()[0], 1)

    def test_missing_subscription_and_invalid_lifecycle_updates(self):
        with self.assertRaises(SubscriptionNotFoundError):
            get_subscription(self.db, 999)
        with self.assertRaises(SubscriptionNotFoundError):
            get_roster(self.db, 999)
        sub_id = self.enroll()["subscription_id"]
        for changes in ({}, {"status": "invalid"},
                        {"end_date": "2026-09-30"}, {"auto_renew": 1},
                        {"status": "canceled"},
                        {"status": "expired", "auto_renew": False}):
            with self.subTest(changes=changes):
                with self.assertRaises(SubscriptionRuleError):
                    update_lifecycle(self.db, sub_id, **changes)
        self.assertEqual(get_subscription(self.db, sub_id)["subscription_status"], "pending")

    def test_canceling_renewal_does_not_remove_paid_through_date(self):
        sub = self.enroll()
        sub_id = sub["subscription_id"]
        self.db.execute(
            "UPDATE Subscriptions SET paid_through_date='2026-12-31' "
            "WHERE subscription_id=?", (sub_id,),
        )
        self.db.commit()
        updated = update_lifecycle(self.db, sub_id, auto_renew=False)
        self.assertEqual(updated["paid_through_date"], "2026-12-31")
        self.assertEqual(updated["subscription_status"], "pending")
        self.assertEqual(len(get_roster(self.db, sub_id)), 1)


if __name__ == "__main__":
    unittest.main()
