"""Issue #15: isolated invoice generation and derived-balance tests."""
from pathlib import Path
import tempfile
import unittest

from database.connection import initialize_database
from services.billing import (
    BillingRuleError, InvoiceNotFoundError,
    generate_invoice, invoice_balance, subscription_balance,
)
from services.members import create_member
from services.subscriptions import create_subscription, SubscriptionRuleError


class BillingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db = initialize_database(Path(self.temp.name) / "billing.db")
        self.addCleanup(self.db.close)
        self.db.execute(
            "INSERT INTO MembershipPlans(plan_id,plan_name,plan_category,"
            "monthly_price_cents,annual_price_cents,max_members,"
            "signup_commission_cents,is_available) "
            "VALUES (1,'Basic','individual',8000,80000,1,1000,1)"
        )
        self.db.execute(
            "INSERT INTO Staff(staff_id,first_name,last_name,email,role,"
            "employment_status) VALUES "
            "(1,'Front','Desk','staff@demo.example','front_desk','active')"
        )
        self.db.commit()
        member = create_member(
            self.db, first_name="Example", last_name="Member",
            email="member@demo.example", date_of_birth="1990-01-01",
        )
        self.sub = create_subscription(
            self.db, plan_id=1, primary_member_id=member,
            signup_staff_id=1, start_date="2026-10-01",
            billing_frequency="monthly",
        )["subscription_id"]

    def generate(self, **changes):
        args = dict(subscription_id=self.sub, period_start="2026-10-01",
                    period_end="2026-10-31", issued_date="2026-10-01",
                    due_date="2026-10-05")
        args.update(changes)
        return generate_invoice(self.db, **args)

    def payment(self, invoice_id, cents, *, success=True):
        row = self.db.execute(
            "INSERT INTO Payments(invoice_id,recorded_by_staff_id,payment_at,"
            "amount_cents,payment_method,payment_result) "
            "VALUES (?,1,'2026-10-03T10:00:00Z',?,'cash',?)",
            (invoice_id, cents, "success" if success else "failure"),
        )
        self.db.commit()
        return row.lastrowid

    def test_create_monthly_invoice_with_exact_cents(self):
        result = self.generate()
        self.assertEqual(result["total_cents"], 8000)
        self.assertEqual(result["billing_period_start"], "2026-10-01")
        self.assertEqual(result["billing_period_end"], "2026-10-31")
        self.assertEqual(result["issued_date"], "2026-10-01")
        self.assertEqual(result["due_date"], "2026-10-05")
        self.assertEqual(invoice_balance(self.db, result["invoice_id"],
                                         as_of="2026-10-04")["display_status"], "unpaid")

    def test_repeat_billing_is_idempotent_and_keeps_original_invoice(self):
        original = self.generate()
        self.payment(original["invoice_id"], 3000)
        self.db.execute(
            "UPDATE MembershipPlans SET monthly_price_cents=9999 WHERE plan_id=1"
        )
        self.db.commit()
        repeated = self.generate(due_date="2026-10-08")
        self.assertEqual(repeated, original)
        self.assertEqual(self.db.execute(
            "SELECT COUNT(*) FROM Invoices"
        ).fetchone()[0], 1)
        self.assertEqual(invoice_balance(self.db, original["invoice_id"],
                                         as_of="2026-10-04")["paid_cents"], 3000)

    def test_sequential_monthly_periods_do_not_overlap(self):
        first = self.generate()
        second = self.generate(period_start="2026-11-01",
                               period_end="2026-11-30",
                               issued_date="2026-11-01",
                               due_date="2026-11-05")
        self.assertNotEqual(first["invoice_id"], second["invoice_id"])
        self.assertEqual(second["total_cents"], 8000)
        self.assertEqual(subscription_balance(self.db, self.sub,
                                               as_of="2026-11-02")[
            "outstanding_cents"], 16000)

    def test_annual_billing(self):
        member = create_member(
            self.db, first_name="Annual", last_name="Member",
            email="annual@demo.example", date_of_birth="1990-01-01"
        )
        sub = create_subscription(
            self.db, plan_id=1, primary_member_id=member, signup_staff_id=1,
            start_date="2026-10-01", billing_frequency="annual",
        )["subscription_id"]
        result = generate_invoice(
            self.db, sub, period_start="2026-10-01",
            period_end="2027-09-30", issued_date="2026-10-01",
            due_date="2026-10-05"
        )
        self.assertEqual(result["total_cents"], 80000)
        self.assertEqual(result["billing_period_end"], "2027-09-30")

    def test_unpaid_partial_paid_and_failed_payments(self):
        invoice = self.generate()
        key = invoice["invoice_id"]
        self.payment(key, 8000, success=False)
        before = invoice_balance(self.db, key, as_of="2026-10-04")
        self.assertEqual((before["paid_cents"], before["balance_cents"],
                          before["display_status"]), (0, 8000, "unpaid"))
        self.payment(key, 3000)
        partial = invoice_balance(self.db, key, as_of="2026-10-04")
        self.assertEqual((partial["paid_cents"], partial["balance_cents"],
                          partial["display_status"]), (3000, 5000, "partial"))
        self.payment(key, 5000)
        paid = invoice_balance(self.db, key, as_of="2026-10-20")
        self.assertEqual((paid["paid_cents"], paid["balance_cents"],
                          paid["display_status"]), (8000, 0, "paid"))

    def test_overdue_takes_precedence_over_partial(self):
        key = self.generate()["invoice_id"]
        self.payment(key, 3000)
        before = invoice_balance(self.db, key, as_of="2026-10-05")
        after = invoice_balance(self.db, key, as_of="2026-10-06")
        self.assertEqual(before["display_status"], "partial")
        self.assertEqual(after["display_status"], "overdue")
        self.assertEqual(after["balance_cents"], 5000)

    def test_voided_invoice_excluded_from_account_balance(self):
        invoice = self.generate()
        self.db.execute("UPDATE Invoices SET is_voided=1 WHERE invoice_id=?",
                        (invoice["invoice_id"],))
        self.db.commit()
        item = invoice_balance(self.db, invoice["invoice_id"],
                               as_of="2026-11-01")
        self.assertEqual(item["display_status"], "voided")
        self.assertEqual(item["outstanding_cents"], 0)
        self.assertEqual(item["balance_cents"], 8000)
        self.assertEqual(subscription_balance(self.db, self.sub,
                                               as_of="2026-11-01")[
            "outstanding_cents"], 0)

    def test_invalid_dates_period_lengths_and_overlaps_roll_back(self):
        self.generate()
        for changes in (
            {"period_start": "2026-10-15", "period_end": "2026-11-14"},
            {"period_start": "2026-10-01", "period_end": "2026-11-30"},
            {"period_start": "2026-09-01", "period_end": "2026-09-30"},
            {"period_start": "2026-10-15", "period_end": "2026-11-14",
             "issued_date": "2026-10-15", "due_date": "2026-10-19"},
            {"period_start": "2026-11-01", "period_end": "2026-11-30",
             "issued_date": "2026-11-01", "due_date": "2026-10-20"},
            {"period_start": "2026-11-01", "period_end": "2026-11-30",
             "issued_date": "2026-12-01", "due_date": "2026-12-05"},
            {"period_start": "2026-02-30"},
        ):
            with self.subTest(changes=changes):
                with self.assertRaises((BillingRuleError, SubscriptionRuleError)):
                    self.generate(**changes)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM Invoices").fetchone()[0], 1)

    def test_dated_anniversary_and_explicit_ambiguity_rejection(self):
        member = create_member(
            self.db, first_name="Second", last_name="Member",
            email="second@demo.example", date_of_birth="1990-01-01",
        )
        sub = create_subscription(
            self.db, plan_id=1, primary_member_id=member, signup_staff_id=1,
            start_date="2026-10-15", billing_frequency="monthly",
        )["subscription_id"]
        result = generate_invoice(
            self.db, sub, period_start="2026-10-15",
            period_end="2026-11-14", issued_date="2026-10-15",
            due_date="2026-10-20",
        )
        self.assertEqual(result["total_cents"], 8000)
        with self.assertRaises(BillingRuleError):
            generate_invoice(
                self.db, sub, period_start="2026-10-31",
                period_end="2026-11-29", issued_date="2026-10-31",
                due_date="2026-11-04"
            )

    def test_existing_invoice_read_only_on_retry_after_plan_change(self):
        invoice = self.generate()
        self.db.execute(
            "UPDATE Subscriptions SET agreed_price_cents=11000 WHERE subscription_id=?",
            (self.sub,),
        )
        self.db.commit()
        same = self.generate()
        later = self.generate(period_start="2026-11-01",
                              period_end="2026-11-30",
                              issued_date="2026-11-01",
                              due_date="2026-11-05")
        self.assertEqual(same["total_cents"], 8000)
        self.assertEqual(later["total_cents"], 11000)

    def test_pending_plan_change_blocks_billing_at_effective_date(self):
        self.db.execute(
            "UPDATE Subscriptions SET pending_plan_id=1,"
            "pending_plan_effective_date='2026-11-01' "
            "WHERE subscription_id=?", (self.sub,),
        )
        self.db.commit()
        self.generate()
        with self.assertRaises(BillingRuleError):
            self.generate(period_start="2026-11-01",
                          period_end="2026-11-30",
                          issued_date="2026-11-01",
                          due_date="2026-11-05")
        self.assertEqual(self.db.execute(
            "SELECT COUNT(*) FROM Invoices").fetchone()[0], 1)

    def test_invoice_and_subscription_lookup_validation(self):
        self.assertEqual(subscription_balance(self.db, self.sub,
                                               as_of="2026-10-01")[
            "outstanding_cents"], 0)
        with self.assertRaises(InvoiceNotFoundError):
            invoice_balance(self.db, 999, as_of="2026-10-01")
        with self.assertRaises(SubscriptionRuleError):
            subscription_balance(self.db, 0, as_of="2026-10-01")


if __name__ == "__main__":
    unittest.main()
