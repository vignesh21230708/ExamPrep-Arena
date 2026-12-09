"""SQLite database management, schema initialization, and query helpers."""

import hmac
import os
import secrets
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Any, Optional
from flask import current_app, g

from config import CATEGORIES, DIFFICULTIES, MOCK_QUESTION_COUNTS, MOCK_TEST_PRESETS, SECTIONS


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS questions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    question_code TEXT UNIQUE NOT NULL,
    category TEXT NOT NULL CHECK(category IN ('original', 'pyq', 'mock')),
    section TEXT NOT NULL CHECK(section IN (
        'General Intelligence',
        'General Awareness',
        'Quantitative Aptitude',
        'English Language'
    )),
    topic TEXT NOT NULL,
    difficulty TEXT NOT NULL CHECK(difficulty IN ('Beginner', 'Intermediate', 'Advanced')),
    question_text TEXT NOT NULL,
    option_a TEXT NOT NULL,
    option_b TEXT NOT NULL,
    option_c TEXT NOT NULL,
    option_d TEXT NOT NULL,
    correct_option TEXT NOT NULL CHECK(correct_option IN ('A', 'B', 'C', 'D')),
    explanation TEXT NOT NULL,
    exam_year INTEGER,
    exam_tier TEXT,
    exam_shift TEXT,
    source TEXT NOT NULL,
    is_verified_pyq INTEGER NOT NULL DEFAULT 0 CHECK(is_verified_pyq IN (0, 1)),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_questions_category ON questions(category);
CREATE INDEX IF NOT EXISTS idx_questions_section ON questions(section);
CREATE INDEX IF NOT EXISTS idx_questions_year ON questions(exam_year);

CREATE TABLE IF NOT EXISTS app_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS admin_sessions (
    token TEXT PRIMARY KEY,
    username TEXT NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 1 CHECK(is_active IN (0, 1)),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    revoked_at TEXT
);

CREATE TABLE IF NOT EXISTS question_attempts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id TEXT NOT NULL DEFAULT 'default',
    question_id INTEGER NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
    mode TEXT NOT NULL CHECK(mode IN ('original', 'pyq', 'mock')),
    selected_option TEXT CHECK(selected_option IN ('A', 'B', 'C', 'D')),
    is_correct INTEGER NOT NULL CHECK(is_correct IN (0, 1)),
    time_spent_seconds INTEGER NOT NULL DEFAULT 0,
    attempted_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_attempts_question ON question_attempts(question_id);
CREATE INDEX IF NOT EXISTS idx_attempts_mode ON question_attempts(mode);
CREATE INDEX IF NOT EXISTS idx_attempts_date ON question_attempts(attempted_at);

CREATE TABLE IF NOT EXISTS mock_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id TEXT NOT NULL DEFAULT 'default',
    title TEXT NOT NULL,
    test_type TEXT NOT NULL CHECK(test_type IN ('full', 'mini', 'sectional')),
    section_filter TEXT,
    total_questions INTEGER NOT NULL,
    duration_minutes INTEGER NOT NULL,
    marks_correct REAL NOT NULL DEFAULT 2.0,
    marks_negative REAL NOT NULL DEFAULT 0.5,
    max_marks REAL NOT NULL,
    status TEXT NOT NULL DEFAULT 'in_progress' CHECK(status IN ('in_progress', 'completed')),
    correct_count INTEGER NOT NULL DEFAULT 0,
    wrong_count INTEGER NOT NULL DEFAULT 0,
    unattempted_count INTEGER NOT NULL DEFAULT 0,
    score REAL NOT NULL DEFAULT 0.0,
    accuracy REAL NOT NULL DEFAULT 0.0,
    time_taken_seconds INTEGER NOT NULL DEFAULT 0,
    started_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    completed_at TEXT
);

CREATE TABLE IF NOT EXISTS mock_answers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER NOT NULL REFERENCES mock_sessions(id) ON DELETE CASCADE,
    question_id INTEGER NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
    question_order INTEGER NOT NULL,
    selected_option TEXT CHECK(selected_option IN ('A', 'B', 'C', 'D')),
    marked_for_review INTEGER NOT NULL DEFAULT 0 CHECK(marked_for_review IN (0, 1)),
    is_correct INTEGER CHECK(is_correct IN (0, 1)),
    marks_awarded REAL NOT NULL DEFAULT 0.0,
    UNIQUE(session_id, question_id)
);

CREATE INDEX IF NOT EXISTS idx_mock_answers_session ON mock_answers(session_id);
"""


def get_connection(db_path: str) -> sqlite3.Connection:
    """Create a configured SQLite connection with WAL mode, 15s timeout, and foreign keys."""
    parent_dir = os.path.dirname(db_path)
    if parent_dir:
        os.makedirs(parent_dir, exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA busy_timeout = 15000;")
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def get_db() -> sqlite3.Connection:
    """Get request-scoped SQLite connection."""
    if "db" not in g:
        g.db = get_connection(current_app.config["DATABASE_PATH"])
    return g.db


def close_db(exception: Optional[BaseException] = None) -> None:
    """Close request-scoped SQLite connection on app context teardown."""
    db = g.pop("db", None)
    if db is not None:
        db.close()


def _ensure_column(conn: sqlite3.Connection, table: str, column: str, definition: str) -> None:
    """Add a column to an existing table if it does not yet exist."""
    cols = {row["name"] for row in conn.execute(f"PRAGMA table_info({table});").fetchall()}
    if column not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition};")


def init_db(db_path: Optional[str] = None) -> None:
    """Initialize SQLite schema and apply non-destructive column migrations."""
    target_path = db_path or current_app.config["DATABASE_PATH"]
    conn = get_connection(target_path)
    try:
        conn.executescript(SCHEMA_SQL)
        _ensure_column(conn, "question_attempts", "student_id", "TEXT NOT NULL DEFAULT 'legacy'")
        _ensure_column(conn, "mock_sessions", "student_id", "TEXT NOT NULL DEFAULT 'legacy'")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_attempts_student ON question_attempts(student_id);")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_mock_sessions_student ON mock_sessions(student_id);")
        conn.commit()
    finally:
        conn.close()


def _row_to_question(row: sqlite3.Row, include_answer: bool = True) -> dict[str, Any]:
    """Convert a database question row to a serializable dictionary."""
    item = {
        "id": row["id"],
        "question_code": row["question_code"],
        "category": row["category"],
        "section": row["section"],
        "topic": row["topic"],
        "difficulty": row["difficulty"],
        "question_text": row["question_text"],
        "options": {
            "A": row["option_a"],
            "B": row["option_b"],
            "C": row["option_c"],
            "D": row["option_d"],
        },
        "exam_year": row["exam_year"],
        "exam_tier": row["exam_tier"],
        "exam_shift": row["exam_shift"],
        "source": row["source"],
        "is_verified_pyq": bool(row["is_verified_pyq"]),
    }
    if include_answer:
        item["correct_option"] = row["correct_option"]
        item["explanation"] = row["explanation"]
    return item


def get_questions(
    conn: sqlite3.Connection,
    category: str,
    section: Optional[str] = None,
    difficulty: Optional[str] = None,
    topic: Optional[str] = None,
    exam_year: Optional[int] = None,
    limit: Optional[int] = None,
    randomize: bool = False,
    include_answer: bool = True,
) -> list[dict[str, Any]]:
    """Query questions with strict category isolation and optional filters."""
    clauses = ["category = ?"]
    params: list[Any] = [category]

    if section:
        clauses.append("section = ?")
        params.append(section)
    if difficulty:
        clauses.append("difficulty = ?")
        params.append(difficulty)
    if topic:
        clauses.append("topic = ?")
        params.append(topic)
    if exam_year is not None:
        clauses.append("exam_year = ?")
        params.append(exam_year)

    order_clause = "ORDER BY RANDOM()" if randomize else "ORDER BY id ASC"
    limit_clause = "LIMIT ?" if limit is not None else ""
    if limit is not None:
        params.append(limit)

    sql = f"SELECT * FROM questions WHERE {' AND '.join(clauses)} {order_clause} {limit_clause}"
    rows = conn.execute(sql, params).fetchall()
    return [_row_to_question(row, include_answer=include_answer) for row in rows]


def get_filter_metadata(conn: sqlite3.Connection, category: str) -> dict[str, Any]:
    """Return distinct topics, years, shifts, and question counts for a category."""
    topics_rows = conn.execute(
        "SELECT DISTINCT section, topic FROM questions WHERE category = ? ORDER BY section, topic",
        (category,),
    ).fetchall()
    years_rows = conn.execute(
        "SELECT DISTINCT exam_year FROM questions WHERE category = ? AND exam_year IS NOT NULL ORDER BY exam_year DESC",
        (category,),
    ).fetchall()
    count_row = conn.execute(
        "SELECT COUNT(*) AS total FROM questions WHERE category = ?",
        (category,),
    ).fetchone()

    topics_by_section: dict[str, list[str]] = {sec: [] for sec in SECTIONS}
    all_topics: list[str] = []
    for row in topics_rows:
        topics_by_section.setdefault(row["section"], []).append(row["topic"])
        if row["topic"] not in all_topics:
            all_topics.append(row["topic"])

    return {
        "total": count_row["total"] if count_row else 0,
        "sections": SECTIONS,
        "difficulties": DIFFICULTIES,
        "topics": sorted(all_topics),
        "topics_by_section": topics_by_section,
        "years": [r["exam_year"] for r in years_rows],
    }


def record_question_attempt(
    conn: sqlite3.Connection,
    question_id: int,
    selected_option: str,
    mode: str,
    time_spent_seconds: int = 0,
    student_id: str = "default",
) -> dict[str, Any]:
    """Evaluate a single MCQ submission and persist it in question_attempts."""
    row = conn.execute(
        "SELECT id, category, correct_option, explanation FROM questions WHERE id = ?",
        (question_id,),
    ).fetchone()
    if not row:
        raise ValueError(f"Question {question_id} not found.")

    normalized_opt = selected_option.strip().upper()
    if normalized_opt not in ("A", "B", "C", "D"):
        raise ValueError("Selected option must be one of A, B, C, D.")

    is_correct = 1 if normalized_opt == row["correct_option"] else 0
    conn.execute(
        """
        INSERT INTO question_attempts (student_id, question_id, mode, selected_option, is_correct, time_spent_seconds)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (student_id, question_id, mode, normalized_opt, is_correct, max(0, int(time_spent_seconds))),
    )
    conn.commit()
    return {
        "question_id": question_id,
        "selected_option": normalized_opt,
        "correct_option": row["correct_option"],
        "is_correct": bool(is_correct),
        "explanation": row["explanation"],
    }


def create_mock_session(
    conn: sqlite3.Connection,
    test_type: str,
    section_filter: Optional[str] = None,
    question_count: Optional[int] = None,
    student_id: str = "default",
) -> int:
    """Create a new exam-pattern mock session from the dedicated mock question pool."""
    if test_type not in MOCK_TEST_PRESETS and test_type != "mixed":
        raise ValueError(f"Unsupported mock test type: {test_type}")

    if test_type == "mixed":
        target_count = int(question_count or 25)
        if target_count not in MOCK_QUESTION_COUNTS:
            raise ValueError("Question count must be 10, 25, 50, or 100.")
        duration_minutes = MOCK_QUESTION_COUNTS[target_count]
        marks_correct = 2.0
        marks_negative = 0.5
        db_test_type = "full" if target_count == 100 else "mini"
        title = f"SSC CHSL Tier-I {target_count}-Question Mock Test"
    else:
        preset = MOCK_TEST_PRESETS[test_type]
        marks_correct = float(preset["marks_correct"])
        marks_negative = float(preset["marks_negative"])
        if test_type == "sectional":
            target_count = int(question_count or preset["total_questions"])
            if target_count not in (10, 25):
                raise ValueError("Sectional mock tests support 10 or 25 questions.")
            duration_minutes = MOCK_QUESTION_COUNTS[target_count]
            db_test_type = "sectional"
        else:
            target_count = int(preset["total_questions"])
            duration_minutes = int(preset["duration_minutes"])
            db_test_type = "full" if test_type == "full" else "mini"
        title = preset["title"]

    selected_questions: list[sqlite3.Row] = []
    seen_ids: set[int] = set()

    if test_type == "sectional":
        if not section_filter or section_filter not in SECTIONS:
            raise ValueError("Valid section is required for a sectional mock test.")
        selected_questions = conn.execute(
            """
            SELECT * FROM questions
            WHERE category = 'mock' AND section = ?
            ORDER BY RANDOM()
            LIMIT ?
            """,
            (section_filter, target_count),
        ).fetchall()
        title = f"{MOCK_TEST_PRESETS['sectional']['title']} ({target_count} Qs) — {section_filter}"
    else:
        base, rem = divmod(target_count, len(SECTIONS))
        for idx, sec in enumerate(SECTIONS):
            take = base + (1 if idx < rem else 0)
            if take <= 0:
                continue
            sec_rows = conn.execute(
                """
                SELECT * FROM questions
                WHERE category = 'mock' AND section = ?
                ORDER BY RANDOM()
                LIMIT ?
                """,
                (sec, take),
            ).fetchall()
            for r in sec_rows:
                if r["id"] not in seen_ids:
                    seen_ids.add(r["id"])
                    selected_questions.append(r)

    if len(selected_questions) < target_count:
        raise ValueError(
            f"Insufficient mock questions available (needed {target_count}, found {len(selected_questions)})."
        )

    selected_questions = selected_questions[:target_count]
    total_q = len(selected_questions)
    max_marks = round(total_q * marks_correct, 2)

    cur = conn.execute(
        """
        INSERT INTO mock_sessions (
            student_id, title, test_type, section_filter, total_questions,
            duration_minutes, marks_correct, marks_negative, max_marks,
            unattempted_count
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            student_id,
            title,
            db_test_type,
            section_filter,
            total_q,
            duration_minutes,
            marks_correct,
            marks_negative,
            max_marks,
            total_q,
        ),
    )
    session_id = cur.lastrowid

    for idx, q_row in enumerate(selected_questions, start=1):
        conn.execute(
            """
            INSERT INTO mock_answers (session_id, question_id, question_order)
            VALUES (?, ?, ?)
            """,
            (session_id, q_row["id"], idx),
        )

    conn.commit()
    return int(session_id)


def get_mock_session_details(
    conn: sqlite3.Connection,
    session_id: int,
    student_id: Optional[str] = None,
) -> Optional[dict[str, Any]]:
    """Fetch mock session metadata and ordered questions/answers, scoped by student_id when provided."""
    session_row = conn.execute(
        "SELECT * FROM mock_sessions WHERE id = ?",
        (session_id,),
    ).fetchone()
    if not session_row:
        return None
    if student_id is not None and session_row["student_id"] != student_id:
        return None

    answer_rows = conn.execute(
        """
        SELECT
            ma.question_order,
            ma.selected_option,
            ma.marked_for_review,
            ma.is_correct,
            ma.marks_awarded,
            q.*
        FROM mock_answers ma
        JOIN questions q ON q.id = ma.question_id
        WHERE ma.session_id = ?
        ORDER BY ma.question_order ASC
        """,
        (session_id,),
    ).fetchall()

    is_completed = session_row["status"] == "completed"
    questions = []
    for row in answer_rows:
        q_dict = _row_to_question(row, include_answer=is_completed)
        q_dict["question_order"] = row["question_order"]
        q_dict["selected_option"] = row["selected_option"]
        q_dict["marked_for_review"] = bool(row["marked_for_review"])
        q_dict["is_correct"] = None if row["is_correct"] is None else bool(row["is_correct"])
        q_dict["marks_awarded"] = row["marks_awarded"]
        questions.append(q_dict)

    session_dict = dict(session_row)
    session_dict["questions"] = questions
    return session_dict


def save_mock_answer_draft(
    conn: sqlite3.Connection,
    session_id: int,
    question_id: int,
    selected_option: Optional[str],
    marked_for_review: bool = False,
) -> None:
    """Persist an in-progress answer or review flag for a mock session."""
    opt = selected_option.strip().upper() if selected_option else None
    if opt is not None and opt not in ("A", "B", "C", "D"):
        raise ValueError("Invalid option selected.")

    conn.execute(
        """
        UPDATE mock_answers
        SET selected_option = ?, marked_for_review = ?
        WHERE session_id = ? AND question_id = ?
        """,
        (opt, 1 if marked_for_review else 0, session_id, question_id),
    )
    conn.commit()


def evaluate_mock_submission(
    conn: sqlite3.Connection,
    session_id: int,
    submitted_answers: dict[str, str],
    marked_ids: Optional[list[int]] = None,
    time_taken_seconds: int = 0,
) -> dict[str, Any]:
    """Score a mock test using official SSC CHSL marking (+2.0 / -0.50 / 0) and store results."""
    session_row = conn.execute(
        "SELECT * FROM mock_sessions WHERE id = ?",
        (session_id,),
    ).fetchone()
    if not session_row:
        raise ValueError(f"Mock session {session_id} not found.")

    if session_row["status"] == "completed":
        existing = get_mock_session_details(conn, session_id)
        return existing  # Idempotent if already submitted

    marks_correct = float(session_row["marks_correct"])
    marks_negative = float(session_row["marks_negative"])
    marked_set = set(marked_ids or [])

    answer_rows = conn.execute(
        """
        SELECT ma.id AS answer_id, ma.question_id, q.correct_option
        FROM mock_answers ma
        JOIN questions q ON q.id = ma.question_id
        WHERE ma.session_id = ?
        ORDER BY ma.question_order ASC
        """,
        (session_id,),
    ).fetchall()

    correct_count = 0
    wrong_count = 0
    unattempted_count = 0
    total_score = 0.0

    for row in answer_rows:
        q_id = row["question_id"]
        raw_choice = submitted_answers.get(str(q_id))
        choice = raw_choice.strip().upper() if isinstance(raw_choice, str) and raw_choice.strip() else None
        if choice not in ("A", "B", "C", "D"):
            choice = None

        is_marked = 1 if q_id in marked_set else 0

        if choice is None:
            unattempted_count += 1
            is_correct = None
            marks_awarded = 0.0
        elif choice == row["correct_option"]:
            correct_count += 1
            is_correct = 1
            marks_awarded = marks_correct
            total_score += marks_correct
            conn.execute(
                """
                INSERT INTO question_attempts (student_id, question_id, mode, selected_option, is_correct, time_spent_seconds)
                VALUES (?, ?, 'mock', ?, 1, 0)
                """,
                (session_row["student_id"], q_id, choice),
            )
        else:
            wrong_count += 1
            is_correct = 0
            marks_awarded = -marks_negative
            total_score -= marks_negative
            conn.execute(
                """
                INSERT INTO question_attempts (student_id, question_id, mode, selected_option, is_correct, time_spent_seconds)
                VALUES (?, ?, 'mock', ?, 0, 0)
                """,
                (session_row["student_id"], q_id, choice),
            )

        conn.execute(
            """
            UPDATE mock_answers
            SET selected_option = ?, marked_for_review = ?, is_correct = ?, marks_awarded = ?
            WHERE id = ?
            """,
            (choice, is_marked, is_correct, round(marks_awarded, 2), row["answer_id"]),
        )

    attempted = correct_count + wrong_count
    accuracy = round((correct_count / attempted) * 100, 1) if attempted > 0 else 0.0
    total_score = round(total_score, 2)
    completed_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")

    conn.execute(
        """
        UPDATE mock_sessions
        SET status = 'completed',
            correct_count = ?,
            wrong_count = ?,
            unattempted_count = ?,
            score = ?,
            accuracy = ?,
            time_taken_seconds = ?,
            completed_at = ?
        WHERE id = ?
        """,
        (
            correct_count,
            wrong_count,
            unattempted_count,
            total_score,
            accuracy,
            max(0, int(time_taken_seconds)),
            completed_at,
            session_id,
        ),
    )
    conn.commit()
    result = get_mock_session_details(conn, session_id)
    assert result is not None
    return result


def get_recent_mock_sessions(
    conn: sqlite3.Connection,
    limit: int = 10,
    student_id: str = "default",
) -> list[dict[str, Any]]:
    """Return completed mock sessions for a specific student ordered newest first."""
    rows = conn.execute(
        """
        SELECT * FROM mock_sessions
        WHERE status = 'completed' AND student_id = ?
        ORDER BY id DESC
        LIMIT ?
        """,
        (student_id, limit),
    ).fetchall()
    return [dict(r) for r in rows]


def get_progress_summary(conn: sqlite3.Connection, student_id: str = "default") -> dict[str, Any]:
    """Compute comprehensive student progress metrics isolated by student_id."""
    overall_row = conn.execute(
        """
        SELECT
            COUNT(*) AS total_attempts,
            COALESCE(SUM(is_correct), 0) AS total_correct,
            COUNT(DISTINCT DATE(attempted_at)) AS active_days
        FROM question_attempts
        WHERE student_id = ?
        """,
        (student_id,),
    ).fetchone()

    total_attempts = overall_row["total_attempts"] if overall_row else 0
    total_correct = overall_row["total_correct"] if overall_row else 0
    overall_accuracy = round((total_correct / total_attempts) * 100, 1) if total_attempts > 0 else 0.0

    # Section-wise performance
    section_rows = conn.execute(
        """
        SELECT
            q.section,
            COUNT(qa.id) AS attempts,
            COALESCE(SUM(qa.is_correct), 0) AS correct
        FROM question_attempts qa
        JOIN questions q ON q.id = qa.question_id
        WHERE qa.student_id = ?
        GROUP BY q.section
        """,
        (student_id,),
    ).fetchall()
    sec_map = {r["section"]: r for r in section_rows}
    section_stats = []
    for sec in SECTIONS:
        r = sec_map.get(sec)
        attempts = r["attempts"] if r else 0
        correct = r["correct"] if r else 0
        acc = round((correct / attempts) * 100, 1) if attempts > 0 else 0.0
        section_stats.append({
            "section": sec,
            "attempts": attempts,
            "correct": correct,
            "accuracy": acc,
        })

    # Category / Mode breakdown
    mode_rows = conn.execute(
        """
        SELECT
            mode,
            COUNT(*) AS attempts,
            COALESCE(SUM(is_correct), 0) AS correct
        FROM question_attempts
        WHERE student_id = ?
        GROUP BY mode
        """,
        (student_id,),
    ).fetchall()
    mode_map = {r["mode"]: r for r in mode_rows}
    mode_labels = {
        "original": "Original Practice",
        "pyq": "SSC CHSL PYQs",
        "mock": "Mock Tests",
    }
    mode_stats = []
    for key, label in mode_labels.items():
        r = mode_map.get(key)
        attempts = r["attempts"] if r else 0
        correct = r["correct"] if r else 0
        mode_stats.append({
            "mode": key,
            "label": label,
            "attempts": attempts,
            "correct": correct,
            "accuracy": round((correct / attempts) * 100, 1) if attempts > 0 else 0.0,
        })

    # Difficulty breakdown
    diff_rows = conn.execute(
        """
        SELECT
            q.difficulty,
            COUNT(qa.id) AS attempts,
            COALESCE(SUM(qa.is_correct), 0) AS correct
        FROM question_attempts qa
        JOIN questions q ON q.id = qa.question_id
        WHERE qa.student_id = ?
        GROUP BY q.difficulty
        """,
        (student_id,),
    ).fetchall()
    diff_map = {r["difficulty"]: r for r in diff_rows}
    difficulty_stats = []
    for diff in DIFFICULTIES:
        r = diff_map.get(diff)
        attempts = r["attempts"] if r else 0
        correct = r["correct"] if r else 0
        difficulty_stats.append({
            "difficulty": diff,
            "attempts": attempts,
            "correct": correct,
            "accuracy": round((correct / attempts) * 100, 1) if attempts > 0 else 0.0,
        })

    # Weak topics
    topic_rows = conn.execute(
        """
        SELECT
            q.section,
            q.topic,
            COUNT(qa.id) AS attempts,
            COALESCE(SUM(qa.is_correct), 0) AS correct,
            ROUND((CAST(SUM(qa.is_correct) AS REAL) / COUNT(qa.id)) * 100, 1) AS accuracy
        FROM question_attempts qa
        JOIN questions q ON q.id = qa.question_id
        WHERE qa.student_id = ?
        GROUP BY q.section, q.topic
        HAVING COUNT(qa.id) >= 1
        ORDER BY accuracy ASC, attempts DESC
        LIMIT 6
        """,
        (student_id,),
    ).fetchall()
    weak_topics = [dict(r) for r in topic_rows]

    # Mock test summary & trend
    mock_rows = conn.execute(
        """
        SELECT id, title, test_type, total_questions, score, max_marks, accuracy,
               correct_count, wrong_count, unattempted_count, time_taken_seconds, completed_at
        FROM mock_sessions
        WHERE status = 'completed' AND student_id = ?
        ORDER BY id ASC
        """,
        (student_id,),
    ).fetchall()
    mock_history = [dict(r) for r in mock_rows]
    mocks_completed = len(mock_history)
    best_mock_pct = 0.0
    avg_mock_pct = 0.0
    if mocks_completed > 0:
        pcts = [
            round((m["score"] / m["max_marks"]) * 100, 1) if m["max_marks"] > 0 else 0.0
            for m in mock_history
        ]
        best_mock_pct = max(pcts)
        avg_mock_pct = round(sum(pcts) / len(pcts), 1)

    # Recent attempts
    recent_rows = conn.execute(
        """
        SELECT
            qa.id,
            qa.mode,
            qa.selected_option,
            qa.is_correct,
            qa.attempted_at,
            q.section,
            q.topic,
            q.difficulty,
            q.question_text
        FROM question_attempts qa
        JOIN questions q ON q.id = qa.question_id
        WHERE qa.student_id = ?
        ORDER BY qa.id DESC
        LIMIT 12
        """,
        (student_id,),
    ).fetchall()
    recent_attempts = [dict(r) for r in recent_rows]

    # Bank coverage stats (shared catalog)
    bank_rows = conn.execute(
        """
        SELECT category, COUNT(*) AS count
        FROM questions
        GROUP BY category
        """
    ).fetchall()
    bank_counts = {r["category"]: r["count"] for r in bank_rows}

    return {
        "overall": {
            "total_attempts": total_attempts,
            "total_correct": total_correct,
            "overall_accuracy": overall_accuracy,
            "active_days": overall_row["active_days"] if overall_row else 0,
            "mocks_completed": mocks_completed,
            "best_mock_pct": best_mock_pct,
            "avg_mock_pct": avg_mock_pct,
        },
        "bank_counts": {
            "original": bank_counts.get("original", 0),
            "pyq": bank_counts.get("pyq", 0),
            "mock": bank_counts.get("mock", 0),
        },
        "section_stats": section_stats,
        "mode_stats": mode_stats,
        "difficulty_stats": difficulty_stats,
        "weak_topics": weak_topics,
        "mock_trend": mock_history,
        "recent_attempts": recent_attempts,
    }


def reset_student_progress(conn: sqlite3.Connection, student_id: str = "default") -> None:
    """Clear recorded attempts and mock sessions ONLY for the given student_id."""
    conn.execute(
        "DELETE FROM mock_answers WHERE session_id IN (SELECT id FROM mock_sessions WHERE student_id = ?);",
        (student_id,),
    )
    conn.execute("DELETE FROM mock_sessions WHERE student_id = ?;", (student_id,))
    conn.execute("DELETE FROM question_attempts WHERE student_id = ?;", (student_id,))
    conn.commit()


def search_questions_admin(
    conn: sqlite3.Connection,
    category: Optional[str] = None,
    section: Optional[str] = None,
    difficulty: Optional[str] = None,
    exam_year: Optional[int] = None,
    search: Optional[str] = None,
) -> list[dict[str, Any]]:
    """Query questions for the protected admin management view."""
    clauses = ["1=1"]
    params: list[Any] = []

    if category and category in CATEGORIES:
        clauses.append("category = ?")
        params.append(category)
    if section and section in SECTIONS:
        clauses.append("section = ?")
        params.append(section)
    if difficulty and difficulty in DIFFICULTIES:
        clauses.append("difficulty = ?")
        params.append(difficulty)
    if exam_year is not None:
        clauses.append("exam_year = ?")
        params.append(exam_year)
    if search:
        like_term = f"%{search.strip()}%"
        clauses.append("(question_text LIKE ? OR topic LIKE ? OR question_code LIKE ? OR source LIKE ?)")
        params.extend([like_term, like_term, like_term, like_term])

    sql = f"SELECT * FROM questions WHERE {' AND '.join(clauses)} ORDER BY id DESC"
    rows = conn.execute(sql, params).fetchall()
    return [_row_to_question(row, include_answer=True) for row in rows]


def get_question_by_id(conn: sqlite3.Connection, question_id: int) -> Optional[dict[str, Any]]:
    """Fetch a single question with answer and metadata by primary key."""
    row = conn.execute("SELECT * FROM questions WHERE id = ?", (question_id,)).fetchone()
    return _row_to_question(row, include_answer=True) if row else None


def validate_question_data(raw: dict[str, Any]) -> dict[str, Any]:
    """Validate and normalize admin question form/JSON payload."""
    category = str(raw.get("category", "")).strip()
    section = str(raw.get("section", "")).strip()
    difficulty = str(raw.get("difficulty", "")).strip()
    topic = str(raw.get("topic", "")).strip()
    question_text = str(raw.get("question_text", "")).strip()
    option_a = str(raw.get("option_a", "")).strip()
    option_b = str(raw.get("option_b", "")).strip()
    option_c = str(raw.get("option_c", "")).strip()
    option_d = str(raw.get("option_d", "")).strip()
    correct_option = str(raw.get("correct_option", "")).strip().upper()
    explanation = str(raw.get("explanation", "")).strip()
    source = str(raw.get("source", "")).strip()
    question_code = str(raw.get("question_code", "")).strip()

    if category not in CATEGORIES:
        raise ValueError("Category must be original, pyq, or mock.")
    if section not in SECTIONS:
        raise ValueError("Invalid exam section.")
    if difficulty not in DIFFICULTIES:
        raise ValueError("Difficulty must be Beginner, Intermediate, or Advanced.")
    if not topic or not question_text or not explanation or not source:
        raise ValueError("Topic, question text, explanation, and source are required.")
    if not all([option_a, option_b, option_c, option_d]):
        raise ValueError("All four options (A, B, C, D) are required.")
    if correct_option not in ("A", "B", "C", "D"):
        raise ValueError("Correct option must be A, B, C, or D.")

    exam_year = None
    exam_tier = None
    exam_shift = None
    is_verified_pyq = 0

    if category == "pyq":
        year_raw = str(raw.get("exam_year", "")).strip()
        if not year_raw.isdigit() or not (1995 <= int(year_raw) <= 2035):
            raise ValueError("PYQ entries require a valid examination year.")
        exam_year = int(year_raw)
        exam_tier = str(raw.get("exam_tier", "")).strip() or "Tier-I"
        exam_shift = str(raw.get("exam_shift", "")).strip()
        if not exam_shift:
            raise ValueError("PYQ entries require shift or archive status information.")
        verified_raw = raw.get("is_verified_pyq")
        is_verified_pyq = 1 if str(verified_raw).lower() in ("1", "true", "on", "yes") else 0
    else:
        if str(raw.get("is_verified_pyq", "")).lower() in ("1", "true", "on", "yes"):
            raise ValueError("Only PYQ category questions can be marked as verified PYQs.")

    if not question_code:
        prefix = {"original": "ORIG", "pyq": "PYQ", "mock": "MOCK"}[category]
        question_code = f"{prefix}-ADM-{uuid.uuid4().hex[:8].upper()}"

    return {
        "question_code": question_code,
        "category": category,
        "section": section,
        "topic": topic,
        "difficulty": difficulty,
        "question_text": question_text,
        "option_a": option_a,
        "option_b": option_b,
        "option_c": option_c,
        "option_d": option_d,
        "correct_option": correct_option,
        "explanation": explanation,
        "exam_year": exam_year,
        "exam_tier": exam_tier,
        "exam_shift": exam_shift,
        "source": source,
        "is_verified_pyq": is_verified_pyq,
    }


def create_question_record(conn: sqlite3.Connection, raw: dict[str, Any]) -> int:
    """Validate and insert a new question via admin management."""
    cleaned = validate_question_data(raw)
    cur = conn.execute(
        """
        INSERT INTO questions (
            question_code, category, section, topic, difficulty,
            question_text, option_a, option_b, option_c, option_d,
            correct_option, explanation, exam_year, exam_tier, exam_shift,
            source, is_verified_pyq
        )
        VALUES (
            :question_code, :category, :section, :topic, :difficulty,
            :question_text, :option_a, :option_b, :option_c, :option_d,
            :correct_option, :explanation, :exam_year, :exam_tier, :exam_shift,
            :source, :is_verified_pyq
        )
        """,
        cleaned,
    )
    conn.commit()
    return int(cur.lastrowid)


def update_question_record(conn: sqlite3.Connection, question_id: int, raw: dict[str, Any]) -> bool:
    """Validate and update an existing question by ID."""
    existing = conn.execute("SELECT id, question_code FROM questions WHERE id = ?", (question_id,)).fetchone()
    if not existing:
        return False

    payload = dict(raw)
    if not str(payload.get("question_code", "")).strip():
        payload["question_code"] = existing["question_code"]
    cleaned = validate_question_data(payload)
    cleaned["id"] = question_id

    conn.execute(
        """
        UPDATE questions SET
            question_code = :question_code,
            category = :category,
            section = :section,
            topic = :topic,
            difficulty = :difficulty,
            question_text = :question_text,
            option_a = :option_a,
            option_b = :option_b,
            option_c = :option_c,
            option_d = :option_d,
            correct_option = :correct_option,
            explanation = :explanation,
            exam_year = :exam_year,
            exam_tier = :exam_tier,
            exam_shift = :exam_shift,
            source = :source,
            is_verified_pyq = :is_verified_pyq
        WHERE id = :id
        """,
        cleaned,
    )
    conn.commit()
    return True


def delete_question_record(conn: sqlite3.Connection, question_id: int) -> bool:
    """Delete a question record by ID."""
    cur = conn.execute("DELETE FROM questions WHERE id = ?", (question_id,))
    conn.commit()
    return cur.rowcount > 0


def create_admin_session(conn: sqlite3.Connection, username: str) -> str:
    """Create and persist a new active server-side admin session token."""
    token = secrets.token_urlsafe(32)
    conn.execute(
        """
        INSERT INTO admin_sessions (token, username, is_active)
        VALUES (?, ?, 1)
        """,
        (token, username.strip()),
    )
    conn.commit()
    return token


def is_admin_session_active(conn: sqlite3.Connection, token: Optional[str], username: str) -> bool:
    """Return True if the given admin session token exists, is active, and matches username."""
    if not token or not isinstance(token, str):
        return False
    row = conn.execute(
        "SELECT username, is_active FROM admin_sessions WHERE token = ?",
        (token,),
    ).fetchone()
    if not row or row["is_active"] != 1:
        return False
    return hmac.compare_digest(str(row["username"]), str(username).strip())


def revoke_admin_session(conn: sqlite3.Connection, token: Optional[str]) -> None:
    """Invalidate a server-side admin session token."""
    if not token or not isinstance(token, str):
        return
    conn.execute(
        """
        UPDATE admin_sessions
        SET is_active = 0,
            revoked_at = CURRENT_TIMESTAMP
        WHERE token = ?
        """,
        (token,),
    )
    conn.commit()

