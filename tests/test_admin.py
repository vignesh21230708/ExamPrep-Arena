"""Automated tests for protected Admin authentication and Question CRUD management."""

import os
import re
import tempfile
import unittest
from werkzeug.security import generate_password_hash

from app import create_app
from config import TestConfig
from database.db import get_connection


class TestAdminManagement(unittest.TestCase):
    """Test admin auth guards, CSRF protection, and question CRUD lifecycle."""

    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp_dir.name, "test_admin.db")

        class AdminConfiguredTestConfig(TestConfig):
            ADMIN_USERNAME = "arena_admin"
            ADMIN_PASSWORD_HASH = generate_password_hash("StrongTestPass!2026")

        self.app = create_app(AdminConfiguredTestConfig, database_path=self.db_path, seed=True)
        self.client = self.app.test_client()

    def tearDown(self):
        self.tmp_dir.cleanup()

    def _csrf_token(self, path: str = "/admin/login") -> str:
        resp = self.client.get(path)
        self.assertEqual(resp.status_code, 200)
        match = re.search(rb'<meta name="csrf-token" content="([^"]+)"', resp.data)
        self.assertIsNotNone(match)
        return match.group(1).decode("utf-8")

    def _login_admin(self):
        token = self._csrf_token("/admin/login")
        resp = self.client.post(
            "/admin/login",
            data={
                "csrf_token": token,
                "username": "arena_admin",
                "password": "StrongTestPass!2026",
            },
            follow_redirects=False,
        )
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/admin/", resp.headers["Location"])
        return self._csrf_token("/admin/")

    def test_unauthenticated_admin_routes_redirect_to_login(self):
        for path in ("/admin/", "/admin/questions/new", "/admin/questions/1/edit"):
            resp = self.client.get(path, follow_redirects=False)
            self.assertEqual(resp.status_code, 302, f"Expected redirect for unauthenticated {path}")
            self.assertIn("/admin/login", resp.headers["Location"])

        token = self._csrf_token("/admin/login")
        del_resp = self.client.post(
            "/admin/questions/1/delete",
            data={"csrf_token": token},
            follow_redirects=False,
        )
        self.assertEqual(del_resp.status_code, 302)
        self.assertIn("/admin/login", del_resp.headers["Location"])

    def test_admin_disabled_when_env_credentials_missing(self):
        class UnconfiguredAdminConfig(TestConfig):
            ADMIN_USERNAME = ""
            ADMIN_PASSWORD_HASH = ""

        unconfigured_app = create_app(UnconfiguredAdminConfig, database_path=self.db_path, seed=False)
        client = unconfigured_app.test_client()
        get_resp = client.get("/admin/login")
        match = re.search(rb'<meta name="csrf-token" content="([^"]+)"', get_resp.data)
        token = match.group(1).decode("utf-8")

        post_resp = client.post(
            "/admin/login",
            data={"csrf_token": token, "username": "admin", "password": "any"},
        )
        self.assertEqual(post_resp.status_code, 503)

    def test_admin_login_rejects_wrong_password_and_missing_csrf(self):
        # Missing CSRF
        no_csrf = self.client.post("/admin/login", data={"username": "arena_admin", "password": "StrongTestPass!2026"})
        self.assertEqual(no_csrf.status_code, 403)

        # Wrong password
        token = self._csrf_token("/admin/login")
        bad_pw = self.client.post(
            "/admin/login",
            data={"csrf_token": token, "username": "arena_admin", "password": "wrong-password"},
        )
        self.assertEqual(bad_pw.status_code, 401)

    def test_admin_search_create_edit_delete_and_logout(self):
        token = self._login_admin()

        # Search existing questions
        search_resp = self.client.get("/admin/?q=Prime+Numbers&category=original")
        self.assertEqual(search_resp.status_code, 200)
        self.assertIn(b"ORIG-QA-PRM-01", search_resp.data)

        # Reject marking an original question as verified PYQ
        invalid_verified = self.client.post(
            "/admin/questions/new",
            data={
                "csrf_token": token,
                "category": "original",
                "section": "Quantitative Aptitude",
                "difficulty": "Beginner",
                "topic": "Prime Numbers",
                "source": "Editorial",
                "question_text": "Test invalid flag",
                "option_a": "1",
                "option_b": "2",
                "option_c": "3",
                "option_d": "4",
                "correct_option": "B",
                "explanation": "Explanation",
                "is_verified_pyq": "1",
            },
        )
        self.assertEqual(invalid_verified.status_code, 200)
        self.assertIn(b"Only PYQ category questions can be marked as verified PYQs", invalid_verified.data)

        # Create a new original question
        create_resp = self.client.post(
            "/admin/questions/new",
            data={
                "csrf_token": token,
                "question_code": "ORIG-ADM-TEST-001",
                "category": "original",
                "section": "Quantitative Aptitude",
                "difficulty": "Intermediate",
                "topic": "Prime Numbers",
                "source": "Admin Editorial Review",
                "question_text": "What is the sum of the two primes between 30 and 40?",
                "option_a": "66",
                "option_b": "68",
                "option_c": "70",
                "option_d": "72",
                "correct_option": "B",
                "explanation": "The two primes between 30 and 40 are 31 and 37; 31 + 37 = 68.",
            },
            follow_redirects=False,
        )
        self.assertEqual(create_resp.status_code, 302)

        conn = get_connection(self.db_path)
        try:
            row = conn.execute(
                "SELECT id, question_text, correct_option FROM questions WHERE question_code = ?",
                ("ORIG-ADM-TEST-001",),
            ).fetchone()
            self.assertIsNotNone(row)
            created_id = row["id"]
        finally:
            conn.close()

        # Edit the created question
        edit_resp = self.client.post(
            f"/admin/questions/{created_id}/edit",
            data={
                "csrf_token": token,
                "question_code": "ORIG-ADM-TEST-001",
                "category": "pyq",
                "section": "Quantitative Aptitude",
                "difficulty": "Intermediate",
                "topic": "Prime Numbers",
                "source": "SSC Official Paper Archive (Confirmed)",
                "question_text": "Updated: What is 31 + 37?",
                "option_a": "66",
                "option_b": "68",
                "option_c": "70",
                "option_d": "72",
                "correct_option": "B",
                "explanation": "31 + 37 = 68.",
                "exam_year": "2023",
                "exam_tier": "Tier-I",
                "exam_shift": "Shift 2 (04 Aug 2023)",
                "is_verified_pyq": "1",
            },
            follow_redirects=False,
        )
        self.assertEqual(edit_resp.status_code, 302)

        conn = get_connection(self.db_path)
        try:
            updated = conn.execute("SELECT * FROM questions WHERE id = ?", (created_id,)).fetchone()
            self.assertEqual(updated["category"], "pyq")
            self.assertEqual(updated["exam_year"], 2023)
            self.assertEqual(updated["is_verified_pyq"], 1)
        finally:
            conn.close()

        # Delete requires CSRF
        bad_del = self.client.post(f"/admin/questions/{created_id}/delete")
        self.assertEqual(bad_del.status_code, 403)

        # Delete with valid CSRF succeeds
        del_resp = self.client.post(
            f"/admin/questions/{created_id}/delete",
            data={"csrf_token": token},
            follow_redirects=False,
        )
        self.assertEqual(del_resp.status_code, 302)

        conn = get_connection(self.db_path)
        try:
            gone = conn.execute("SELECT id FROM questions WHERE id = ?", (created_id,)).fetchone()
            self.assertIsNone(gone)
        finally:
            conn.close()

        # Logout revokes access
        logout_resp = self.client.post("/admin/logout", data={"csrf_token": token}, follow_redirects=False)
        self.assertEqual(logout_resp.status_code, 302)
        after_logout = self.client.get("/admin/", follow_redirects=False)
        self.assertEqual(after_logout.status_code, 302)
        self.assertIn("/admin/login", after_logout.headers["Location"])

    def test_cross_tab_logout_invalidates_server_session_and_allows_relogin(self):
        # Log in on Tab 1 and capture the active session cookie + token
        token = self._login_admin()
        with self.client.session_transaction() as sess:
            pre_logout_token = sess.get("admin_session_token")
            self.assertTrue(pre_logout_token)

        # Simulate Tab 2 having the pre-logout session cookie cached before logout
        tab2_replay_client = self.app.test_client()
        session_cookie = self.client.get_cookie("session")
        self.assertIsNotNone(session_cookie)
        tab2_replay_client.set_cookie("session", session_cookie.value)

        # Verify both Tab 1 and Tab 2 see protected admin markers and valid session before logout
        dash_resp = self.client.get("/admin/")
        self.assertEqual(dash_resp.status_code, 200)
        self.assertIn(b'data-admin-protected="1"', dash_resp.data)
        self.assertIn("no-store", dash_resp.headers.get("Cache-Control", ""))

        new_q_resp = tab2_replay_client.get("/admin/questions/new")
        self.assertEqual(new_q_resp.status_code, 200)
        self.assertIn(b'data-admin-protected="1"', new_q_resp.data)

        status_before = tab2_replay_client.get("/admin/api/session")
        self.assertEqual(status_before.status_code, 200)
        self.assertTrue(status_before.get_json()["authenticated"])

        # Tab 1 logs out -> redirects to /admin/login?logged_out=1
        logout_resp = self.client.post("/admin/logout", data={"csrf_token": token}, follow_redirects=False)
        self.assertEqual(logout_resp.status_code, 302)
        self.assertIn("/admin/login?logged_out=1", logout_resp.headers["Location"])

        login_landing = self.client.get(logout_resp.headers["Location"])
        self.assertEqual(login_landing.status_code, 200)
        self.assertIn(b'data-logged-out="1"', login_landing.data)
        self.assertIn(b"admin.js", login_landing.data)

        # Verify server-side admin_sessions row was revoked in SQLite
        conn = get_connection(self.db_path)
        try:
            row = conn.execute(
                "SELECT is_active, revoked_at FROM admin_sessions WHERE token = ?",
                (pre_logout_token,),
            ).fetchone()
            self.assertIsNotNone(row)
            self.assertEqual(row["is_active"], 0)
            self.assertIsNotNone(row["revoked_at"])
        finally:
            conn.close()

        # Verify cross-tab broadcast & DOM clear logic exists in static/js/admin.js
        js_resp = self.client.get("/static/js/admin.js")
        self.assertEqual(js_resp.status_code, 200)
        js_body = js_resp.data
        js_resp.close()
        self.assertIn(b"BroadcastChannel", js_body)
        self.assertIn(b"examprep_admin_logout", js_body)
        self.assertIn(b"clearAdminContentAndRedirect", js_body)
        self.assertIn(b"window.location.replace", js_body)

        # Tab 2's pre-logout cookie replay AND Tab 1 must be rejected on ALL protected admin routes/actions
        for stale_client in (self.client, tab2_replay_client):
            self.assertEqual(stale_client.get("/admin/api/session").status_code, 401)
            for protected_get in ("/admin/", "/admin/questions/new", "/admin/questions/1/edit"):
                r = stale_client.get(protected_get, follow_redirects=False)
                self.assertEqual(r.status_code, 302, f"Expected redirect for {protected_get} after logout")
                self.assertIn("/admin/login", r.headers["Location"])

        # Protected POST actions must also reject the invalidated session
        tab2_csrf = self._csrf_token_for(tab2_replay_client, "/admin/login")
        for post_path in ("/admin/questions/new", "/admin/questions/1/edit", "/admin/questions/1/delete", "/admin/logout"):
            r_post = tab2_replay_client.post(
                post_path,
                data={"csrf_token": tab2_csrf},
                follow_redirects=False,
            )
            self.assertEqual(r_post.status_code, 302, f"Expected redirect for POST {post_path} after logout")
            self.assertIn("/admin/login", r_post.headers["Location"])

        # Admin account is NOT disabled/deleted: user can log in again on Tab 2 normally
        relogin_resp = tab2_replay_client.post(
            "/admin/login",
            data={
                "csrf_token": tab2_csrf,
                "username": "arena_admin",
                "password": "StrongTestPass!2026",
            },
            follow_redirects=False,
        )
        self.assertEqual(relogin_resp.status_code, 302)
        self.assertIn("/admin/", relogin_resp.headers["Location"])

        status_after_relogin = tab2_replay_client.get("/admin/api/session")
        self.assertEqual(status_after_relogin.status_code, 200)
        self.assertTrue(status_after_relogin.get_json()["authenticated"])
        self.assertEqual(tab2_replay_client.get("/admin/").status_code, 200)

        # Public site behavior remains intact and hides admin nav link when unauthenticated
        public_home = self.client.get("/")
        self.assertEqual(public_home.status_code, 200)
        self.assertNotIn(b'href="/admin/"', public_home.data)
        self.assertEqual(self.client.get("/practice").status_code, 200)
        self.assertEqual(self.client.get("/pyqs").status_code, 200)
        self.assertEqual(self.client.get("/mock").status_code, 200)
        self.assertEqual(self.client.get("/progress").status_code, 200)

    def _csrf_token_for(self, client, path: str) -> str:
        resp = client.get(path)
        self.assertEqual(resp.status_code, 200)
        match = re.search(rb'<meta name="csrf-token" content="([^"]+)"', resp.data)
        self.assertIsNotNone(match)
        return match.group(1).decode("utf-8")


if __name__ == "__main__":
    unittest.main()
