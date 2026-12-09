"""Shared validation and submission helpers for quiz routes."""

from flask import jsonify, request

from database.db import get_db, record_question_attempt
from utils.security import get_or_create_student_id


def handle_single_question_check(expected_category: str):
    """Validate and grade a single practice or PYQ question submission."""
    payload = request.get_json(silent=True) or {}
    question_id = payload.get("question_id")
    selected_option = payload.get("selected_option")
    time_spent = payload.get("time_spent_seconds", 0)

    if not isinstance(question_id, int):
        try:
            question_id = int(question_id)
        except (TypeError, ValueError):
            return jsonify({"error": "Valid question_id is required."}), 400

    if not isinstance(selected_option, str) or selected_option.strip().upper() not in ("A", "B", "C", "D"):
        return jsonify({"error": "selected_option must be A, B, C, or D."}), 400

    conn = get_db()
    row = conn.execute(
        "SELECT id, category FROM questions WHERE id = ?",
        (question_id,),
    ).fetchone()
    if not row:
        return jsonify({"error": "Question not found."}), 404
    if row["category"] != expected_category:
        return jsonify({"error": f"Question does not belong to {expected_category} category."}), 400

    student_id = get_or_create_student_id()
    result = record_question_attempt(
        conn,
        question_id=question_id,
        selected_option=selected_option,
        mode=expected_category,
        time_spent_seconds=time_spent if isinstance(time_spent, int) else 0,
        student_id=student_id,
    )
    return jsonify(result), 200
