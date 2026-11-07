"""Smoke tests for the Issue #6 Flask starter."""

import unittest

from app import create_app


class AppSmokeTests(unittest.TestCase):
    def setUp(self):
        self.client = create_app().test_client()

    def test_homepage_returns_200(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Prestige Fitness", response.data)

    def test_static_css_is_served(self):
        response = self.client.get("/static/style.css")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b".panel", response.data)


if __name__ == "__main__":
    unittest.main()
