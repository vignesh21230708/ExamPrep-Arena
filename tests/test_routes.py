"""Integration tests for Flask pages, CSRF, security headers, quiz APIs, and progress tracking."""

import os
import re
import tempfile
import unittest

from app import create_app
from config import Config, ProductionConfig, TestConfig
from database.db import get_connection


class TestRoutesAndSecurity(unittest.TestCase):
    """Test Flask routes, security protections, filtering, answer checking, and progress tracking."""

    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp_dir.name, "test_routes.db")
        self.app = create_app(TestConfig, database_path=self.db_path, seed=True)
        self.client = self.app.test_client()

    def tearDown(self):
        self.tmp_dir.cleanup()

    def _csrf_token(self, path: str = "/") -> str:
        resp = self.client.get(path)
        self.assertEqual(resp.status_code, 200)
        match = re.search(rb'<meta name="csrf-token" content="([^"]+)"', resp.data)
        self.assertIsNotNone(match, "CSRF meta token missing from response HTML")
        return match.group(1).decode("utf-8")

    def test_main_pages_render_ok_with_security_headers(self):
        for path in ("/", "/practice", "/pyqs", "/mock", "/progress"):
            resp = self.client.get(path)
            self.assertEqual(resp.status_code, 200, f"GET {path} failed")
            self.assertIn(b"ExamPrep Arena", resp.data)
            self.assertEqual(resp.headers.get("X-Content-Type-Options"), "nosniff")
            self.assertEqual(resp.headers.get("X-Frame-Options"), "DENY")
            self.assertEqual(resp.headers.get("Referrer-Policy"), "strict-origin-when-cross-origin")
            csp = resp.headers.get("Content-Security-Policy", "")
            self.assertIn("default-src 'self'", csp)
            self.assertIn("script-src 'self'", csp)
            self.assertNotIn("unsafe-inline", csp)

    def test_debug_disabled_and_production_requires_secret_key(self):
        self.assertFalse(Config.DEBUG)
        self.assertFalse(self.app.debug)

        old_key = os.environ.pop("EXAMPREP_SECRET_KEY", None)
        try:
            with self.assertRaises(RuntimeError):
                ProductionConfig.validate()
        finally:
            if old_key is not None:
                os.environ["EXAMPREP_SECRET_KEY"] = old_key

    def test_csrf_protection_blocks_missing_or_invalid_tokens(self):
        # Missing token on API endpoints
        r1 = self.client.post("/api/practice/check", json={"question_id": 1, "selected_option": "A"})
        self.assertEqual(r1.status_code, 403)

        r2 = self.client.post("/api/pyqs/check", json={"question_id": 1, "selected_option": "A"})
        self.assertEqual(r2.status_code, 403)

        r3 = self.client.post("/api/progress/reset", json={"confirm": True})
        self.assertEqual(r3.status_code, 403)

        # Missing token on HTML form POST
        r4 = self.client.post("/mock/start", data={"test_type": "mixed", "question_count": "10"})
        self.assertEqual(r4.status_code, 403)

        # Mismatched token is rejected
        self._csrf_token("/")
        r5 = self.client.post(
            "/api/practice/check",
            headers={"X-CSRFToken": "invalid-csrf-token"},
            json={"question_id": 1, "selected_option": "A"},
        )
        self.assertEqual(r5.status_code, 403)

    def test_practice_questions_filtering_and_answer_hiding(self):
        resp = self.client.get("/api/practice/questions?section=Quantitative+Aptitude&difficulty=Beginner")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertGreaterEqual(data["count"], 40)
        for q in data["questions"]:
            self.assertEqual(q["category"], "original")
            self.assertEqual(q["section"], "Quantitative Aptitude")
            self.assertEqual(q["difficulty"], "Beginner")
            self.assertNotIn("correct_option", q)

    def test_pyq_filtering_by_year_and_section(self):
        resp = self.client.get("/api/pyqs/questions?year=2024&section=General+Awareness")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertEqual(data["count"], 2)
        for q in data["questions"]:
            self.assertEqual(q["category"], "pyq")
            self.assertEqual(q["exam_year"], 2024)
            self.assertEqual(q["exam_tier"], "Tier-I")
            self.assertTrue(q["source"])
            self.assertFalse(q["is_verified_pyq"])
            self.assertNotIn("correct_option", q)

    def test_cross_category_check_is_rejected(self):
        token = self._csrf_token("/practice")
        pyq_resp = self.client.get("/api/pyqs/questions?year=2024")
        pyq_id = pyq_resp.get_json()["questions"][0]["id"]

        bad_check = self.client.post(
            "/api/practice/check",
            headers={"X-CSRFToken": token},
            json={"question_id": pyq_id, "selected_option": "A"},
        )
        self.assertEqual(bad_check.status_code, 400)

    def test_answer_submission_updates_progress_and_reset_requires_confirmation_and_rate_limit(self):
        token = self._csrf_token("/practice")
        orig_resp = self.client.get("/api/practice/questions?limit=2&randomize=0")
        q1, q2 = orig_resp.get_json()["questions"]

        conn = get_connection(self.db_path)
        try:
            c1 = conn.execute("SELECT correct_option FROM questions WHERE id = ?", (q1["id"],)).fetchone()["correct_option"]
            c2 = conn.execute("SELECT correct_option FROM questions WHERE id = ?", (q2["id"],)).fetchone()["correct_option"]
        finally:
            conn.close()

        wrong_opt = "B" if c2 != "B" else "A"

        r1 = self.client.post(
            "/api/practice/check",
            headers={"X-CSRFToken": token},
            json={"question_id": q1["id"], "selected_option": c1},
        )
        self.assertEqual(r1.status_code, 200)
        self.assertTrue(r1.get_json()["is_correct"])

        r2 = self.client.post(
            "/api/practice/check",
            headers={"X-CSRFToken": token},
            json={"question_id": q2["id"], "selected_option": wrong_opt},
        )
        self.assertEqual(r2.status_code, 200)
        self.assertFalse(r2.get_json()["is_correct"])

        summary_resp = self.client.get("/api/progress/summary")
        self.assertEqual(summary_resp.status_code, 200)
        summary = summary_resp.get_json()
        self.assertEqual(summary["overall"]["total_attempts"], 2)
        self.assertEqual(summary["overall"]["total_correct"], 1)
        self.assertEqual(summary["overall"]["overall_accuracy"], 50.0)

        # Unconfirmed reset is rejected
        unconfirmed = self.client.post(
            "/api/progress/reset",
            headers={"X-CSRFToken": token},
            json={},
        )
        self.assertEqual(unconfirmed.status_code, 400)

        # Confirmed reset succeeds
        reset_resp = self.client.post(
            "/api/progress/reset",
            headers={"X-CSRFToken": token},
            json={"confirm": True},
        )
        self.assertEqual(reset_resp.status_code, 200)
        self.assertTrue(reset_resp.get_json()["reset"])

        summary_after = self.client.get("/api/progress/summary").get_json()
        self.assertEqual(summary_after["overall"]["total_attempts"], 0)
        self.assertEqual(summary_after["bank_counts"]["original"], 264)

        # Exceeding 3 resets in 60s hits rate limit (429)
        self.client.post("/api/progress/reset", headers={"X-CSRFToken": token}, json={"confirm": True})
        rate_limited = self.client.post("/api/progress/reset", headers={"X-CSRFToken": token}, json={"confirm": True})
        self.assertEqual(rate_limited.status_code, 429)


if __name__ == "__main__":
    unittest.main()
