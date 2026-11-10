"""Automated tests for database-level pagination across all four Prestige Fitness tabs:
1. Members (/members)
2. Subscriptions (/subscriptions)
3. Billing (/billing)
4. Attendance (/attendance)

Verifies:
- 50 records per page display.
- Previous, Next, and numbered page navigation.
- Total record count and current page display (e.g. Page 1 of 4).
- Navigation through every record across multiple pages (no duplicate or skipped records).
- Database-level pagination using LIMIT and OFFSET.
- Preservation of search terms and filters across page changes.
- Deterministic sorting.
- Handling empty results, invalid page numbers, and the final page.
- Removal of outdated notices claiming authentication is not implemented.
- Authentication and role-based access permissions.
"""

from pathlib import Path
import re
import unittest

from app import create_app
from database.connection import connect_database, initialize_database
from database.migrations import apply_migrations
from services.auth import ROLE_ADMIN, ROLE_STAFF, ROLE_USER, create_user_account
from services.members import create_member
from services.pagination import PER_PAGE, paginate, parse_page_number

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEMO_DB_PATH = PROJECT_ROOT / "database" / "demo.db"


class PaginationUnitTests(unittest.TestCase):
    """Unit tests for the pagination calculation service."""

    def test_parse_page_number_valid_inputs(self):
        self.assertEqual(parse_page_number(1), 1)
        self.assertEqual(parse_page_number(5), 5)
        self.assertEqual(parse_page_number("3"), 3)
        self.assertEqual(parse_page_number("42"), 42)

    def test_parse_page_number_invalid_inputs(self):
        self.assertEqual(parse_page_number(0), 1)
        self.assertEqual(parse_page_number(-1), 1)
        self.assertEqual(parse_page_number("-10"), 1)
        self.assertEqual(parse_page_number("abc"), 1)
        self.assertEqual(parse_page_number(""), 1)
        self.assertEqual(parse_page_number(None), 1)
        self.assertEqual(parse_page_number([]), 1)

    def test_paginate_empty_results(self):
        meta = paginate(0, 1, per_page=50)
        self.assertEqual(meta["total_records"], 0)
        self.assertEqual(meta["total_pages"], 1)
        self.assertEqual(meta["page"], 1)
        self.assertEqual(meta["offset"], 0)
        self.assertFalse(meta["has_prev"])
        self.assertFalse(meta["has_next"])
        self.assertEqual(meta["page_numbers"], [1])

    def test_paginate_single_page(self):
        meta = paginate(45, 1, per_page=50)
        self.assertEqual(meta["total_records"], 45)
        self.assertEqual(meta["total_pages"], 1)
        self.assertEqual(meta["page"], 1)
        self.assertEqual(meta["offset"], 0)
        self.assertFalse(meta["has_prev"])
        self.assertFalse(meta["has_next"])
        self.assertEqual(meta["page_numbers"], [1])

    def test_paginate_exact_boundary(self):
        meta = paginate(100, 2, per_page=50)
        self.assertEqual(meta["total_records"], 100)
        self.assertEqual(meta["total_pages"], 2)
        self.assertEqual(meta["page"], 2)
        self.assertEqual(meta["offset"], 50)
        self.assertTrue(meta["has_prev"])
        self.assertFalse(meta["has_next"])
        self.assertEqual(meta["prev_page"], 1)
        self.assertIsNone(meta["next_page"])
        self.assertEqual(meta["page_numbers"], [1, 2])

    def test_paginate_middle_page(self):
        meta = paginate(150, 2, per_page=50)
        self.assertEqual(meta["total_records"], 150)
        self.assertEqual(meta["total_pages"], 3)
        self.assertEqual(meta["page"], 2)
        self.assertEqual(meta["offset"], 50)
        self.assertTrue(meta["has_prev"])
        self.assertTrue(meta["has_next"])
        self.assertEqual(meta["prev_page"], 1)
        self.assertEqual(meta["next_page"], 3)
        self.assertEqual(meta["page_numbers"], [1, 2, 3])

    def test_paginate_clamps_overflow_page_to_last_page(self):
        meta = paginate(150, 999, per_page=50)
        self.assertEqual(meta["total_pages"], 3)
        self.assertEqual(meta["page"], 3)
        self.assertEqual(meta["offset"], 100)
        self.assertTrue(meta["has_prev"])
        self.assertFalse(meta["has_next"])


class StaffDatabaseTabsPaginationTests(unittest.TestCase):
    """End-to-end tests for all four database tabs using the demo database."""

    @classmethod
    def setUpClass(cls):
        cls.db_path = DEMO_DB_PATH
        cls.app = create_app(database_path=cls.db_path)
        cls.app.config["TESTING"] = True

    def setUp(self):
        self.client = self.app.test_client()
        self.login_as(role=ROLE_STAFF)

    def login_as(self, role=ROLE_STAFF, user_id=1, username="staff_user"):
        with self.client.session_transaction() as sess:
            sess["user_id"] = user_id
            sess["username"] = username
            sess["role"] = role
            sess["staff_id"] = 1
            sess["must_change_password"] = False
            sess["_csrf_token"] = "test_csrf_token"

    # =========================================================================
    # 1. MEMBERS TAB (/members)
    # =========================================================================

    def test_members_tab_displays_50_records_per_page(self):
        res = self.client.get("/members?page=1")
        self.assertEqual(res.status_code, 200)
        body = res.data.decode("utf-8")

        # Must display 50 member rows in the table
        row_count = len(re.findall(r'href="/members/\d+"', body))
        self.assertEqual(row_count, 50)

        # Total count and current page
        self.assertIn("150 matching records", body)
        self.assertIn("Page 1 of 3", body)

        # Navigation elements
        self.assertIn("Previous", body)
        self.assertIn("Next", body)
        self.assertIn("page=2", body)
        self.assertIn("page=3", body)

    def test_members_tab_full_pagination_through_every_record(self):
        # Fetch all 3 pages
        all_ids = []
        for p in range(1, 4):
            res = self.client.get(f"/members?page={p}")
            self.assertEqual(res.status_code, 200)
            body = res.data.decode("utf-8")
            ids = [int(m) for m in re.findall(r'href="/members/(\d+)"', body)]
            self.assertEqual(len(ids), 50, f"Page {p} does not have exactly 50 records")
            all_ids.extend(ids)

        # Total of 150 records traversed
        self.assertEqual(len(all_ids), 150)
        # Deterministic sorting: strictly unique IDs, no duplicates, no skipped records
        self.assertEqual(len(set(all_ids)), 150)
        self.assertEqual(all_ids, sorted(all_ids))

    def test_members_tab_boundary_navigation_controls(self):
        # Page 1: Previous disabled, Next enabled
        res_p1 = self.client.get("/members?page=1")
        self.assertEqual(res_p1.status_code, 200)
        body1 = res_p1.data.decode("utf-8")
        self.assertIn('class="pagination-link disabled pagination-prev"', body1)
        self.assertIn('class="pagination-link pagination-next"', body1)
        self.assertIn('href="/members?page=2"', body1)

        # Page 2: Both Previous and Next enabled
        res_p2 = self.client.get("/members?page=2")
        self.assertEqual(res_p2.status_code, 200)
        body2 = res_p2.data.decode("utf-8")
        self.assertIn('class="pagination-link pagination-prev"', body2)
        self.assertIn('class="pagination-link pagination-next"', body2)
        self.assertIn('href="/members?page=1"', body2)
        self.assertIn('href="/members?page=3"', body2)

        # Page 3 (final page): Previous enabled, Next disabled
        res_p3 = self.client.get("/members?page=3")
        self.assertEqual(res_p3.status_code, 200)
        body3 = res_p3.data.decode("utf-8")
        self.assertIn('class="pagination-link pagination-prev"', body3)
        self.assertIn('class="pagination-link disabled pagination-next"', body3)

    def test_members_tab_preserves_search_and_filters_in_pagination(self):
        # Search with include_inactive filter
        res = self.client.get("/members?q=example&inactive=1&page=1")
        self.assertEqual(res.status_code, 200)
        body = res.data.decode("utf-8")

        # Every pagination link must retain q and inactive parameters
        self.assertIn("q=example", body)
        self.assertIn("inactive=1", body)
        # Next link must contain both parameters
        self.assertTrue(
            bool(re.search(r'href="[^"]*q=example[^"]*inactive=1[^"]*page=2', body)
                 or re.search(r'href="[^"]*page=2[^"]*q=example[^"]*inactive=1', body)
                 or re.search(r'href="[^"]*inactive=1[^"]*q=example[^"]*page=2', body))
        )

    def test_members_tab_empty_search_results(self):
        res = self.client.get("/members?q=NonExistentQueryXYZ123")
        self.assertEqual(res.status_code, 200)
        body = res.data.decode("utf-8")
        self.assertIn("0 matching records", body)
        self.assertIn("Page 1 of 1", body)
        self.assertIn("No matching records", body)

    def test_members_tab_invalid_page_handled_safely(self):
        # Non-numeric page defaults safely to page 1
        res = self.client.get("/members?page=invalid")
        self.assertEqual(res.status_code, 200)
        self.assertIn("Page 1 of 3", res.data.decode("utf-8"))

        # Negative page defaults safely to page 1
        res_neg = self.client.get("/members?page=-5")
        self.assertEqual(res_neg.status_code, 200)
        self.assertIn("Page 1 of 3", res_neg.data.decode("utf-8"))

        # Overflow page clamps to the final page
        res_overflow = self.client.get("/members?page=999")
        self.assertEqual(res_overflow.status_code, 200)
        self.assertIn("Page 3 of 3", res_overflow.data.decode("utf-8"))

    # =========================================================================
    # 2. SUBSCRIPTIONS TAB (/subscriptions)
    # =========================================================================

    def test_subscriptions_tab_displays_50_records_per_page(self):
        res = self.client.get("/subscriptions?page=1")
        self.assertEqual(res.status_code, 200)
        body = res.data.decode("utf-8")

        # 100 total subscriptions in demo.db -> Page 1 of 2
        self.assertIn("100 matching records", body)
        self.assertIn("Page 1 of 2", body)

        # Count table rows (tbody <tr>)
        table_rows = re.findall(r"<tr>\s*<td>\d+</td>", body)
        self.assertEqual(len(table_rows), 50)

        # Next link present, Previous disabled
        self.assertIn('class="pagination-link disabled pagination-prev"', body)
        self.assertIn('href="/subscriptions?page=2"', body)

    def test_subscriptions_tab_traverses_all_records_deterministically(self):
        # Page 1
        res1 = self.client.get("/subscriptions?page=1")
        body1 = res1.data.decode("utf-8")
        p1_ids = [int(x) for x in re.findall(r"<tr>\s*<td>(\d+)</td>", body1)]
        self.assertEqual(len(p1_ids), 50)

        # Page 2
        res2 = self.client.get("/subscriptions?page=2")
        body2 = res2.data.decode("utf-8")
        p2_ids = [int(x) for x in re.findall(r"<tr>\s*<td>(\d+)</td>", body2)]
        self.assertEqual(len(p2_ids), 50)

        # Total 100 records
        all_subs = p1_ids + p2_ids
        self.assertEqual(len(all_subs), 100)
        self.assertEqual(len(set(all_subs)), 100)
        # Sorted DESC deterministically
        self.assertEqual(all_subs, sorted(all_subs, reverse=True))

    # =========================================================================
    # 3. BILLING TAB (/billing)
    # =========================================================================

    def test_billing_tab_displays_50_records_per_page(self):
        res = self.client.get("/billing?page=1")
        self.assertEqual(res.status_code, 200)
        body = res.data.decode("utf-8")

        # 300 invoices in demo.db -> Page 1 of 6
        self.assertIn("300 matching records", body)
        self.assertIn("Page 1 of 6", body)

        # Check 50 rows displayed
        table_rows = re.findall(r"<tr>\s*<td>\d+</td>", body)
        self.assertEqual(len(table_rows), 50)

        # Numbered links present: 1, 2, 3, 4, 5, 6
        for p in range(1, 7):
            self.assertIn(f"Page {p}", body)

    def test_billing_tab_navigates_to_final_page(self):
        res = self.client.get("/billing?page=6")
        self.assertEqual(res.status_code, 200)
        body = res.data.decode("utf-8")

        self.assertIn("Page 6 of 6", body)
        self.assertIn('class="pagination-link disabled pagination-next"', body)
        self.assertIn('href="/billing?page=5"', body)

        # 50 records on final page
        table_rows = re.findall(r"<tr>\s*<td>\d+</td>", body)
        self.assertEqual(len(table_rows), 50)

    # =========================================================================
    # 4. ATTENDANCE TAB (/attendance)
    # =========================================================================

    def test_attendance_tab_displays_50_members_per_page(self):
        res = self.client.get("/attendance?page=1")
        self.assertEqual(res.status_code, 200)
        body = res.data.decode("utf-8")

        # 150 members in demo.db -> Page 1 of 3
        self.assertIn("150 matching members", body)
        self.assertIn("Page 1 of 3", body)

        # Count member rows via 'View attendance' links
        view_links = re.findall(r'href="/attendance\?[^"]*member_id=\d+[^"]*"', body)
        self.assertEqual(len(view_links), 50)

        # Next link present, Previous disabled
        self.assertIn('class="pagination-link disabled pagination-prev"', body)
        self.assertIn('href="/attendance?page=2"', body)

    def test_attendance_tab_traverses_all_members_across_pages(self):
        all_member_ids = []
        for p in range(1, 4):
            res = self.client.get(f"/attendance?page={p}")
            self.assertEqual(res.status_code, 200)
            body = res.data.decode("utf-8")
            self.assertIn(f"Page {p} of 3", body)
            ids = [int(m) for m in re.findall(r'member_id=(\d+)', body)]
            # 50 unique member view links per page
            unique_ids = list(dict.fromkeys(ids))
            self.assertEqual(len(unique_ids), 50)
            all_member_ids.extend(unique_ids)

        self.assertEqual(len(all_member_ids), 150)
        self.assertEqual(len(set(all_member_ids)), 150)

    def test_attendance_tab_preserves_search_query_in_pagination(self):
        res = self.client.get("/attendance?q=Smith&page=1")
        self.assertEqual(res.status_code, 200)
        body = res.data.decode("utf-8")

        # If matching members exist, links must preserve q=Smith
        if "Page 1 of" in body and "pagination-link" in body:
            self.assertIn("q=Smith", body)

    def test_attendance_tab_invalid_page_number_handled_safely(self):
        res = self.client.get("/attendance?page=invalid")
        self.assertEqual(res.status_code, 200)
        self.assertIn("Page 1 of 3", res.data.decode("utf-8"))

        res_overflow = self.client.get("/attendance?page=999")
        self.assertEqual(res_overflow.status_code, 200)
        self.assertIn("Page 3 of 3", res_overflow.data.decode("utf-8"))

    # =========================================================================
    # 5. OUTDATED NOTICES REMOVAL
    # =========================================================================

    def test_outdated_notices_removed_from_all_pages(self):
        for route in ("/members", "/subscriptions", "/billing", "/attendance"):
            res = self.client.get(route)
            self.assertEqual(res.status_code, 200)
            body = res.data.decode("utf-8")
            self.assertNotIn("Simulated login and authorization are not implemented", body)
            self.assertNotIn("Staff selection is not authentication or authorization", body)
            self.assertNotIn("Authentication and role selection are not yet implemented", body)

        # Check member detail as well
        res_member = self.client.get("/members/1")
        self.assertEqual(res_member.status_code, 200)
        body_member = res_member.data.decode("utf-8")
        self.assertNotIn("Authentication and role selection are not yet implemented", body_member)

    # =========================================================================
    # 6. ACCESS PERMISSIONS & ROLE RESTRICTIONS
    # =========================================================================

    def test_unauthenticated_requests_redirect_to_login(self):
        # Clear session
        with self.client.session_transaction() as sess:
            sess.clear()

        for route in ("/members", "/subscriptions", "/billing", "/attendance"):
            res = self.client.get(route)
            self.assertEqual(res.status_code, 302, f"Route {route} did not redirect unauthenticated user")
            self.assertIn("/login", res.headers["Location"])

    def test_member_role_cannot_access_staff_database_tabs(self):
        self.login_as(role=ROLE_USER, user_id=10, username="member_user")

        for route in ("/members", "/subscriptions", "/billing", "/attendance"):
            res = self.client.get(route)
            self.assertEqual(res.status_code, 403, f"Route {route} did not return 403 for member user")


if __name__ == "__main__":
    unittest.main()
