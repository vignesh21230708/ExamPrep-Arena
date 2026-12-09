"""Main dashboard and overview routes."""

from flask import Blueprint, render_template

from config import MOCK_TEST_PRESETS, SECTIONS
from database.db import get_db, get_progress_summary
from utils.security import get_or_create_student_id


main_bp = Blueprint("main", __name__)


@main_bp.route("/")
def index():
    """Render the ExamPrep Arena home dashboard."""
    conn = get_db()
    student_id = get_or_create_student_id()
    summary = get_progress_summary(conn, student_id=student_id)
    return render_template(
        "index.html",
        summary=summary,
        sections=SECTIONS,
        mock_presets=MOCK_TEST_PRESETS,
    )
