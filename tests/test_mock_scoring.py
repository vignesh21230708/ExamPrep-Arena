"""Tests for SSC CHSL Tier-I mock tests (10, 25, 50, 100 Qs), negative marking, and duplicate prevention."""

import os
import re
import tempfile
import unittest

from app import create_app
from config import TestConfig
from database.db import (
    create_mock_session,
    evaluate_mock_submission,
    get_connection,
    get_mock_session_details,
)


class TestMockExamScoring(unittest.TestCase):
    """Verify mock lengths (10, 25, 50, 100), scoring, auto-submit, and duplicate guards."""

    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp_dir.name, "test_mock.db")
        self.app = create_app(TestConfig, database_path=self.db_path, seed=True)
        self.client = self.app.test_client()

    def tearDown(self):
        self.tmp_dir.cleanup()

    def _csrf_token(self, path: str = "/mock") -> str:
        resp = self.client.get(path)
        self.assertEqual(resp.status_code, 200)
        match = re.search(rb'<meta name="csrf-token" content="([^"]+)"', resp.data)
        self.assertIsNotNone(match)
        return match.group(1).decode("utf-8")

    def test_full_mock_has_100_questions_and_60_minutes(self):
        conn = get_connection(self.db_path)
        try:
            session_id = create_mock_session(conn, test_type="full")
            details = get_mock_session_details(conn, session_id)
            self.assertEqual(details["total_questions"], 100)
            self.assertEqual(details["duration_minutes"], 60)
            self.assertEqual(details["max_marks"], 200.0)
            self.assertEqual(len(details["questions"]), 100)
            # Zero duplicate questions
            self.assertEqual(len({q["id"] for q in details["questions"]}), 100)
        finally:
            conn.close()

    def test_mock_lengths_10_25_50_100_via_routes_with_even_distribution_and_hidden_answers(self):
        expected_durations = {10: 6, 25: 15, 50: 30, 100: 60}
        token = self._csrf_token("/mock")

        for count, expected_mins in expected_durations.items():
            resp = self.client.post(
                "/mock/start",
                data={
                    "csrf_token": token,
                    "test_type": "mixed",
                    "question_count": str(count),
                },
                follow_redirects=False,
            )
            self.assertEqual(resp.status_code, 302, f"Failed to start {count}-Q mock")
            session_id = int(resp.headers["Location"].rstrip("/").split("/")[-1])

            conn = get_connection(self.db_path)
            try:
                details = get_mock_session_details(conn, session_id)
                self.assertEqual(details["total_questions"], count)
                self.assertEqual(details["duration_minutes"], expected_mins)
                self.assertEqual(details["max_marks"], float(count * 2))
                self.assertEqual(len(details["questions"]), count)
                # Ensure no duplicate questions
                self.assertEqual(len({q["id"] for q in details["questions"]}), count)
                # Answers must remain hidden while in progress
                for q in details["questions"]:
                    self.assertNotIn("correct_option", q)
                    self.assertNotIn("explanation", q)
                # Ensure balanced distribution across all 4 sections
                sec_counts = {}
                for q in details["questions"]:
                    sec_counts[q["section"]] = sec_counts.get(q["section"], 0) + 1
                self.assertEqual(len(sec_counts), 4)
                self.assertLessEqual(max(sec_counts.values()) - min(sec_counts.values()), 1)
            finally:
                conn.close()

            exam_resp = self.client.get(f"/mock/exam/{session_id}")
            self.assertEqual(exam_resp.status_code, 200)
            self.assertNotIn(b"correct_option", exam_resp.data)

    def test_mini_mock_scoring_negative_marking_and_duplicate_submission_prevention(self):
        token = self._csrf_token("/mock")
        start_resp = self.client.post(
            "/mock/start",
            data={"csrf_token": token, "test_type": "mini"},
            follow_redirects=False,
        )
        self.assertEqual(start_resp.status_code, 302)
        location = start_resp.headers["Location"]
        session_id = int(location.rstrip("/").split("/")[-1])

        exam_page = self.client.get(f"/mock/exam/{session_id}")
        self.assertEqual(exam_page.status_code, 200)

        conn = get_connection(self.db_path)
        try:
            rows = conn.execute(
                """
                SELECT ma.question_id, q.correct_option
                FROM mock_answers ma
                JOIN questions q ON q.id = ma.question_id
                WHERE ma.session_id = ?
                ORDER BY ma.question_order ASC
                """,
                (session_id,),
            ).fetchall()
            self.assertEqual(len(rows), 20)

            # Submit 3 correct (+6.0), 2 wrong (-1.0), 15 skipped (0.0) => net 5.0
            answers = {}
            for row in rows[:3]:
                answers[str(row["question_id"])] = row["correct_option"]
            for row in rows[3:5]:
                answers[str(row["question_id"])] = "A" if row["correct_option"] != "A" else "B"

            draft_resp = self.client.post(
                f"/api/mock/{session_id}/save",
                headers={"X-CSRFToken": token},
                json={"question_id": rows[0]["question_id"], "selected_option": rows[0]["correct_option"], "marked_for_review": True},
            )
            self.assertEqual(draft_resp.status_code, 200)
        finally:
            conn.close()

        submit_resp = self.client.post(
            f"/api/mock/{session_id}/submit",
            headers={"X-CSRFToken": token},
            json={"answers": answers, "marked_ids": [rows[5]["question_id"]], "time_taken_seconds": 185},
        )
        self.assertEqual(submit_resp.status_code, 200)
        submit_data = submit_resp.get_json()
        self.assertEqual(submit_data["score"], 5.0)
        self.assertEqual(submit_data["max_marks"], 40.0)

        # Duplicate HTTP submission must be rejected (409) without duplicating attempts
        dup_resp = self.client.post(
            f"/api/mock/{session_id}/submit",
            headers={"X-CSRFToken": token},
            json={"answers": answers, "time_taken_seconds": 200},
        )
        self.assertEqual(dup_resp.status_code, 409)

        # Idempotent direct evaluation returns same result & keeps exact attempt count (5)
        conn = get_connection(self.db_path)
        try:
            res = evaluate_mock_submission(conn, session_id, answers)
            self.assertEqual(res["correct_count"], 3)
            self.assertEqual(res["wrong_count"], 2)
            self.assertEqual(res["unattempted_count"], 15)
            self.assertEqual(res["accuracy"], 60.0)
            attempt_count = conn.execute("SELECT COUNT(*) AS c FROM question_attempts").fetchone()["c"]
            self.assertEqual(attempt_count, 5)
        finally:
            conn.close()

        result_page = self.client.get(f"/mock/result/{session_id}")
        self.assertEqual(result_page.status_code, 200)
        self.assertIn(b"Mock Test Scorecard", result_page.data)
        self.assertIn(b"Section-Wise Performance", result_page.data)

    def test_timer_expiration_auto_submit_logic_and_timeout_submission(self):
        # Verify frontend countdown auto-submit logic is present
        js_resp = self.client.get("/static/js/mock_exam.js")
        self.assertEqual(js_resp.status_code, 200)
        self.assertIn(b"remainingSeconds <= 0", js_resp.data)
        self.assertIn(b"submitExam(true)", js_resp.data)

        # Verify backend grades full-duration auto-submit for 10-question mock (360s)
        token = self._csrf_token("/mock")
        start_resp = self.client.post(
            "/mock/start",
            data={"csrf_token": token, "test_type": "mixed", "question_count": "10"},
            follow_redirects=False,
        )
        session_id = int(start_resp.headers["Location"].rstrip("/").split("/")[-1])

        conn = get_connection(self.db_path)
        try:
            q_row = conn.execute(
                """
                SELECT ma.question_id, q.correct_option
                FROM mock_answers ma
                JOIN questions q ON q.id = ma.question_id
                WHERE ma.session_id = ?
                LIMIT 1
                """,
                (session_id,),
            ).fetchone()
        finally:
            conn.close()

        auto_submit = self.client.post(
            f"/api/mock/{session_id}/submit",
            headers={"X-CSRFToken": token},
            json={"answers": {str(q_row["question_id"]): q_row["correct_option"]}, "time_taken_seconds": 360},
        )
        self.assertEqual(auto_submit.status_code, 200)
        self.assertEqual(auto_submit.get_json()["score"], 2.0)

    def test_sectional_mock_creates_25_and_10_section_questions(self):
        conn = get_connection(self.db_path)
        try:
            session_id = create_mock_session(
                conn,
                test_type="sectional",
                section_filter="English Language",
            )
            details = get_mock_session_details(conn, session_id)
            self.assertEqual(details["total_questions"], 25)
            self.assertEqual(details["duration_minutes"], 15)
            for q in details["questions"]:
                self.assertEqual(q["section"], "English Language")

            session_10 = create_mock_session(
                conn,
                test_type="sectional",
                section_filter="Quantitative Aptitude",
                question_count=10,
            )
            details_10 = get_mock_session_details(conn, session_10)
            self.assertEqual(details_10["total_questions"], 10)
            self.assertEqual(details_10["duration_minutes"], 6)
            for q in details_10["questions"]:
                self.assertEqual(q["section"], "Quantitative Aptitude")
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
