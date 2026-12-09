"""Automated tests for admin-only safe bulk question import (JSON & CSV)."""

import csv
import io
import json
import os
import re
import tempfile
import unittest
from werkzeug.security import generate_password_hash

from app import create_app
from config import TestConfig
from database.db import get_connection
from utils.bulk_import import SUPPORTED_IMPORT_FIELD_SET


class TestBulkQuestionImport(unittest.TestCase):
    """Test template downloads, preview validation, duplicate detection, unverified default, and confirmation."""

    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp_dir.name, "test_bulk_import.db")

        class BulkImportTestConfig(TestConfig):
            ADMIN_USERNAME = "import_admin"
            ADMIN_PASSWORD_HASH = generate_password_hash("BulkImport!2026")

        self.app = create_app(BulkImportTestConfig, database_path=self.db_path, seed=True)
        self.client = self.app.test_client()

    def tearDown(self):
        self.tmp_dir.cleanup()

    def _get_csrf(self, path: str = "/admin/login") -> str:
        resp = self.client.get(path)
        self.assertEqual(resp.status_code, 200)
        match = re.search(rb'<meta name="csrf-token" content="([^"]+)"', resp.data)
        self.assertIsNotNone(match)
        return match.group(1).decode("utf-8")

    def _login_admin(self) -> str:
        token = self._get_csrf("/admin/login")
        resp = self.client.post(
            "/admin/login",
            data={"csrf_token": token, "username": "import_admin", "password": "BulkImport!2026"},
            follow_redirects=False,
        )
        self.assertEqual(resp.status_code, 302)
        return self._get_csrf("/admin/questions/import")

    def _db_count(self) -> int:
        conn = get_connection(self.db_path)
        try:
            return conn.execute("SELECT COUNT(*) FROM questions").fetchone()[0]
        finally:
            conn.close()

    def test_bulk_import_routes_require_admin_and_csrf(self):
        for path in ("/admin/questions/import", "/admin/questions/import/template?format=json"):
            resp = self.client.get(path, follow_redirects=False)
            self.assertEqual(resp.status_code, 302)
            self.assertIn("/admin/login", resp.headers["Location"])

        # Missing CSRF on confirm POST
        resp_no_csrf = self.client.post("/admin/questions/import/confirm", data={"batch_id": "abc"})
        self.assertEqual(resp_no_csrf.status_code, 403)

    def test_downloadable_templates_contain_only_supported_schema_fields(self):
        self._login_admin()

        json_resp = self.client.get("/admin/questions/import/template?format=json")
        self.assertEqual(json_resp.status_code, 200)
        json_data = json.loads(json_resp.data.decode("utf-8"))
        self.assertIn("questions", json_data)
        self.assertEqual(set(json_data["questions"][0].keys()), SUPPORTED_IMPORT_FIELD_SET)
        self.assertEqual(json_data["questions"][0]["is_verified_pyq"], 0)

        csv_resp = self.client.get("/admin/questions/import/template?format=csv")
        self.assertEqual(csv_resp.status_code, 200)
        reader = csv.reader(io.StringIO(csv_resp.data.decode("utf-8")))
        header = next(reader)
        self.assertEqual(set(header), SUPPORTED_IMPORT_FIELD_SET)

    def test_json_preview_does_not_write_until_confirm_and_forces_unverified_pyq(self):
        token = self._login_admin()
        initial_count = self._db_count()

        payload = {
            "questions": [
                {
                    "question_code": "PYQ-TEST-IMP-001",
                    "category": "pyq",
                    "section": "General Awareness",
                    "topic": "Indian Polity",
                    "difficulty": "Intermediate",
                    "question_text": "Sample test question for import workflow?",
                    "option_a": "Option One",
                    "option_b": "Option Two",
                    "option_c": "Option Three",
                    "option_d": "Option Four",
                    "correct_option": "B",
                    "explanation": "Option Two is correct in this fixture.",
                    "exam_year": 2024,
                    "exam_tier": "Tier-I",
                    "exam_shift": "Shift 1 (1 July 2024) — Memory-Based",
                    "source": "Third-Party Memory Archive (https://example.org/paper)",
                    "is_verified_pyq": 1,  # Attempted override must be forced to 0
                }
            ]
        }

        preview_resp = self.client.post(
            "/admin/questions/import",
            data={
                "csrf_token": token,
                "import_file": (io.BytesIO(json.dumps(payload).encode("utf-8")), "sample.json"),
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(preview_resp.status_code, 200)
        self.assertIn(b"Ready to Confirm", preview_resp.data)
        self.assertIn(b"PYQ-TEST-IMP-001", preview_resp.data)
        self.assertIn(b"is_verified_pyq = 0", preview_resp.data)

        # Zero DB writes happened during preview
        self.assertEqual(self._db_count(), initial_count)

        batch_match = re.search(rb'name="batch_id"\s+value="([^"]+)"', preview_resp.data)
        self.assertIsNotNone(batch_match)
        batch_id = batch_match.group(1).decode("utf-8")

        # Confirm import
        confirm_resp = self.client.post(
            "/admin/questions/import/confirm",
            data={"csrf_token": token, "batch_id": batch_id},
            follow_redirects=False,
        )
        self.assertEqual(confirm_resp.status_code, 302)
        self.assertEqual(self._db_count(), initial_count + 1)

        conn = get_connection(self.db_path)
        try:
            row = conn.execute(
                "SELECT source, exam_shift, is_verified_pyq FROM questions WHERE question_code = ?",
                ("PYQ-TEST-IMP-001",),
            ).fetchone()
            self.assertIsNotNone(row)
            self.assertEqual(row["source"], "Third-Party Memory Archive (https://example.org/paper)")
            self.assertEqual(row["exam_shift"], "Shift 1 (1 July 2024) — Memory-Based")
            self.assertEqual(row["is_verified_pyq"], 0)
        finally:
            conn.close()

        # Replaying same batch_id is safely ignored
        replay_resp = self.client.post(
            "/admin/questions/import/confirm",
            data={"csrf_token": token, "batch_id": batch_id},
            follow_redirects=False,
        )
        self.assertEqual(replay_resp.status_code, 302)
        self.assertEqual(self._db_count(), initial_count + 1)

    def test_csv_valid_import_and_unverified_default(self):
        token = self._login_admin()
        initial_count = self._db_count()

        csv_buf = io.StringIO()
        writer = csv.writer(csv_buf, lineterminator="\n")
        writer.writerow([
            "question_code", "category", "section", "topic", "difficulty",
            "question_text", "option_a", "option_b", "option_c", "option_d",
            "correct_option", "explanation", "exam_year", "exam_tier",
            "exam_shift", "source", "is_verified_pyq",
        ])
        writer.writerow([
            "PYQ-CSV-IMP-001", "pyq", "Quantitative Aptitude", "Percentage", "Beginner",
            "What is 10 percent of 200?", "10", "20", "30", "40",
            "B", "10% of 200 equals 20.", "2024", "Tier-I",
            "Shift 1 (1 July 2024) — Memory-Based", "Third-Party CSV (https://example.org/csv)", "1",
        ])

        preview_resp = self.client.post(
            "/admin/questions/import",
            data={
                "csrf_token": token,
                "import_file": (io.BytesIO(csv_buf.getvalue().encode("utf-8")), "questions.csv"),
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(preview_resp.status_code, 200)
        batch_id = re.search(rb'name="batch_id"\s+value="([^"]+)"', preview_resp.data).group(1).decode("utf-8")
        self.assertEqual(self._db_count(), initial_count)

        self.client.post(
            "/admin/questions/import/confirm",
            data={"csrf_token": token, "batch_id": batch_id},
            follow_redirects=False,
        )
        self.assertEqual(self._db_count(), initial_count + 1)

        conn = get_connection(self.db_path)
        try:
            row = conn.execute(
                "SELECT is_verified_pyq FROM questions WHERE question_code = ?",
                ("PYQ-CSV-IMP-001",),
            ).fetchone()
            self.assertEqual(row["is_verified_pyq"], 0)
        finally:
            conn.close()

    def test_invalid_rows_unsupported_fields_and_duplicates_are_rejected_without_db_writes(self):
        token = self._login_admin()
        initial_count = self._db_count()

        bad_payload = {
            "questions": [
                {
                    # Row 1: invalid correct_option & missing explanation
                    "question_code": "PYQ-BAD-001",
                    "category": "pyq",
                    "section": "General Intelligence",
                    "topic": "Number Series",
                    "difficulty": "Beginner",
                    "question_text": "Bad option test",
                    "option_a": "1",
                    "option_b": "2",
                    "option_c": "3",
                    "option_d": "4",
                    "correct_option": "E",
                    "explanation": "",
                    "exam_year": 2024,
                    "exam_tier": "Tier-I",
                    "exam_shift": "Shift 1",
                    "source": "Example",
                },
                {
                    # Row 2: unsupported field (source_url)
                    "question_code": "PYQ-BAD-002",
                    "category": "pyq",
                    "section": "English Language",
                    "topic": "Synonyms",
                    "difficulty": "Beginner",
                    "question_text": "Unsupported field test",
                    "option_a": "A1",
                    "option_b": "B1",
                    "option_c": "C1",
                    "option_d": "D1",
                    "correct_option": "A",
                    "explanation": "Valid explanation",
                    "exam_year": 2024,
                    "exam_tier": "Tier-I",
                    "exam_shift": "Shift 1",
                    "source": "Example",
                    "source_url": "https://example.org",
                },
                {
                    # Row 3: duplicate question_code already in seeded DB
                    "question_code": "PYQ-2024-GI-01",
                    "category": "pyq",
                    "section": "General Intelligence",
                    "topic": "Number Series",
                    "difficulty": "Beginner",
                    "question_text": "DB duplicate test",
                    "option_a": "1",
                    "option_b": "2",
                    "option_c": "3",
                    "option_d": "4",
                    "correct_option": "A",
                    "explanation": "Explanation",
                    "exam_year": 2024,
                    "exam_tier": "Tier-I",
                    "exam_shift": "Shift 1",
                    "source": "Example",
                },
                {
                    # Row 4: valid unique code
                    "question_code": "PYQ-DUP-IN-FILE",
                    "category": "pyq",
                    "section": "General Intelligence",
                    "topic": "Number Series",
                    "difficulty": "Beginner",
                    "question_text": "First occurrence",
                    "option_a": "1",
                    "option_b": "2",
                    "option_c": "3",
                    "option_d": "4",
                    "correct_option": "A",
                    "explanation": "Explanation",
                    "exam_year": 2024,
                    "exam_tier": "Tier-I",
                    "exam_shift": "Shift 1",
                    "source": "Example",
                },
                {
                    # Row 5: duplicate question_code within same file
                    "question_code": "PYQ-DUP-IN-FILE",
                    "category": "pyq",
                    "section": "General Intelligence",
                    "topic": "Number Series",
                    "difficulty": "Beginner",
                    "question_text": "Second occurrence",
                    "option_a": "1",
                    "option_b": "2",
                    "option_c": "3",
                    "option_d": "4",
                    "correct_option": "A",
                    "explanation": "Explanation",
                    "exam_year": 2024,
                    "exam_tier": "Tier-I",
                    "exam_shift": "Shift 1",
                    "source": "Example",
                },
            ]
        }

        resp = self.client.post(
            "/admin/questions/import",
            data={
                "csrf_token": token,
                "import_file": (io.BytesIO(json.dumps(bad_payload).encode("utf-8")), "invalid.json"),
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Import Blocked", resp.data)
        self.assertIn(b"Unsupported field(s): source_url", resp.data)
        self.assertIn(b"already exists in database", resp.data)
        self.assertIn(b"first appeared at row 4", resp.data)
        self.assertNotIn(b'name="batch_id"', resp.data)
        self.assertEqual(self._db_count(), initial_count)


if __name__ == "__main__":
    unittest.main()
