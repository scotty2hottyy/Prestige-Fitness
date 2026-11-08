"""Issue #20: attendance access rules and dated check-in/check-out tests."""
from pathlib import Path
import tempfile
import unittest

from database.connection import initialize_database
from services.attendance import (
    AttendanceNotFoundError, AttendanceRuleError,
    attendance_history, checkin_eligibility, get_checkin,
    record_checkin, record_checkout,
)
from services.billing import generate_invoice
from services.members import create_member
from services.payments import record_payment
from services.subscriptions import create_subscription, update_lifecycle


class AttendanceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db = initialize_database(Path(self.temp.name) / "attendance.db")
        self.addCleanup(self.db.close)
        self.db.execute(
            "INSERT INTO MembershipPlans(plan_id,plan_name,plan_category,"
            "monthly_price_cents,annual_price_cents,max_members,"
            "signup_commission_cents,is_available) "
            "VALUES (1,'Family','family',8000,80000,4,3500,1)"
        )
        for staff_id, status in ((1, "active"), (2, "inactive")):
            self.db.execute(
                "INSERT INTO Staff(staff_id,first_name,last_name,email,"
                "role,employment_status) VALUES (?,?,?,?,?,?)",
                (staff_id, f"Staff{staff_id}", "Test",
                 f"staff{staff_id}@demo.example", "front_desk", status),
            )
        self.db.commit()
        self.members = [
            create_member(self.db, first_name=f"Member{i}", last_name="Test",
                          date_of_birth="1990-01-01",
                          email=f"member{i}@demo.example")
            for i in range(1, 5)
        ]
        self.sub = create_subscription(
            self.db, plan_id=1, primary_member_id=self.members[0],
            signup_staff_id=1, start_date="2026-11-01",
            billing_frequency="monthly", member_ids=self.members[:3],
        )["subscription_id"]
        self.invoice_id = generate_invoice(
            self.db, self.sub, period_start="2026-11-01",
            period_end="2026-11-30", issued_date="2026-11-01",
            due_date="2026-11-10",
        )["invoice_id"]
        record_payment(
            self.db, self.invoice_id, recorded_by_staff_id=1,
            payment_at="2026-11-02T10:00:00Z",
            amount_cents=1000, payment_method="cash", payment_result="success",
        )
        update_lifecycle(self.db, self.sub, status="active")
        self.db.execute(
            "UPDATE Subscriptions SET paid_through_date='2026-11-30' "
            "WHERE subscription_id=?", (self.sub,),
        )
        self.db.commit()

    def checkin(self, member=None, at="2026-11-10T08:00:00Z", staff=1):
        return record_checkin(
            self.db, self.members[0] if member is None else member,
            recorded_by_staff_id=staff, checkin_at=at,
        )

    def test_family_members_each_can_checkin(self):
        a = self.checkin()
        b = self.checkin(self.members[1])
        self.assertNotEqual(a["checkin_id"], b["checkin_id"])
        self.assertIsNone(a["checkout_at"])
        self.assertEqual(checkin_eligibility(
            self.db, self.members[2], on_date="2026-11-10",
        )["subscription_id"], self.sub)

    def test_checkin_checkout_and_second_visit(self):
        first = self.checkin()
        completed = record_checkout(
            self.db, first["checkin_id"], recorded_by_staff_id=1,
            checkout_at="2026-11-10T09:30:00Z",
        )
        self.assertEqual(completed["checkin_at"], first["checkin_at"])
        self.assertEqual(completed["checkout_at"], "2026-11-10T09:30:00Z")
        self.assertEqual(completed["recorded_by_staff_id"], 1)
        second = self.checkin(at="2026-11-10T11:00:00Z")
        self.assertEqual(len(attendance_history(self.db, self.members[0])), 2)
        self.assertIsNone(second["checkout_at"])

    def test_duplicate_open_visit_denied(self):
        self.checkin()
        with self.assertRaises(AttendanceRuleError):
            self.checkin(at="2026-11-10T12:00:00Z")
        self.assertEqual(len(attendance_history(self.db, self.members[0])), 1)

    def test_inactive_member_and_non_roster_member_denied(self):
        with self.assertRaises(AttendanceRuleError):
            self.checkin(self.members[3])
        self.db.execute(
            "UPDATE Members SET profile_status='inactive' WHERE member_id=?",
            (self.members[0],),
        )
        self.db.commit()
        with self.assertRaises(AttendanceRuleError):
            self.checkin()
        self.assertEqual(len(attendance_history(self.db, self.members[0])), 0)

    def test_suspended_and_expired_status_denied(self):
        self.db.execute(
            "UPDATE Subscriptions SET subscription_status='suspended' "
            "WHERE subscription_id=?", (self.sub,),
        )
        self.db.commit()
        with self.assertRaises(AttendanceRuleError):
            self.checkin()
        self.db.execute(
            "UPDATE Subscriptions SET subscription_status='expired',"
            "auto_renew=0 WHERE subscription_id=?", (self.sub,),
        )
        self.db.commit()
        with self.assertRaises(AttendanceRuleError):
            self.checkin()

    def test_expired_paid_through_denied_even_in_invoice_grace(self):
        self.db.execute(
            "UPDATE Subscriptions SET paid_through_date='2026-11-09' "
            "WHERE subscription_id=?", (self.sub,),
        )
        self.db.commit()
        with self.assertRaises(AttendanceRuleError):
            self.checkin(at="2026-11-11T08:00:00Z")

    def test_grace_period_inclusive_nov_17_and_block_nov_18(self):
        self.checkin(at="2026-11-17T08:00:00Z")
        with self.assertRaises(AttendanceRuleError):
            self.checkin(self.members[1], at="2026-11-18T08:00:00Z")

    def test_successful_balance_settlement_restores_access(self):
        with self.assertRaises(AttendanceRuleError):
            self.checkin(at="2026-11-18T08:00:00Z")
        record_payment(
            self.db, self.invoice_id, recorded_by_staff_id=1,
            payment_at="2026-11-18T08:30:00Z",
            amount_cents=7000, payment_method="card",
            payment_result="success",
        )
        self.checkin(at="2026-11-18T09:00:00Z")

    def test_failed_payment_does_not_release_debt_block(self):
        record_payment(
            self.db, self.invoice_id, recorded_by_staff_id=1,
            payment_at="2026-11-17T08:00:00Z",
            amount_cents=7000, payment_method="card",
            payment_result="failure",
        )
        with self.assertRaises(AttendanceRuleError):
            self.checkin(at="2026-11-18T08:00:00Z")

    def test_approved_cancellation_auto_renew_off_retains_paid_access(self):
        self.db.execute(
            "UPDATE Subscriptions SET auto_renew=0 WHERE subscription_id=?",
            (self.sub,),
        )
        self.db.commit()
        self.checkin()

    def test_family_roster_join_and_leave_boundaries(self):
        self.db.execute(
            "UPDATE SubscriptionMembers SET joined_date='2026-11-08',"
            "left_date='2026-11-12' WHERE subscription_id=? AND member_id=?",
            (self.sub, self.members[1]),
        )
        self.db.commit()
        with self.assertRaises(AttendanceRuleError):
            self.checkin(self.members[1], at="2026-11-07T08:00:00Z")
        self.checkin(self.members[1], at="2026-11-12T08:00:00Z")
        record_checkout(
            self.db,
            attendance_history(self.db, self.members[1])[0]["checkin_id"],
            checkout_at="2026-11-12T09:00:00Z", recorded_by_staff_id=1,
        )
        with self.assertRaises(AttendanceRuleError):
            self.checkin(self.members[1], at="2026-11-13T08:00:00Z")

    def test_first_signup_without_paid_through_is_not_granted_access(self):
        self.db.execute(
            "UPDATE Subscriptions SET paid_through_date=NULL "
            "WHERE subscription_id=?", (self.sub,),
        )
        self.db.commit()
        with self.assertRaises(AttendanceRuleError):
            self.checkin()

    def test_staff_must_be_active_to_record_or_close(self):
        with self.assertRaises(AttendanceRuleError):
            self.checkin(staff=2)
        visit = self.checkin()
        with self.assertRaises(AttendanceRuleError):
            record_checkout(
                self.db, visit["checkin_id"], recorded_by_staff_id=2,
                checkout_at="2026-11-10T09:00:00Z",
            )
        self.assertIsNone(get_checkin(self.db, visit["checkin_id"])["checkout_at"])

    def test_checkout_rejects_early_and_duplicate(self):
        visit = self.checkin()
        with self.assertRaises(AttendanceRuleError):
            record_checkout(
                self.db, visit["checkin_id"], recorded_by_staff_id=1,
                checkout_at="2026-11-09T08:00:00Z",
            )
        record_checkout(
            self.db, visit["checkin_id"], recorded_by_staff_id=1,
            checkout_at="2026-11-10T09:00:00Z",
        )
        with self.assertRaises(AttendanceRuleError):
            record_checkout(
                self.db, visit["checkin_id"], recorded_by_staff_id=1,
                checkout_at="2026-11-10T10:00:00Z",
            )

    def test_invalid_dates_ids_and_lookup(self):
        with self.assertRaises(AttendanceRuleError):
            self.checkin(at="2026-11-10")
        with self.assertRaises(AttendanceRuleError):
            self.checkin(at="2026-11-10T08:00:00+00:00")
        with self.assertRaises(AttendanceRuleError):
            checkin_eligibility(self.db, self.members[0], on_date="2026-02-30")
        with self.assertRaises(AttendanceRuleError):
            self.checkin(member=0)
        with self.assertRaises(AttendanceNotFoundError):
            get_checkin(self.db, 9999)
        with self.assertRaises(AttendanceRuleError):
            attendance_history(self.db, 9999)

    def test_voided_invoice_does_not_block_access(self):
        self.db.execute(
            "UPDATE Invoices SET is_voided=1 WHERE invoice_id=?",
            (self.invoice_id,),
        )
        self.db.commit()
        self.checkin(at="2026-11-20T08:00:00Z")

    def test_attendance_history_kept_after_profile_deactivated(self):
        visit = self.checkin()
        record_checkout(
            self.db, visit["checkin_id"], checkout_at="2026-11-10T09:00:00Z",
            recorded_by_staff_id=1,
        )
        self.db.execute(
            "UPDATE Members SET profile_status='inactive' WHERE member_id=?",
            (self.members[0],),
        )
        self.db.commit()
        self.assertEqual(len(attendance_history(self.db, self.members[0])), 1)


if __name__ == "__main__":
    unittest.main()
