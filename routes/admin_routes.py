"""Protected Admin Question Management routes."""

import sqlite3
from urllib.parse import urlparse

from flask import Blueprint, abort, flash, jsonify, redirect, render_template, request, session, url_for

from config import CATEGORIES, DIFFICULTIES, SECTIONS
from database.db import (
    create_admin_session,
    create_question_record,
    delete_question_record,
    get_db,
    get_question_by_id,
    revoke_admin_session,
    search_questions_admin,
    update_question_record,
)
from utils.security import (
    admin_required,
    client_rate_key,
    get_rate_limiter,
    is_admin_authenticated,
    is_admin_configured,
    rotate_csrf_token,
    verify_admin_credentials,
)


admin_bp = Blueprint("admin", __name__, url_prefix="/admin")


@admin_bp.after_request
def add_admin_no_cache_headers(response):
    """Prevent browser caching of sensitive admin pages and session checks."""
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    response.headers["Pragma"] = "no-cache"
    response.headers["Expires"] = "0"
    return response


def _safe_next_url(target: str) -> str:
    """Allow only local relative /admin redirects after login."""
    if target:
        parsed = urlparse(target)
        if not parsed.netloc and not parsed.scheme and target.startswith("/admin"):
            return target
    return url_for("admin.dashboard")


@admin_bp.route("/login", methods=["GET", "POST"])
def login():
    """Authenticate an administrator using environment-configured credentials."""
    if is_admin_authenticated():
        return redirect(url_for("admin.dashboard"))

    configured = is_admin_configured()
    error = None
    logged_out = request.args.get("logged_out") == "1"
    next_url = request.args.get("next") or request.form.get("next") or ""

    if request.method == "POST":
        if not configured:
            error = "Admin credentials are not configured in environment variables."
            return render_template(
                "admin_login.html", configured=configured, error=error, next_url=next_url, logged_out=False
            ), 503

        limiter = get_rate_limiter()
        if not limiter.allow(client_rate_key("admin_login"), max_requests=10, window_seconds=300):
            error = "Too many login attempts. Please wait a few minutes before retrying."
            return render_template(
                "admin_login.html", configured=configured, error=error, next_url=next_url, logged_out=False
            ), 429

        username = request.form.get("username", "")
        password = request.form.get("password", "")
        if verify_admin_credentials(username, password):
            clean_user = username.strip()
            session_token = create_admin_session(get_db(), clean_user)
            session["admin_authenticated"] = True
            session["admin_username"] = clean_user
            session["admin_session_token"] = session_token
            rotate_csrf_token()
            return redirect(_safe_next_url(next_url))

        error = "Invalid administrator username or password."
        return render_template(
            "admin_login.html", configured=configured, error=error, next_url=next_url, logged_out=False
        ), 401

    return render_template(
        "admin_login.html", configured=configured, error=error, next_url=next_url, logged_out=logged_out
    )


@admin_bp.route("/logout", methods=["POST"])
@admin_required
def logout():
    """Invalidate the current admin session on the server and redirect to login."""
    revoke_admin_session(get_db(), session.get("admin_session_token"))
    session.pop("admin_authenticated", None)
    session.pop("admin_username", None)
    session.pop("admin_session_token", None)
    rotate_csrf_token()
    return redirect(url_for("admin.login", logged_out=1))


@admin_bp.route("/api/session")
def session_status():
    """Verify active admin session status for multi-tab and bfcache checks."""
    if not is_admin_authenticated():
        return jsonify({"authenticated": False}), 401
    return jsonify({"authenticated": True}), 200


@admin_bp.route("/")
@admin_required
def dashboard():
    """Search, filter, and manage questions across all categories."""
    conn = get_db()
    category = request.args.get("category") or ""
    section = request.args.get("section") or ""
    difficulty = request.args.get("difficulty") or ""
    year_raw = request.args.get("year") or ""
    search = request.args.get("q") or ""
    exam_year = int(year_raw) if year_raw.isdigit() else None

    questions = search_questions_admin(
        conn,
        category=category or None,
        section=section or None,
        difficulty=difficulty or None,
        exam_year=exam_year,
        search=search or None,
    )
    years_rows = conn.execute(
        "SELECT DISTINCT exam_year FROM questions WHERE exam_year IS NOT NULL ORDER BY exam_year DESC"
    ).fetchall()

    return render_template(
        "admin_dashboard.html",
        questions=questions,
        categories=CATEGORIES,
        sections=SECTIONS,
        difficulties=DIFFICULTIES,
        years=[r["exam_year"] for r in years_rows],
        filters={
            "category": category,
            "section": section,
            "difficulty": difficulty,
            "year": year_raw,
            "q": search,
        },
    )


@admin_bp.route("/questions/new", methods=["GET", "POST"])
@admin_required
def create_question():
    """Create a new question in original, pyq, or mock banks."""
    form_data = {}
    error = None

    if request.method == "POST":
        form_data = dict(request.form)
        conn = get_db()
        try:
            create_question_record(conn, form_data)
            flash("Question added successfully.", "success")
            return redirect(url_for("admin.dashboard"))
        except (ValueError, sqlite3.IntegrityError) as exc:
            error = str(exc)

    return render_template(
        "admin_question_form.html",
        mode="create",
        question=form_data,
        categories=CATEGORIES,
        sections=SECTIONS,
        difficulties=DIFFICULTIES,
        error=error,
    )


@admin_bp.route("/questions/<int:question_id>/edit", methods=["GET", "POST"])
@admin_required
def edit_question(question_id: int):
    """Edit an existing question's text, options, answer, explanation, or PYQ metadata."""
    conn = get_db()
    existing = get_question_by_id(conn, question_id)
    if not existing:
        abort(404)

    error = None
    form_data = {
        "id": existing["id"],
        "question_code": existing["question_code"],
        "category": existing["category"],
        "section": existing["section"],
        "topic": existing["topic"],
        "difficulty": existing["difficulty"],
        "question_text": existing["question_text"],
        "option_a": existing["options"]["A"],
        "option_b": existing["options"]["B"],
        "option_c": existing["options"]["C"],
        "option_d": existing["options"]["D"],
        "correct_option": existing["correct_option"],
        "explanation": existing["explanation"],
        "exam_year": existing["exam_year"] or "",
        "exam_tier": existing["exam_tier"] or "",
        "exam_shift": existing["exam_shift"] or "",
        "source": existing["source"],
        "is_verified_pyq": existing["is_verified_pyq"],
    }

    if request.method == "POST":
        form_data = dict(request.form)
        form_data["id"] = question_id
        try:
            update_question_record(conn, question_id, form_data)
            flash("Question updated successfully.", "success")
            return redirect(url_for("admin.dashboard"))
        except (ValueError, sqlite3.IntegrityError) as exc:
            error = str(exc)

    return render_template(
        "admin_question_form.html",
        mode="edit",
        question=form_data,
        categories=CATEGORIES,
        sections=SECTIONS,
        difficulties=DIFFICULTIES,
        error=error,
    )


@admin_bp.route("/questions/<int:question_id>/delete", methods=["POST"])
@admin_required
def delete_question(question_id: int):
    """Delete a question record from the question bank."""
    conn = get_db()
    deleted = delete_question_record(conn, question_id)
    if not deleted:
        abort(404)
    flash("Question deleted.", "success")
    return redirect(url_for("admin.dashboard"))
