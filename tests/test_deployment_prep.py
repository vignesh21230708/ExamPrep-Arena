"""Tests for pre-deployment readiness: WAL mode, restart persistence, progress isolation, ProxyFix, and config files."""

import os
import re
import tempfile
import unittest
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import generate_password_hash

from app import create_app
from config import BASE_DIR, TestConfig
from database.db import get_connection
from database.seed import seed_database


class TestDeploymentPreparation(unittest.TestCase):
    """Verify SQLite WAL/timeout, restart-safe seeding, visitor isolation, and ProxyFix."""

    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp_dir.name, "test_deploy.db")

        class DeployTestConfig(TestConfig):
            ADMIN_USERNAME = "deploy_admin"
            ADMIN_PASSWORD_HASH = generate_password_hash("DeployPass!2026")
            TRUSTED_PROXY_COUNT = 1

        self.config_cls = DeployTestConfig
        self.app = create_app(DeployTestConfig, database_path=self.db_path, seed=True)

    def tearDown(self):
        self.tmp_dir.cleanup()

    def _get_csrf(self, client, path: str = "/") -> str:
        resp = client.get(path)
        self.assertEqual(resp.status_code, 200)
        match = re.search(rb'<meta name="csrf-token" content="([^"]+)"', resp.data)
        self.assertIsNotNone(match)
        return match.group(1).decode("utf-8")

    def test_sqlite_wal_mode_and_15s_busy_timeout(self):
        conn = get_connection(self.db_path)
        try:
            journal_mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
            busy_timeout = conn.execute("PRAGMA busy_timeout;").fetchone()[0]
            self.assertEqual(str(journal_mode).lower(), "wal")
            self.assertEqual(int(busy_timeout), 15000)
        finally:
            conn.close()

    def test_restart_preserves_admin_edits_and_deletions_until_explicit_reseed(self):
        admin_client = self.app.test_client()
        token = self._get_csrf(admin_client, "/admin/login")
        login_resp = admin_client.post(
            "/admin/login",
            data={"csrf_token": token, "username": "deploy_admin", "password": "DeployPass!2026"},
            follow_redirects=False,
        )
        self.assertEqual(login_resp.status_code, 302)
        token = self._get_csrf(admin_client, "/admin/")

        conn = get_connection(self.db_path)
        try:
            q_edit = conn.execute(
                "SELECT id FROM questions WHERE question_code = 'ORIG-QA-PRM-01'"
            ).fetchone()
            q_del = conn.execute(
                "SELECT id FROM questions WHERE question_code = 'ORIG-QA-PRM-02'"
            ).fetchone()
            self.assertIsNotNone(q_edit)
            self.assertIsNotNone(q_del)
            edit_id = q_edit["id"]
            del_id = q_del["id"]
        finally:
            conn.close()

        # Admin edits ORIG-QA-PRM-01 and deletes ORIG-QA-PRM-02
        edit_resp = admin_client.post(
            f"/admin/questions/{edit_id}/edit",
            data={
                "csrf_token": token,
                "question_code": "ORIG-QA-PRM-01",
                "category": "original",
                "section": "Quantitative Aptitude",
                "difficulty": "Beginner",
                "topic": "Prime Numbers",
                "source": "Admin Curated Update",
                "question_text": "Edited across restart: sum of first five primes?",
                "option_a": "18",
                "option_b": "26",
                "option_c": "28",
                "option_d": "29",
                "correct_option": "C",
                "explanation": "Updated explanation.",
            },
            follow_redirects=False,
        )
        self.assertEqual(edit_resp.status_code, 302)

        del_resp = admin_client.post(
            f"/admin/questions/{del_id}/delete",
            data={"csrf_token": token},
            follow_redirects=False,
        )
        self.assertEqual(del_resp.status_code, 302)

        # Simulate server restart by booting a fresh app instance on the same DB
        restarted_app = create_app(self.config_cls, database_path=self.db_path, seed=True)
        conn = get_connection(self.db_path)
        try:
            edited_after = conn.execute(
                "SELECT question_text FROM questions WHERE question_code = 'ORIG-QA-PRM-01'"
            ).fetchone()
            deleted_after = conn.execute(
                "SELECT id FROM questions WHERE question_code = 'ORIG-QA-PRM-02'"
            ).fetchone()
            self.assertEqual(edited_after["question_text"], "Edited across restart: sum of first five primes?")
            self.assertIsNone(deleted_after, "Deleted seeded question should NOT be recreated on restart")
        finally:
            conn.close()

        # Explicit CLI reseed restores the default seeded bank
        cli_result = restarted_app.test_cli_runner().invoke(args=["reseed"])
        self.assertEqual(cli_result.exit_code, 0)
        self.assertIn("Reseeded database", cli_result.output)

        conn = get_connection(self.db_path)
        try:
            restored = conn.execute(
                "SELECT question_text FROM questions WHERE question_code = 'ORIG-QA-PRM-02'"
            ).fetchone()
            self.assertIsNotNone(restored)
        finally:
            conn.close()

    def test_public_progress_and_mock_sessions_are_isolated_per_visitor(self):
        client_a = self.app.test_client()
        client_b = self.app.test_client()

        token_a = self._get_csrf(client_a, "/practice")
        token_b = self._get_csrf(client_b, "/practice")

        # Fetch two original questions
        qs = client_a.get("/api/practice/questions?limit=2&randomize=0").get_json()["questions"]
        q_a, q_b = qs[0], qs[1]

        # Visitor A solves q_a and starts/submits a 10-Q mock
        r_a = client_a.post(
            "/api/practice/check",
            headers={"X-CSRFToken": token_a},
            json={"question_id": q_a["id"], "selected_option": "A"},
        )
        self.assertEqual(r_a.status_code, 200)

        mock_start = client_a.post(
            "/mock/start",
            data={"csrf_token": token_a, "test_type": "mixed", "question_count": "10"},
            follow_redirects=False,
        )
        self.assertEqual(mock_start.status_code, 302)
        session_a_id = int(mock_start.headers["Location"].rstrip("/").split("/")[-1])

        # Visitor B cannot view or mutate Visitor A's mock session
        self.assertEqual(client_b.get(f"/mock/exam/{session_a_id}").status_code, 404)
        self.assertEqual(
            client_b.post(
                f"/api/mock/{session_a_id}/save",
                headers={"X-CSRFToken": token_b},
                json={"question_id": q_a["id"], "selected_option": "A"},
            ).status_code,
            404,
        )
        self.assertEqual(
            client_b.post(
                f"/api/mock/{session_a_id}/submit",
                headers={"X-CSRFToken": token_b},
                json={"answers": {}},
            ).status_code,
            404,
        )

        # Visitor A completes their mock
        self.assertEqual(
            client_a.post(
                f"/api/mock/{session_a_id}/submit",
                headers={"X-CSRFToken": token_a},
                json={"answers": {}, "time_taken_seconds": 30},
            ).status_code,
            200,
        )
        self.assertEqual(client_a.get(f"/mock/result/{session_a_id}").status_code, 200)
        self.assertEqual(client_b.get(f"/mock/result/{session_a_id}").status_code, 404)

        # Visitor B has zero attempts & mocks before solving anything
        summary_b_before = client_b.get("/api/progress/summary").get_json()
        self.assertEqual(summary_b_before["overall"]["total_attempts"], 0)
        self.assertEqual(summary_b_before["overall"]["mocks_completed"], 0)

        # Visitor B solves q_b
        self.assertEqual(
            client_b.post(
                "/api/practice/check",
                headers={"X-CSRFToken": token_b},
                json={"question_id": q_b["id"], "selected_option": "B"},
            ).status_code,
            200,
        )

        # Visitor A resets their own progress -> Visitor B's progress remains intact
        reset_a = client_a.post(
            "/api/progress/reset",
            headers={"X-CSRFToken": token_a},
            json={"confirm": True},
        )
        self.assertEqual(reset_a.status_code, 200)

        summary_a_after = client_a.get("/api/progress/summary").get_json()
        summary_b_after = client_b.get("/api/progress/summary").get_json()
        self.assertEqual(summary_a_after["overall"]["total_attempts"], 0)
        self.assertEqual(summary_a_after["overall"]["mocks_completed"], 0)
        self.assertEqual(summary_b_after["overall"]["total_attempts"], 1)

    def test_proxy_fix_configured_and_separates_rate_limit_by_forwarded_ip(self):
        self.assertIsInstance(self.app.wsgi_app, ProxyFix)
        self.assertEqual(self.app.wsgi_app.x_for, 1)
        self.assertEqual(self.app.wsgi_app.x_proto, 1)

        c1 = self.app.test_client()
        c2 = self.app.test_client()
        t1 = self._get_csrf(c1, "/progress")
        t2 = self._get_csrf(c2, "/progress")

        # Exhaust 3 reset limit for IP 203.0.113.10
        for _ in range(3):
            r = c1.post(
                "/api/progress/reset",
                headers={"X-CSRFToken": t1, "X-Forwarded-For": "203.0.113.10", "X-Forwarded-Proto": "https"},
                json={"confirm": True},
            )
            self.assertEqual(r.status_code, 200)

        blocked = c1.post(
            "/api/progress/reset",
            headers={"X-CSRFToken": t1, "X-Forwarded-For": "203.0.113.10", "X-Forwarded-Proto": "https"},
            json={"confirm": True},
        )
        self.assertEqual(blocked.status_code, 429)

        # Distinct client IP 203.0.113.20 still succeeds
        allowed = c2.post(
            "/api/progress/reset",
            headers={"X-CSRFToken": t2, "X-Forwarded-For": "203.0.113.20", "X-Forwarded-Proto": "https"},
            json={"confirm": True},
        )
        self.assertEqual(allowed.status_code, 200)

    def test_deployment_artifacts_exist_and_pin_supported_python(self):
        with open(os.path.join(BASE_DIR, "requirements.txt"), encoding="utf-8") as f:
            reqs = f.read()
        self.assertIn("Flask==", reqs)
        self.assertIn("gunicorn==", reqs)

        with open(os.path.join(BASE_DIR, "Procfile"), encoding="utf-8") as f:
            procfile = f.read()
        self.assertIn("gunicorn", procfile)
        self.assertIn("--workers 1", procfile)
        self.assertIn("--threads 4", procfile)

        with open(os.path.join(BASE_DIR, ".python-version"), encoding="utf-8") as f:
            py_ver = f.read().strip()
        self.assertTrue(py_ver.startswith("3.12."))

        with open(os.path.join(BASE_DIR, "runtime.txt"), encoding="utf-8") as f:
            runtime = f.read().strip()
        self.assertEqual(runtime, f"python-{py_ver}")

        with open(os.path.join(BASE_DIR, ".gitignore"), encoding="utf-8") as f:
            gitignore = f.read()
        self.assertIn(".env", gitignore)
        self.assertIn("database/*.db", gitignore)
        self.assertIn("__pycache__/", gitignore)


if __name__ == "__main__":
    unittest.main()
