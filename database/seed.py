"""Database seeder for Original Practice, SSC CHSL PYQs, and Mock Test banks."""

from typing import Optional
from flask import current_app

from data.mock_questions import MOCK_QUESTIONS
from data.original_questions import ORIGINAL_QUESTIONS
from data.pyq_questions import PYQ_QUESTIONS
from database.db import get_connection, init_db


ALL_QUESTION_BANKS = ORIGINAL_QUESTIONS + PYQ_QUESTIONS + MOCK_QUESTIONS

UPSERT_SQL = """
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
ON CONFLICT(question_code) DO UPDATE SET
    category = excluded.category,
    section = excluded.section,
    topic = excluded.topic,
    difficulty = excluded.difficulty,
    question_text = excluded.question_text,
    option_a = excluded.option_a,
    option_b = excluded.option_b,
    option_c = excluded.option_c,
    option_d = excluded.option_d,
    correct_option = excluded.correct_option,
    explanation = excluded.explanation,
    exam_year = excluded.exam_year,
    exam_tier = excluded.exam_tier,
    exam_shift = excluded.exam_shift,
    source = excluded.source,
    is_verified_pyq = excluded.is_verified_pyq;
"""


def _category_counts(conn) -> dict[str, int]:
    rows = conn.execute(
        "SELECT category, COUNT(*) AS count FROM questions GROUP BY category"
    ).fetchall()
    return {row["category"]: row["count"] for row in rows}


def seed_database(db_path: Optional[str] = None) -> dict[str, int]:
    """Explicitly upsert all question banks into the database and mark initial seed complete."""
    target_path = db_path or current_app.config["DATABASE_PATH"]
    init_db(target_path)
    conn = get_connection(target_path)
    try:
        conn.executemany(UPSERT_SQL, ALL_QUESTION_BANKS)
        conn.execute(
            """
            INSERT INTO app_meta (key, value) VALUES ('initial_seed_done', '1')
            ON CONFLICT(key) DO UPDATE SET value = '1'
            """
        )
        conn.commit()
        return _category_counts(conn)
    finally:
        conn.close()


def seed_if_needed(db_path: Optional[str] = None) -> dict[str, int]:
    """Seed only on a fresh unseeded database so admin edits and deletions persist across restarts."""
    target_path = db_path or current_app.config["DATABASE_PATH"]
    init_db(target_path)
    conn = get_connection(target_path)
    try:
        meta = conn.execute(
            "SELECT value FROM app_meta WHERE key = 'initial_seed_done'"
        ).fetchone()
        if meta and meta["value"] == "1":
            return _category_counts(conn)

        has_questions = conn.execute("SELECT 1 FROM questions LIMIT 1").fetchone()
        if has_questions:
            conn.execute(
                """
                INSERT INTO app_meta (key, value) VALUES ('initial_seed_done', '1')
                ON CONFLICT(key) DO UPDATE SET value = '1'
                """
            )
            conn.commit()
            return _category_counts(conn)
    finally:
        conn.close()

    return seed_database(target_path)


if __name__ == "__main__":
    from config import Config

    counts = seed_database(Config.DATABASE_PATH)
    print(f"Reseeded {Config.DATABASE_PATH}: {counts}")
