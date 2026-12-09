"""SSC CHSL Previous-Year Questions (PYQ) routes and API endpoints."""

from flask import Blueprint, jsonify, render_template, request

from database.db import get_db, get_filter_metadata, get_questions
from routes._helpers import handle_single_question_check


pyq_bp = Blueprint("pyq", __name__)


@pyq_bp.route("/pyqs")
def pyqs_page():
    """Render the SSC CHSL Previous-Year Questions archive page."""
    conn = get_db()
    meta = get_filter_metadata(conn, "pyq")
    return render_template("pyqs.html", meta=meta)


@pyq_bp.route("/api/pyqs/questions")
def get_pyq_questions():
    """Fetch SSC CHSL PYQ items filtered by exam year, section, topic, and difficulty."""
    conn = get_db()
    year_raw = request.args.get("year")
    exam_year = int(year_raw) if year_raw and year_raw.isdigit() else None
    section = request.args.get("section") or None
    topic = request.args.get("topic") or None
    difficulty = request.args.get("difficulty") or None
    randomize = request.args.get("randomize", "0") == "1"
    limit_raw = request.args.get("limit")
    limit = int(limit_raw) if limit_raw and limit_raw.isdigit() else None

    questions = get_questions(
        conn,
        category="pyq",
        section=section,
        difficulty=difficulty,
        topic=topic,
        exam_year=exam_year,
        limit=limit,
        randomize=randomize,
        include_answer=False,
    )
    return jsonify({"questions": questions, "count": len(questions)})


@pyq_bp.route("/api/pyqs/check", methods=["POST"])
def check_pyq_answer():
    """Grade a PYQ answer and record it in progress history."""
    return handle_single_question_check("pyq")
