"""Issue #19: manager reviews, scheduled plan applications and rollback."""
from pathlib import Path
import tempfile
import unittest

from database.connection import initialize_database
from services.members import create_member
from services.subscriptions import create_subscription, get_subscription
from services.membership_requests import (
    submit_membership_request, get_membership_request,
)
from services.membership_reviews import (
    ReviewRuleError, review_membership_request, apply_scheduled_plan,
)
from services.commissions import get_commission


class MembershipReviewTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db = initialize_database(Path(self.temp.name) / "reviews.db")
        self.addCleanup(self.db.close)
        for plan_id, category, monthly, capacity in (
            (1, "individual", 3000, 1),
            (2, "individual", 4500, 1),
            (3, "family", 8000, 4),
            (4, "family", 12000, 6),
        ):
            self.db.execute(
                "INSERT INTO MembershipPlans(plan_id,plan_name,plan_category,"
                "monthly_price_cents,annual_price_cents,max_members,"
                "signup_commission_cents,is_available) "
                "VALUES (?,?,?,?,?,?,?,1)",
                (plan_id, f"Plan {plan_id}", category, monthly,
                 monthly * 10, capacity, 1000),
            )
        for staff_id, role, status in (
            (1, "front_desk", "active"), (2, "manager", "active"),
            (3, "manager", "inactive"),
        ):
            self.db.execute(
                "INSERT INTO Staff(staff_id,first_name,last_name,email,"
                "role,employment_status) VALUES (?,?,?,?,?,?)",
                (staff_id, f"Staff{staff_id}", "Person",
                 f"staff{staff_id}@demo.example", role, status),
            )
        self.db.commit()
        self.members = [
            create_member(self.db, first_name=f"Member{i}",
                          last_name="Test", date_of_birth="1990-01-01",
                          email=f"member{i}@demo.example")
            for i in range(1, 8)
        ]
        self.sub = create_subscription(
            self.db, plan_id=3, primary_member_id=self.members[0],
            signup_staff_id=1, start_date="2026-10-01",
            billing_frequency="monthly", member_ids=self.members[:3],
        )["subscription_id"]
        self.db.execute(
            "UPDATE Subscriptions SET next_billing_date='2026-12-01' "
            "WHERE subscription_id=?", (self.sub,),
        )
        self.db.commit()

    def request(self, request_type="upgrade", target=4):
        return submit_membership_request(
            self.db, self.sub, requested_by_member_id=self.members[0],
            request_type=request_type, requested_plan_id=target,
            submitted_at="2026-11-07T10:00:00Z",
        )["request_id"]

    def review(self, request_id, decision="approved", **kwargs):
        return review_membership_request(
            self.db, request_id, reviewed_by_staff_id=kwargs.pop("staff", 2),
            decision=decision, reviewed_at=kwargs.pop(
                "reviewed_at", "2026-11-07T11:00:00Z",
            ), **kwargs,
        )

    def apply(self, **kwargs):
        values = dict(effective_date="2026-12-01", period_end="2026-12-31",
                      issued_date="2026-12-01", due_date="2026-12-05")
        values.update(kwargs)
        return apply_scheduled_plan(self.db, self.sub, **values)

    def test_rejection_stores_review_without_changing_subscription(self):
        req = self.request()
        before = get_subscription(self.db, self.sub)
        reviewed = self.review(req, decision="rejected")
        self.assertEqual(reviewed["request_status"], "rejected")
        self.assertEqual(reviewed["reviewed_by_staff_id"], 2)
        self.assertEqual(reviewed["reviewed_at"], "2026-11-07T11:00:00Z")
        self.assertIsNone(reviewed["effective_date"])
        self.assertEqual(get_subscription(self.db, self.sub), before)

    def test_approval_schedules_without_immediate_plan_or_price_changes(self):
        req = self.request()
        before = get_subscription(self.db, self.sub)
        reviewed = self.review(req)
        after = get_subscription(self.db, self.sub)
        self.assertEqual(reviewed["request_status"], "approved")
        self.assertEqual(reviewed["effective_date"], "2026-12-01")
        self.assertEqual(after["pending_plan_id"], 4)
        self.assertEqual(after["pending_plan_effective_date"], "2026-12-01")
        self.assertEqual(after["plan_id"], before["plan_id"])
        self.assertEqual(after["agreed_price_cents"], before["agreed_price_cents"])
        self.assertEqual(get_commission(self.db, self.sub)["staff_id"], 1)

    def test_plan_application_creates_invoice_and_advances_next_date(self):
        self.review(self.request())
        original = get_commission(self.db, self.sub)
        result = self.apply()
        after = result["subscription"]
        self.assertEqual(after["plan_id"], 4)
        self.assertEqual(after["agreed_price_cents"], 12000)
        self.assertEqual(after["next_billing_date"], "2027-01-01")
        self.assertIsNone(after["pending_plan_id"])
        self.assertIsNone(after["pending_plan_effective_date"])
        self.assertEqual(result["invoice"]["total_cents"], 12000)
        self.assertEqual(result["invoice"]["billing_period_start"], "2026-12-01")
        self.assertEqual(get_commission(self.db, self.sub), original)
        self.assertEqual(after["signup_staff_id"], 1)

    def test_earlier_invoices_unmodified_after_plan_change(self):
        from services.billing import generate_invoice
        old = generate_invoice(
            self.db, self.sub, period_start="2026-11-01",
            period_end="2026-11-30", issued_date="2026-11-01",
            due_date="2026-11-05",
        )
        self.review(self.request())
        self.apply()
        saved = dict(self.db.execute(
            "SELECT * FROM Invoices WHERE invoice_id=?", (old["invoice_id"],)
        ).fetchone())
        self.assertEqual(saved, old)
        self.assertEqual(saved["total_cents"], 8000)

    def test_duplicate_review_and_application_are_rejected(self):
        req = self.request()
        self.review(req)
        with self.assertRaises(ReviewRuleError):
            self.review(req)
        self.apply()
        with self.assertRaises(ReviewRuleError):
            self.apply()
        self.assertEqual(self.db.execute(
            "SELECT COUNT(*) FROM Invoices WHERE subscription_id=?", (self.sub,)
        ).fetchone()[0], 1)

    def test_front_desk_inactive_and_nonexistent_staff_cannot_review(self):
        req = self.request()
        for staff in (1, 3, 999):
            with self.subTest(staff=staff):
                with self.assertRaises(ReviewRuleError):
                    self.review(req, staff=staff)
        self.assertEqual(get_membership_request(
            self.db, req,
        )["request_status"], "pending")

    def test_review_timestamp_and_decision_validation(self):
        req = self.request()
        for kwargs in (
            {"reviewed_at": "2026-11-07T09:00:00Z"},
            {"reviewed_at": "not-a-date"},
            {"decision": "pending"},
        ):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(ReviewRuleError):
                    self.review(req, **kwargs)
        self.assertEqual(get_membership_request(
            self.db, req,
        )["request_status"], "pending")

    def test_next_billing_date_is_required_for_plan_approval(self):
        req = self.request()
        self.db.execute(
            "UPDATE Subscriptions SET next_billing_date=NULL "
            "WHERE subscription_id=?", (self.sub,),
        )
        self.db.commit()
        with self.assertRaises(ReviewRuleError):
            self.review(req)
        self.assertEqual(get_membership_request(
            self.db, req,
        )["request_status"], "pending")

    def test_plan_downgrade_fails_if_family_roster_too_large(self):
        req = self.request("downgrade", 2)
        with self.assertRaises(ReviewRuleError):
            self.review(req)
        self.assertIsNone(get_subscription(self.db, self.sub)["pending_plan_id"])
        self.assertEqual(get_membership_request(
            self.db, req,
        )["request_status"], "pending")

    def test_downgrade_is_allowed_when_primary_holder_is_only_member(self):
        self.db.execute(
            "UPDATE SubscriptionMembers SET left_date='2026-11-30' "
            "WHERE subscription_id=? AND member_id<>?",
            (self.sub, self.members[0]),
        )
        self.db.commit()
        req = self.request("downgrade", 2)
        self.review(req)
        result = self.apply()
        self.assertEqual(result["subscription"]["plan_id"], 2)
        self.assertEqual(result["invoice"]["total_cents"], 4500)

    def test_cancellation_approval_preserves_paid_access_and_commission(self):
        req = self.request("cancellation", None)
        self.db.execute(
            "UPDATE Subscriptions SET paid_through_date='2026-11-30' "
            "WHERE subscription_id=?", (self.sub,),
        )
        self.db.commit()
        before = get_commission(self.db, self.sub)
        reviewed = self.review(req)
        after = get_subscription(self.db, self.sub)
        self.assertEqual(reviewed["effective_date"], "2026-11-07")
        self.assertEqual(after["auto_renew"], 0)
        self.assertEqual(after["subscription_status"], "pending")
        self.assertEqual(after["paid_through_date"], "2026-11-30")
        self.assertEqual(get_commission(self.db, self.sub), before)

    def test_cancellation_rejection_keeps_auto_renew(self):
        reviewed = self.review(self.request("cancellation", None),
                               decision="rejected")
        self.assertEqual(reviewed["request_status"], "rejected")
        self.assertEqual(get_subscription(self.db, self.sub)["auto_renew"], 1)

    def test_scheduled_change_checks_plan_still_available_on_apply(self):
        self.review(self.request())
        self.db.execute(
            "UPDATE MembershipPlans SET is_available=0 WHERE plan_id=4"
        )
        self.db.commit()
        with self.assertRaises(ReviewRuleError):
            self.apply()
        sub = get_subscription(self.db, self.sub)
        self.assertEqual(sub["plan_id"], 3)
        self.assertEqual(sub["pending_plan_id"], 4)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM Invoices").fetchone()[0], 0)

    def test_apply_rejects_wrong_dates_without_partial_write(self):
        self.review(self.request())
        for changes in (
            {"effective_date": "2026-11-30"},
            {"period_end": "2027-01-31"},
            {"issued_date": "2027-01-01", "due_date": "2027-01-05"},
            {"due_date": "2026-11-30"},
        ):
            with self.subTest(changes=changes):
                with self.assertRaises(ReviewRuleError):
                    self.apply(**changes)
        self.assertEqual(get_subscription(self.db, self.sub)["plan_id"], 3)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM Invoices").fetchone()[0], 0)

    def test_overlapping_invoice_prevents_plan_switch(self):
        self.review(self.request())
        self.db.execute(
            "INSERT INTO Invoices(subscription_id,billing_period_start,"
            "billing_period_end,issued_date,due_date,total_cents,created_at)"
            " VALUES (?,?,?,?,?,?,?)",
            (self.sub, "2026-11-15", "2026-12-15",
             "2026-11-15", "2026-11-20", 8000, "test"),
        )
        self.db.commit()
        with self.assertRaises(ReviewRuleError):
            self.apply()
        self.assertEqual(get_subscription(self.db, self.sub)["plan_id"], 3)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM Invoices").fetchone()[0], 1)

    def test_scheduled_plan_preserves_approved_request_history(self):
        req = self.request()
        self.review(req)
        self.apply()
        saved = get_membership_request(self.db, req)
        self.assertEqual(saved["request_status"], "approved")
        self.assertEqual(saved["reviewed_by_staff_id"], 2)
        self.assertEqual(saved["effective_date"], "2026-12-01")


if __name__ == "__main__":
    unittest.main()
