"""Issue #18: primary holder membership change request tests."""
from pathlib import Path
import tempfile
import unittest

from database.connection import initialize_database
from services.members import create_member
from services.subscriptions import create_subscription
from services.membership_requests import (
    MembershipRequestError, MembershipRequestNotFoundError,
    submit_membership_request, get_membership_request, list_membership_requests,
)


class MembershipRequestTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db = initialize_database(Path(self.temp.name) / "requests.db")
        self.addCleanup(self.db.close)
        for plan_id, name, category, monthly, maximum in (
            (1, "Basic", "individual", 3000, 1),
            (2, "Premium", "individual", 4500, 1),
            (3, "Family", "family", 8000, 4),
            (4, "Family Plus", "family", 12000, 6),
        ):
            self.db.execute(
                "INSERT INTO MembershipPlans "
                "(plan_id,plan_name,plan_category,monthly_price_cents,"
                "annual_price_cents,max_members,signup_commission_cents,is_available)"
                " VALUES (?,?,?,?,?,?,?,1)",
                (plan_id, name, category, monthly, monthly * 10, maximum, 1000),
            )
        for staff_id, role in ((1, "front_desk"), (2, "manager")):
            self.db.execute(
                "INSERT INTO Staff "
                "(staff_id,first_name,last_name,email,role,employment_status)"
                " VALUES (?,?,?,?,?,'active')",
                (staff_id, f"Staff{staff_id}", "Test",
                 f"staff{staff_id}@demo.example", role),
            )
        self.db.commit()
        self.members = [
            create_member(
                self.db, first_name=f"Test{i}", last_name="Person",
                date_of_birth="1990-01-01", email=f"test{i}@demo.example",
            ) for i in range(4)
        ]
        self.sub = create_subscription(
            self.db, plan_id=3, primary_member_id=self.members[0],
            signup_staff_id=1, start_date="2026-10-01",
            billing_frequency="monthly", member_ids=self.members[:3],
        )["subscription_id"]

    def submit(self, **updates):
        args = dict(
            subscription_id=self.sub,
            requested_by_member_id=self.members[0], request_type="upgrade",
            requested_plan_id=4, submitted_at="2026-11-07T19:00:00Z",
        )
        args.update(updates)
        return submit_membership_request(self.db, **args)

    def sub_row(self):
        return dict(self.db.execute(
            "SELECT * FROM Subscriptions WHERE subscription_id=?", (self.sub,)
        ).fetchone())

    def test_primary_holder_can_request_upgrade_without_applying_it(self):
        before = self.sub_row()
        request = self.submit(reason="More seats")
        self.assertEqual(request["request_status"], "pending")
        self.assertEqual(request["request_type"], "upgrade")
        self.assertEqual(request["requested_plan_id"], 4)
        self.assertEqual(request["requested_by_member_id"], self.members[0])
        self.assertEqual(request["reason"], "More seats")
        self.assertIsNone(request["reviewed_at"])
        self.assertIsNone(request["reviewed_by_staff_id"])
        self.assertEqual(self.sub_row(), before)

    def test_additional_household_member_cannot_request_any_change(self):
        for request_type, plan in (("upgrade", 4), ("downgrade", 1),
                                   ("cancellation", None)):
            with self.subTest(request_type=request_type):
                with self.assertRaises(MembershipRequestError):
                    self.submit(
                        requested_by_member_id=self.members[1],
                        request_type=request_type, requested_plan_id=plan,
                    )
        self.assertEqual(list_membership_requests(self.db, self.sub), [])

    def test_unrelated_member_cannot_submit(self):
        with self.assertRaises(MembershipRequestError):
            self.submit(requested_by_member_id=self.members[3])
        self.assertEqual(list_membership_requests(self.db, self.sub), [])

    def test_cancellation_requires_no_requested_plan(self):
        record = self.submit(request_type="cancellation",
                             requested_plan_id=None)
        self.assertIsNone(record["requested_plan_id"])
        self.assertEqual(record["request_status"], "pending")
        self.assertEqual(self.sub_row()["auto_renew"], 1)

    def test_valid_downgrade_request(self):
        request = self.submit(request_type="downgrade", requested_plan_id=2)
        self.assertEqual(request["request_type"], "downgrade")
        self.assertEqual(request["requested_plan_id"], 2)
        self.assertEqual(self.sub_row()["plan_id"], 3)

    def test_pending_request_rejects_duplicate_and_conflicting_requests(self):
        first = self.submit()
        for request_type, plan in (("upgrade", 4), ("downgrade", 2),
                                   ("cancellation", None)):
            with self.subTest(request_type=request_type):
                with self.assertRaises(MembershipRequestError):
                    self.submit(request_type=request_type,
                                requested_plan_id=plan)
        self.assertEqual(
            [record["request_id"] for record in list_membership_requests(
                self.db, self.sub,
            )], [first["request_id"]],
        )

    def test_previous_reviewed_requests_remain_in_history(self):
        first = self.submit()
        self.db.execute(
            "UPDATE MembershipRequests SET request_status='rejected',"
            "reviewed_by_staff_id=2,reviewed_at='2026-11-07T19:10:00Z'"
            " WHERE request_id=?", (first["request_id"],),
        )
        self.db.commit()
        second = self.submit(request_type="cancellation",
                             requested_plan_id=None,
                             submitted_at="2026-11-07T19:20:00Z")
        history = list_membership_requests(self.db, self.sub)
        self.assertEqual([row["request_status"] for row in history],
                         ["rejected", "pending"])
        self.assertEqual(history[0]["reviewed_by_staff_id"], 2)
        self.assertEqual(history[0]["reviewed_at"], "2026-11-07T19:10:00Z")
        self.assertEqual(history[1]["request_id"], second["request_id"])

    def test_approved_request_history_is_readable_without_mutation(self):
        first = self.submit()
        self.db.execute(
            "UPDATE MembershipRequests SET request_status='approved',"
            "reviewed_by_staff_id=2,reviewed_at='2026-11-07T19:10:00Z'"
            " WHERE request_id=?", (first["request_id"],),
        )
        self.db.commit()
        self.assertEqual(get_membership_request(
            self.db, first["request_id"],
        )["request_status"], "approved")
        self.assertEqual(len(list_membership_requests(self.db, self.sub)), 1)

    def test_approved_change_already_scheduled_blocks_new_request(self):
        self.db.execute(
            "UPDATE Subscriptions SET pending_plan_id=4,"
            "pending_plan_effective_date='2026-12-01' WHERE subscription_id=?",
            (self.sub,),
        )
        self.db.commit()
        with self.assertRaises(MembershipRequestError):
            self.submit(request_type="cancellation", requested_plan_id=None)
        self.assertEqual(list_membership_requests(self.db, self.sub), [])

    def test_current_or_unavailable_plan_not_a_valid_change(self):
        for changes in (
            {"requested_plan_id": 3},
            {"requested_plan_id": 999},
            {"requested_plan_id": 1, "request_type": "upgrade"},
            {"requested_plan_id": 4, "request_type": "downgrade"},
        ):
            with self.subTest(changes=changes):
                with self.assertRaises(MembershipRequestError):
                    self.submit(**changes)
        self.db.execute("UPDATE MembershipPlans SET is_available=0 WHERE plan_id=4")
        self.db.commit()
        with self.assertRaises(MembershipRequestError):
            self.submit()
        self.assertEqual(list_membership_requests(self.db, self.sub), [])

    def test_invalid_type_plan_reason_or_timestamp(self):
        for changes in (
            {"request_type": "pause"},
            {"request_type": "cancellation", "requested_plan_id": 4},
            {"request_type": "upgrade", "requested_plan_id": None},
            {"reason": 25},
            {"reason": "a" * 1001},
            {"submitted_at": "2026-11-07"},
            {"submitted_at": "2026-11-07T19:00:00+00:00"},
            {"submitted_at": "2026-02-30T19:00:00Z"},
        ):
            with self.subTest(changes=changes):
                with self.assertRaises((MembershipRequestError, ValueError)):
                    self.submit(**changes)
        self.assertEqual(list_membership_requests(self.db, self.sub), [])

    def test_invalid_subscription_status_or_renewal_rejected(self):
        self.db.execute(
            "UPDATE Subscriptions SET subscription_status='canceled',"
            "auto_renew=0 WHERE subscription_id=?", (self.sub,),
        )
        self.db.commit()
        with self.assertRaises(MembershipRequestError):
            self.submit()
        self.db.execute(
            "UPDATE Subscriptions SET subscription_status='pending' WHERE subscription_id=?",
            (self.sub,),
        )
        self.db.commit()
        with self.assertRaises(MembershipRequestError):
            self.submit(request_type="cancellation", requested_plan_id=None)

    def test_lookup_and_no_history_edge_cases(self):
        self.assertEqual(list_membership_requests(self.db, self.sub), [])
        with self.assertRaises(MembershipRequestNotFoundError):
            get_membership_request(self.db, 9999)
        with self.assertRaises(ValueError):
            self.submit(requested_by_member_id=0)
        self.assertEqual(self.db.execute(
            "SELECT COUNT(*) FROM MembershipRequests"
        ).fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
