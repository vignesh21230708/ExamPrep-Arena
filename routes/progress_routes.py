"""Student Progress Tracking routes and analytics APIs."""

from flask import Blueprint, jsonify, render_template, request

from database.db import get_db, get_progress_summary, reset_student_progress
from utils.security import client_rate_key, get_or_create_student_id, get_rate_limiter


progress_bp = Blueprint("progress", __name__)


@progress_bp.route("/progress")
def progress_page():
    """Render the Student Progress Tracking dashboard."""
    conn = get_db()
    student_id = get_or_create_student_id()
    summary = get_progress_summary(conn, student_id=student_id)
    return render_template("progress.html", summary=summary)


@progress_bp.route("/api/progress/summary")
def progress_summary_api():
    """Return full student progress JSON for charts and dynamic updates."""
    conn = get_db()
    student_id = get_or_create_student_id()
    return jsonify(get_progress_summary(conn, student_id=student_id))


@progress_bp.route("/api/progress/reset", methods=["POST"])
def reset_progress_api():
    """Clear recorded attempts and mock sessions ONLY for the current visitor session."""
    limiter = get_rate_limiter()
    if not limiter.allow(client_rate_key("progress_reset"), max_requests=3, window_seconds=60):
        return jsonify({"error": "Too many reset requests. Please wait a minute and try again."}), 429

    payload = request.get_json(silent=True) or {}
    if payload.get("confirm") is not True:
        return jsonify({"error": "Explicit confirmation (confirm: true) is required to reset progress."}), 400

    conn = get_db()
    student_id = get_or_create_student_id()
    reset_student_progress(conn, student_id=student_id)
    return jsonify({"reset": True})
