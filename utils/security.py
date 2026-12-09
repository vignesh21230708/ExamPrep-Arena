"""CSRF protection, security headers, rate limiting, and admin session guards."""

import hmac
import secrets
import time
from functools import wraps
from typing import Callable

from flask import current_app, jsonify, redirect, request, session, url_for
from werkzeug.security import check_password_hash

from database.db import get_db, is_admin_session_active


CSRF_SESSION_KEY = "_csrf_token"
PROTECTED_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


class SlidingWindowLimiter:
    """In-memory per-key sliding-window rate limiter."""

    def __init__(self) -> None:
        self._hits: dict[str, list[float]] = {}

    def allow(self, key: str, max_requests: int, window_seconds: int) -> bool:
        now = time.monotonic()
        cutoff = now - window_seconds
        timestamps = [ts for ts in self._hits.get(key, []) if ts > cutoff]
        if len(timestamps) >= max_requests:
            self._hits[key] = timestamps
            return False
        timestamps.append(now)
        self._hits[key] = timestamps
        return True


def get_rate_limiter() -> SlidingWindowLimiter:
    """Return the app-scoped SlidingWindowLimiter instance."""
    limiter = current_app.extensions.get("rate_limiter")
    if limiter is None:
        limiter = SlidingWindowLimiter()
        current_app.extensions["rate_limiter"] = limiter
    return limiter


def client_rate_key(scope: str) -> str:
    """Build a rate-limit key scoped by endpoint category and remote IP."""
    remote = request.remote_addr or "local"
    return f"{scope}:{remote}"


def generate_csrf_token() -> str:
    """Get or generate a per-session cryptographically strong CSRF token."""
    token = session.get(CSRF_SESSION_KEY)
    if not token:
        token = secrets.token_urlsafe(32)
        session[CSRF_SESSION_KEY] = token
    return token


def rotate_csrf_token() -> str:
    """Rotate the session CSRF token (e.g., on authentication state change)."""
    token = secrets.token_urlsafe(32)
    session[CSRF_SESSION_KEY] = token
    return token


def extract_submitted_csrf_token() -> str:
    """Extract CSRF token from request headers, form body, or JSON payload."""
    header_token = request.headers.get("X-CSRFToken") or request.headers.get("X-CSRF-Token")
    if header_token:
        return header_token.strip()
    form_token = request.form.get("csrf_token")
    if form_token:
        return form_token.strip()
    if request.is_json:
        payload = request.get_json(silent=True) or {}
        if isinstance(payload, dict) and isinstance(payload.get("csrf_token"), str):
            return payload["csrf_token"].strip()
    return ""


def validate_csrf_request():
    """Validate CSRF token on state-changing HTTP requests."""
    if not current_app.config.get("CSRF_ENABLED", True):
        return None
    if request.method not in PROTECTED_METHODS:
        return None

    expected = session.get(CSRF_SESSION_KEY, "")
    submitted = extract_submitted_csrf_token()
    if not expected or not submitted or not hmac.compare_digest(expected, submitted):
        if request.path.startswith("/api/") or request.is_json:
            return jsonify({"error": "Invalid or missing CSRF token."}), 403
        return "Forbidden: Invalid or missing CSRF token.", 403
    return None


def apply_security_headers(response):
    """Attach standard HTTP security headers to every response."""
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; "
        "script-src 'self'; "
        "style-src 'self'; "
        "img-src 'self' data:; "
        "font-src 'self'; "
        "object-src 'none'; "
        "base-uri 'self'; "
        "frame-ancestors 'none'; "
        "form-action 'self'",
    )
    return response


def is_admin_configured() -> bool:
    """Return True if environment-configured admin credentials exist."""
    username = (current_app.config.get("ADMIN_USERNAME") or "").strip()
    pw_hash = (current_app.config.get("ADMIN_PASSWORD_HASH") or "").strip()
    return bool(username and pw_hash)


def verify_admin_credentials(username: str, password: str) -> bool:
    """Verify submitted admin username and password against configured hash."""
    if not is_admin_configured():
        return False
    expected_user = current_app.config["ADMIN_USERNAME"]
    expected_hash = current_app.config["ADMIN_PASSWORD_HASH"]
    user_ok = hmac.compare_digest(username.strip(), expected_user)
    pass_ok = check_password_hash(expected_hash, password)
    return user_ok and pass_ok


def is_admin_authenticated() -> bool:
    """Check whether the current session holds a valid, active server-side admin session."""
    if not is_admin_configured():
        return False
    if session.get("admin_authenticated") is not True:
        return False

    expected_user = str(current_app.config.get("ADMIN_USERNAME", ""))
    session_user = str(session.get("admin_username", ""))
    if not hmac.compare_digest(session_user, expected_user):
        return False

    token = session.get("admin_session_token")
    return is_admin_session_active(get_db(), token, expected_user)


def admin_required(view: Callable) -> Callable:
    """Require an authenticated admin session for protected routes."""

    @wraps(view)
    def wrapped(*args, **kwargs):
        if not is_admin_authenticated():
            if request.path.startswith("/api/") or request.path.startswith("/admin/api/"):
                return jsonify({"error": "Admin authentication required."}), 401
            return redirect(url_for("admin.login", next=request.path))
        return view(*args, **kwargs)

    return wrapped


def get_or_create_student_id() -> str:
    """Return a signed-session visitor identifier for isolated student progress."""
    student_id = session.get("student_id")
    if not isinstance(student_id, str) or not student_id.strip():
        student_id = secrets.token_urlsafe(18)
        session["student_id"] = student_id
    return student_id

