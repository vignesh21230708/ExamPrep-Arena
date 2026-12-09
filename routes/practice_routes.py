"""Original Aptitude Practice routes and API endpoints."""

from flask import Blueprint, jsonify, render_template, request

from database.db import get_db, get_filter_metadata, get_questions
from routes._helpers import handle_single_question_check


practice_bp = Blueprint("practice", __name__)


@practice_bp.route("/practice")
def practice_page():
    """Render the Original Aptitude Practice page."""
    conn = get_db()
    meta = get_filter_metadata(conn, "original")
    return render_template("practice.html", meta=meta)


@practice_bp.route("/api/practice/questions")
def get_practice_questions():
    """Fetch original practice questions filtered by section, difficulty, and topic."""
    conn = get_db()
    section = request.args.get("section") or None
    difficulty = request.args.get("difficulty") or None
    topic = request.args.get("topic") or None
    randomize = request.args.get("randomize", "1") == "1"
    limit_raw = request.args.get("limit")
    limit = int(limit_raw) if limit_raw and limit_raw.isdigit() else None

    questions = get_questions(
        conn,
        category="original",
        section=section,
        difficulty=difficulty,
        topic=topic,
        limit=limit,
        randomize=randomize,
        include_answer=False,
    )
    return jsonify({"questions": questions, "count": len(questions)})


@practice_bp.route("/api/practice/check", methods=["POST"])
def check_practice_answer():
    """Grade an original practice answer and record it in progress history."""
    return handle_single_question_check("original")
