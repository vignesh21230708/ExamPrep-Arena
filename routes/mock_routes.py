"""SSC CHSL Tier-I Exam-Pattern Mock Test routes and API endpoints."""

from flask import Blueprint, abort, jsonify, redirect, render_template, request, url_for

from config import MOCK_TEST_PRESETS, SECTIONS
from database.db import (
    create_mock_session,
    evaluate_mock_submission,
    get_db,
    get_mock_session_details,
    get_recent_mock_sessions,
    save_mock_answer_draft,
)
from utils.security import get_or_create_student_id


mock_bp = Blueprint("mock", __name__)


def _compute_section_breakdown(session_data: dict) -> list[dict]:
    """Aggregate mock results per exam section."""
    buckets: dict[str, dict] = {}
    marks_correct = float(session_data["marks_correct"])

    for q in session_data["questions"]:
        sec = q["section"]
        if sec not in buckets:
            buckets[sec] = {
                "section": sec,
                "total": 0,
                "correct": 0,
                "wrong": 0,
                "unattempted": 0,
                "score": 0.0,
                "max_marks": 0.0,
            }
        b = buckets[sec]
        b["total"] += 1
        b["max_marks"] = round(b["total"] * marks_correct, 2)
        if q["selected_option"] is None:
            b["unattempted"] += 1
        elif q["is_correct"]:
            b["correct"] += 1
        else:
            b["wrong"] += 1
        b["score"] = round(b["score"] + float(q["marks_awarded"]), 2)

    ordered = []
    for sec in SECTIONS:
        if sec in buckets:
            b = buckets[sec]
            attempted = b["correct"] + b["wrong"]
            b["accuracy"] = round((b["correct"] / attempted) * 100, 1) if attempted > 0 else 0.0
            ordered.append(b)
    return ordered


@mock_bp.route("/mock")
def mock_lobby():
    """Render the Mock Test lobby with test presets and visitor-scoped history."""
    conn = get_db()
    student_id = get_or_create_student_id()
    history = get_recent_mock_sessions(conn, limit=12, student_id=student_id)
    return render_template(
        "mock_lobby.html",
        presets=MOCK_TEST_PRESETS,
        sections=SECTIONS,
        history=history,
    )


@mock_bp.route("/mock/start", methods=["POST"])
def start_mock():
    """Create a new mock session owned by the current visitor and redirect to runner."""
    test_type = request.form.get("test_type", "mini")
    section_filter = request.form.get("section_filter") or None
    count_raw = request.form.get("question_count")
    question_count = int(count_raw) if count_raw and count_raw.isdigit() else None
    conn = get_db()
    student_id = get_or_create_student_id()
    try:
        session_id = create_mock_session(
            conn,
            test_type=test_type,
            section_filter=section_filter,
            question_count=question_count,
            student_id=student_id,
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    return redirect(url_for("mock.mock_exam", session_id=session_id))


@mock_bp.route("/mock/exam/<int:session_id>")
def mock_exam(session_id: int):
    """Render the live exam-pattern mock test interface for the owning visitor."""
    conn = get_db()
    student_id = get_or_create_student_id()
    session_data = get_mock_session_details(conn, session_id, student_id=student_id)
    if not session_data:
        abort(404)
    if session_data["status"] == "completed":
        return redirect(url_for("mock.mock_result", session_id=session_id))
    return render_template("mock_exam.html", session_data=session_data, sections=SECTIONS)


@mock_bp.route("/api/mock/<int:session_id>/save", methods=["POST"])
def save_mock_draft(session_id: int):
    """Save a student's selected option or review flag during their active mock."""
    payload = request.get_json(silent=True) or {}
    question_id = payload.get("question_id")
    selected_option = payload.get("selected_option")
    marked_for_review = bool(payload.get("marked_for_review", False))

    if not isinstance(question_id, int):
        return jsonify({"error": "question_id must be an integer."}), 400

    conn = get_db()
    student_id = get_or_create_student_id()
    session_row = conn.execute(
        "SELECT status, student_id FROM mock_sessions WHERE id = ?",
        (session_id,),
    ).fetchone()
    if not session_row or session_row["student_id"] != student_id:
        return jsonify({"error": "Mock session not found."}), 404
    if session_row["status"] == "completed":
        return jsonify({"error": "Mock test has already been submitted."}), 409

    try:
        save_mock_answer_draft(
            conn,
            session_id=session_id,
            question_id=question_id,
            selected_option=selected_option,
            marked_for_review=marked_for_review,
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify({"saved": True})


@mock_bp.route("/api/mock/<int:session_id>/submit", methods=["POST"])
def submit_mock(session_id: int):
    """Grade the mock test for the owning visitor, rejecting duplicate submissions."""
    payload = request.get_json(silent=True) or {}
    answers = payload.get("answers") or {}
    marked_ids = payload.get("marked_ids") or []
    time_taken = payload.get("time_taken_seconds", 0)

    if not isinstance(answers, dict):
        return jsonify({"error": "answers must be an object mapping question_id to option."}), 400

    conn = get_db()
    student_id = get_or_create_student_id()
    session_row = conn.execute(
        "SELECT status, student_id FROM mock_sessions WHERE id = ?",
        (session_id,),
    ).fetchone()
    if not session_row or session_row["student_id"] != student_id:
        return jsonify({"error": f"Mock session {session_id} not found."}), 404
    if session_row["status"] == "completed":
        return jsonify({
            "error": "Mock test has already been submitted.",
            "redirect_url": url_for("mock.mock_result", session_id=session_id),
        }), 409

    try:
        result = evaluate_mock_submission(
            conn,
            session_id=session_id,
            submitted_answers=answers,
            marked_ids=[int(x) for x in marked_ids if str(x).isdigit()],
            time_taken_seconds=int(time_taken) if str(time_taken).isdigit() else 0,
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 404

    return jsonify({
        "redirect_url": url_for("mock.mock_result", session_id=session_id),
        "score": result["score"],
        "max_marks": result["max_marks"],
    })


@mock_bp.route("/mock/result/<int:session_id>")
def mock_result(session_id: int):
    """Render the detailed scorecard and solution review for the owning visitor."""
    conn = get_db()
    student_id = get_or_create_student_id()
    session_data = get_mock_session_details(conn, session_id, student_id=student_id)
    if not session_data:
        abort(404)
    if session_data["status"] != "completed":
        return redirect(url_for("mock.mock_exam", session_id=session_id))

    section_breakdown = _compute_section_breakdown(session_data)
    return render_template(
        "mock_result.html",
        session_data=session_data,
        section_breakdown=section_breakdown,
    )
