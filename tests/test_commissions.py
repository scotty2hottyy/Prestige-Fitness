"""Issue #17: commission snapshot, one-time earning and cancellation tests."""
from pathlib import Path
import tempfile
import unittest

from database.connection import initialize_database
from services.billing import generate_invoice, invoice_balance
from services.commissions import get_commission, CommissionNotFoundError
from services.members import create_member
from services.payments import record_payment
from services.subscriptions import create_subscription, update_lifecycle


class CommissionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db = initialize_database(Path(self.temp.name) / "commissions.db")
        self.addCleanup(self.db.close)
        plans = [
            (1, "Basic", "individual", 1, 1000),
            (2, "Premium", "individual", 1, 2000),
            (3, "Family", "family", 4, 3500),
            (4, "Family Plus", "family", 6, 5000),
        ]
        for plan_id, name, category, seats, amount in plans:
            self.db.execute(
                "INSERT INTO MembershipPlans (plan_id,plan_name,plan_category,"
                "max_members,monthly_price_cents,annual_price_cents,"
                "signup_commission_cents,is_available) VALUES (?,?,?,?,?,?,?,1)",
                (plan_id, name, category, seats, 10000, 100000, amount),
            )
        self.db.execute(
            "INSERT INTO Staff(staff_id,first_name,last_name,email,"
            "role,employment_status) VALUES "
            "(1,'Signup','Staff','signup@demo.example','front_desk','active')"
        )
        self.db.execute(
            "INSERT INTO Staff(staff_id,first_name,last_name,email,"
            "role,employment_status) VALUES "
            "(2,'Payment','Staff','payments@demo.example','front_desk','active')"
        )
        self.db.commit()
        self.members = [
            create_member(
                self.db, first_name=f"Demo{i}", last_name="Member",
                date_of_birth="1990-01-01", email=f"member{i}@demo.example",
            ) for i in range(1, 16)
        ]

    def signup(self, plan=1, primary_index=0, household=None):
        primary = self.members[primary_index]
        if household is None:
            household = [primary]
        subscription = create_subscription(
            self.db, plan_id=plan, primary_member_id=primary,
            signup_staff_id=1, billing_frequency="monthly",
            start_date="2026-10-01", member_ids=household,
        )
        return subscription["subscription_id"]

    def invoice(self, subscription_id):
        return generate_invoice(
            self.db, subscription_id, period_start="2026-10-01",
            period_end="2026-10-31", issued_date="2026-10-01",
            due_date="2026-10-05",
        )["invoice_id"]

    def attempt(self, invoice_id, *, result="success", amount=2000,
                payment_at="2026-10-03T10:00:00Z"):
        return record_payment(
            self.db, invoice_id, recorded_by_staff_id=2, payment_at=payment_at,
            amount_cents=amount, payment_method="cash",
            payment_result=result,
        )

    def test_all_plan_rates_are_snapshotted_at_signup(self):
        for plan_id, rate in ((1, 1000), (2, 2000), (3, 3500), (4, 5000)):
            sub = self.signup(plan_id, plan_id - 1)
            commission = get_commission(self.db, sub)
            self.assertEqual(commission["amount_cents"], rate)
            self.assertEqual(commission["commission_status"], "pending")
            self.assertEqual(commission["staff_id"], 1)
            self.assertIsNone(commission["earned_at"])
            self.assertIsNone(commission["paid_at"])
        self.assertEqual(
            self.db.execute("SELECT COUNT(*) FROM Commissions").fetchone()[0], 4
        )

    def test_family_roster_has_one_commission_not_one_per_member(self):
        sub = self.signup(plan=3, household=self.members[:4])
        self.assertEqual(self.db.execute(
            "SELECT COUNT(*) FROM SubscriptionMembers WHERE subscription_id=?",
            (sub,),
        ).fetchone()[0], 4)
        self.assertEqual(self.db.execute(
            "SELECT COUNT(*) FROM Commissions WHERE subscription_id=?",
            (sub,),
        ).fetchone()[0], 1)
        self.assertEqual(get_commission(self.db, sub)["amount_cents"], 3500)

    def test_failed_attempt_keeps_commission_pending(self):
        sub = self.signup()
        self.attempt(self.invoice(sub), result="failure", amount=10000)
        commission = get_commission(self.db, sub)
        self.assertEqual(commission["commission_status"], "pending")
        self.assertIsNone(commission["earned_at"])

    def test_first_successful_partial_payment_earns_commission(self):
        sub = self.signup(plan=3, household=self.members[:3])
        inv = self.invoice(sub)
        self.attempt(inv, result="failure")
        self.attempt(inv, result="success", amount=2000)
        commission = get_commission(self.db, sub)
        self.assertEqual(commission["commission_status"], "earned")
        self.assertEqual(commission["amount_cents"], 3500)
        self.assertEqual(commission["staff_id"], 1)
        self.assertEqual(commission["earned_at"], "2026-10-03T10:00:00Z")
        self.assertEqual(invoice_balance(
            self.db, inv, as_of="2026-10-04"
        )["balance_cents"], 8000)

    def test_later_success_does_not_create_or_reaward(self):
        sub = self.signup()
        inv = self.invoice(sub)
        self.attempt(inv, amount=2000, payment_at="2026-10-02T10:00:00Z")
        first = get_commission(self.db, sub)
        self.attempt(inv, amount=3000, payment_at="2026-10-04T10:00:00Z")
        second = get_commission(self.db, sub)
        self.assertEqual(first, second)
        self.assertEqual(self.db.execute(
            "SELECT COUNT(*) FROM Commissions WHERE subscription_id=?", (sub,)
        ).fetchone()[0], 1)

    def test_plan_rate_change_does_not_change_commission_snapshot(self):
        sub = self.signup()
        self.db.execute(
            "UPDATE MembershipPlans SET signup_commission_cents=9000 WHERE plan_id=1"
        )
        self.db.commit()
        self.assertEqual(get_commission(self.db, sub)["amount_cents"], 1000)
        second = self.signup(primary_index=1)
        self.assertEqual(get_commission(self.db, second)["amount_cents"], 9000)

    def test_payment_processor_does_not_replace_signup_employee(self):
        sub = self.signup()
        self.attempt(self.invoice(sub))
        commission = get_commission(self.db, sub)
        self.assertEqual(commission["staff_id"], 1)
        self.assertEqual(self.db.execute(
            "SELECT signup_staff_id FROM Subscriptions WHERE subscription_id=?",
            (sub,),
        ).fetchone()[0], 1)
        self.assertEqual(self.db.execute(
            "SELECT recorded_by_staff_id FROM Payments LIMIT 1"
        ).fetchone()[0], 2)

    def test_cancel_before_any_success_voids_pending_commission(self):
        sub = self.signup()
        update_lifecycle(self.db, sub, status="canceled", auto_renew=False)
        commission = get_commission(self.db, sub)
        self.assertEqual(commission["commission_status"], "voided")
        self.assertIsNone(commission["earned_at"])
        self.assertIsNone(commission["paid_at"])

    def test_failed_attempt_then_canceled_still_voids(self):
        sub = self.signup()
        self.attempt(self.invoice(sub), result="failure")
        update_lifecycle(self.db, sub, status="canceled", auto_renew=False)
        self.assertEqual(get_commission(self.db, sub)["commission_status"], "voided")
        self.assertEqual(self.db.execute(
            "SELECT COUNT(*) FROM Payments WHERE payment_result='failure'"
        ).fetchone()[0], 1)

    def test_cancel_after_earned_never_reverses(self):
        sub = self.signup()
        self.attempt(self.invoice(sub))
        earned = get_commission(self.db, sub)
        update_lifecycle(self.db, sub, status="canceled", auto_renew=False)
        self.assertEqual(get_commission(self.db, sub), earned)

    def test_post_cancellation_debt_payment_does_not_revive_voided_commission(self):
        sub = self.signup()
        inv = self.invoice(sub)
        update_lifecycle(self.db, sub, status="canceled", auto_renew=False)
        before = get_commission(self.db, sub)
        self.assertEqual(before["commission_status"], "voided")
        self.attempt(inv, amount=1000)
        self.assertEqual(get_commission(self.db, sub), before)
        self.assertEqual(invoice_balance(
            self.db, inv, as_of="2026-10-04"
        )["paid_cents"], 1000)

    def test_renewal_option_off_alone_does_not_void_pending(self):
        sub = self.signup()
        update_lifecycle(self.db, sub, auto_renew=False)
        self.assertEqual(get_commission(self.db, sub)["commission_status"], "pending")

    def test_commission_earned_and_payment_are_atomic_on_missing_commission(self):
        sub = self.signup()
        inv = self.invoice(sub)
        self.db.execute("DELETE FROM Commissions WHERE subscription_id=?", (sub,))
        self.db.commit()
        with self.assertRaises(CommissionNotFoundError):
            self.attempt(inv)
        self.assertEqual(self.db.execute(
            "SELECT COUNT(*) FROM Payments WHERE invoice_id=?", (inv,)
        ).fetchone()[0], 0)

    def test_commission_records_survive_member_deactivation(self):
        sub = self.signup()
        self.attempt(self.invoice(sub))
        before = get_commission(self.db, sub)
        self.db.execute(
            "UPDATE Members SET profile_status='inactive' WHERE member_id=?",
            (self.members[0],),
        )
        self.db.commit()
        self.assertEqual(get_commission(self.db, sub), before)

    def test_paid_commission_not_reversed_on_cancellation(self):
        sub = self.signup()
        self.attempt(self.invoice(sub))
        self.db.execute(
            "UPDATE Commissions SET commission_status='paid',"
            "paid_at='2026-10-04T10:00:00Z' WHERE subscription_id=?", (sub,),
        )
        self.db.commit()
        before = get_commission(self.db, sub)
        update_lifecycle(self.db, sub, status="canceled", auto_renew=False)
        self.assertEqual(get_commission(self.db, sub), before)


if __name__ == "__main__":
    unittest.main()
