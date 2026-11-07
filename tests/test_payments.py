"""Issue #16: isolated simulated payment recording and history tests."""
from pathlib import Path
import tempfile
import unittest

from database.connection import initialize_database
from services.billing import generate_invoice, invoice_balance, InvoiceNotFoundError
from services.members import create_member
from services.payments import (
    PaymentRuleError, get_payment, payment_history, record_payment,
)
from services.subscriptions import create_subscription


class PaymentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db = initialize_database(Path(self.temp.name) / "payments.db")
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
            self.db, first_name="Demo", last_name="Member",
            date_of_birth="1990-01-01", email="member@demo.example",
        )
        sub = create_subscription(
            self.db, plan_id=1, primary_member_id=member,
            signup_staff_id=1, start_date="2026-10-01",
            billing_frequency="monthly",
        )
        self.sub_id = sub["subscription_id"]
        self.invoice_id = generate_invoice(
            self.db, self.sub_id, period_start="2026-10-01",
            period_end="2026-10-31", issued_date="2026-10-01",
            due_date="2026-10-05",
        )["invoice_id"]

    def attempt(self, cents=8000, result="success", method="cash", **changes):
        values = dict(
            recorded_by_staff_id=1, payment_at="2026-10-03T10:00:00Z",
            amount_cents=cents, payment_method=method, payment_result=result,
        )
        values.update(changes)
        return record_payment(self.db, self.invoice_id, **values)

    def balance(self, on="2026-10-04"):
        return invoice_balance(self.db, self.invoice_id, as_of=on)

    def test_full_success_and_cents_exact(self):
        payment = self.attempt()
        self.assertEqual(payment["amount_cents"], 8000)
        self.assertEqual(payment["payment_result"], "success")
        self.assertEqual(payment["payment_method"], "cash")
        self.assertEqual(self.balance()["paid_cents"], 8000)
        self.assertEqual(self.balance()["balance_cents"], 0)
        self.assertEqual(self.balance()["display_status"], "paid")

    def test_partial_then_full_success(self):
        self.attempt(3000, method="card", transaction_reference="SIM-001")
        partial = self.balance()
        self.assertEqual((partial["paid_cents"], partial["balance_cents"],
                          partial["display_status"]), (3000, 5000, "partial"))
        self.attempt(5000, method="bank_transfer", transaction_reference="SIM-002")
        self.assertEqual(self.balance()["balance_cents"], 0)
        self.assertEqual([p["payment_method"] for p in payment_history(
            self.db, self.invoice_id,
        )], ["card", "bank_transfer"])

    def test_failed_attempt_does_not_reduce_balance(self):
        self.attempt(8000, result="failure", method="card")
        self.attempt(8000, result="success", method="cash")
        self.assertEqual(self.balance()["paid_cents"], 8000)
        self.assertEqual(len(payment_history(self.db, self.invoice_id)), 2)
        self.assertEqual(self.db.execute(
            "SELECT COUNT(*) FROM Payments WHERE payment_result='failure'"
        ).fetchone()[0], 1)

    def test_overpay_rejected_and_history_unchanged(self):
        first = self.attempt(3000)
        with self.assertRaises(PaymentRuleError):
            self.attempt(5001)
        self.assertEqual(self.balance()["balance_cents"], 5000)
        self.assertEqual(
            [p["payment_id"] for p in payment_history(self.db, self.invoice_id)],
            [first["payment_id"]],
        )
        self.attempt(5000)
        with self.assertRaises(PaymentRuleError):
            self.attempt(1)

    def test_failed_attempt_larger_than_balance_is_retained(self):
        self.attempt(3000)
        failed = self.attempt(8000, result="failure")
        self.assertEqual(failed["payment_result"], "failure")
        self.assertEqual(self.balance()["balance_cents"], 5000)

    def test_reject_voided_invoice_and_inactive_staff(self):
        self.db.execute("UPDATE Invoices SET is_voided=1 WHERE invoice_id=?",
                        (self.invoice_id,))
        self.db.commit()
        with self.assertRaises(PaymentRuleError):
            self.attempt()
        self.db.execute("UPDATE Invoices SET is_voided=0 WHERE invoice_id=?",
                        (self.invoice_id,))
        self.db.execute("UPDATE Staff SET employment_status='inactive' WHERE staff_id=1")
        self.db.commit()
        with self.assertRaises(PaymentRuleError):
            self.attempt()
        self.assertEqual(payment_history(self.db, self.invoice_id), [])

    def test_reference_uniqueness_including_failed_attempts(self):
        self.attempt(result="failure", transaction_reference="TEST-REF")
        with self.assertRaises(PaymentRuleError):
            self.attempt(transaction_reference="TEST-REF")
        self.assertEqual(self.balance()["balance_cents"], 8000)
        self.assertEqual(len(payment_history(self.db, self.invoice_id)), 1)

    def test_no_card_or_bank_credentials_stored(self):
        self.attempt(method="card", transaction_reference="SIM-CARD-01")
        self.attempt(100, result="failure", method="bank_transfer")
        columns = {row["name"] for row in self.db.execute("PRAGMA table_info(Payments)")}
        self.assertEqual(columns, {
            "payment_id", "invoice_id", "recorded_by_staff_id",
            "payment_at", "amount_cents", "payment_method",
            "transaction_reference", "payment_result",
        })
        self.assertTrue(all(set(p) == columns for p in
                            payment_history(self.db, self.invoice_id)))
        with self.assertRaises(TypeError):
            self.attempt(card_number="4111111111111111")

    def test_reject_invalid_amount_method_result_and_utc_timestamp(self):
        cases = (
            {"cents": 0}, {"cents": -1}, {"cents": 10.5},
            {"cents": True}, {"method": "crypto"}, {"method": "CARD"},
            {"result": "pending"}, {"payment_at": "2026-10-03"},
            {"payment_at": "2026-10-03T10:00:00+02:00"},
            {"payment_at": "2026-02-30T10:00:00Z"},
            {"transaction_reference": "  "},
        )
        for options in cases:
            with self.subTest(options=options):
                with self.assertRaises(PaymentRuleError):
                    self.attempt(**options)
        self.assertEqual(payment_history(self.db, self.invoice_id), [])

    def test_history_ordering_and_lookup(self):
        last = self.attempt(500, payment_at="2026-10-04T15:00:00Z")
        first = self.attempt(250, result="failure",
                             payment_at="2026-10-02T09:00:00Z")
        history = payment_history(self.db, self.invoice_id)
        self.assertEqual([h["payment_id"] for h in history],
                         [first["payment_id"], last["payment_id"]])
        self.assertEqual(get_payment(self.db, first["payment_id"]), history[0])

    def test_missing_invoice_payment_or_staff_rejected(self):
        with self.assertRaises(InvoiceNotFoundError):
            record_payment(
                self.db, 9999, recorded_by_staff_id=1,
                payment_at="2026-10-03T10:00:00Z", amount_cents=1,
                payment_method="cash", payment_result="success",
            )
        with self.assertRaises(PaymentRuleError):
            self.attempt(recorded_by_staff_id=999)
        with self.assertRaises(LookupError):
            get_payment(self.db, 999)
        with self.assertRaises(InvoiceNotFoundError):
            payment_history(self.db, 999)
        self.assertEqual(payment_history(self.db, self.invoice_id), [])

    def test_recording_earns_commission_but_not_paid_through(self):
        self.attempt()
        sub = self.db.execute(
            "SELECT subscription_status,paid_through_date FROM Subscriptions "
            "WHERE subscription_id=?", (self.sub_id,),
        ).fetchone()
        commission = self.db.execute(
            "SELECT commission_status,earned_at FROM Commissions WHERE subscription_id=?",
            (self.sub_id,),
        ).fetchone()
        self.assertEqual(tuple(sub), ("pending", None))
        self.assertEqual(commission["commission_status"], "earned")
        self.assertEqual(commission["earned_at"], "2026-10-03T10:00:00Z")


if __name__ == "__main__":
    unittest.main()
