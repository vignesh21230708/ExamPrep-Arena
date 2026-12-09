"""Database schema, seeding, QA 14-topic coverage, and question category isolation tests."""

import os
import tempfile
import unittest

from config import DIFFICULTIES, SECTIONS
from database.db import get_connection, get_questions
from database.seed import seed_database


REQUIRED_QA_TOPICS = [
    "Prime Numbers",
    "Divisibility Rules",
    "Odd and Even",
    "BODMAS",
    "Unit Digit",
    "Square Root and Cube Root",
    "Dice",
    "Percentage",
    "Ratio and Proportion",
    "Average",
    "Profit and Loss",
    "Time and Work",
    "Speed, Time and Distance",
    "Simple and Compound Interest",
]


class TestDatabaseAndSeeding(unittest.TestCase):
    """Verify SQLite schema, idempotent seeding, topic coverage, and category integrity."""

    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp_dir.name, "test_examprep.db")

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_idempotent_seeding_counts(self):
        counts_first = seed_database(self.db_path)
        counts_second = seed_database(self.db_path)

        self.assertEqual(counts_first, counts_second)
        self.assertEqual(counts_first["original"], 264)
        self.assertEqual(counts_first["pyq"], 32)
        self.assertEqual(counts_first["mock"], 100)

    def test_category_separation_and_metadata_integrity(self):
        seed_database(self.db_path)
        conn = get_connection(self.db_path)
        try:
            originals = get_questions(conn, category="original")
            pyqs = get_questions(conn, category="pyq")
            mocks = get_questions(conn, category="mock")

            # Original questions must never carry PYQ exam metadata
            for q in originals:
                self.assertIsNone(q["exam_year"])
                self.assertIsNone(q["exam_tier"])
                self.assertFalse(q["is_verified_pyq"])
                self.assertIn(q["correct_option"], ("A", "B", "C", "D"))

            # Seeded PYQ items are explicitly marked as independently rewritten
            self.assertEqual(len(pyqs), 32)
            for q in pyqs:
                self.assertIsNotNone(q["exam_year"])
                self.assertEqual(q["exam_tier"], "Tier-I")
                self.assertTrue(bool(q["exam_shift"]))
                self.assertIn("Rewritten", q["source"])
                self.assertFalse(q["is_verified_pyq"])
                self.assertIn(q["correct_option"], ("A", "B", "C", "D"))

            # Mock bank must provide 25 questions for each of the 4 Tier-I sections
            self.assertEqual(len(mocks), 100)
            for sec in SECTIONS:
                sec_mocks = get_questions(conn, category="mock", section=sec)
                self.assertEqual(len(sec_mocks), 25, f"Expected 25 mock Qs for {sec}")
        finally:
            conn.close()

    def test_all_14_qa_topics_have_at_least_10_original_questions_and_all_difficulties(self):
        seed_database(self.db_path)
        conn = get_connection(self.db_path)
        try:
            qa_originals = get_questions(conn, category="original", section="Quantitative Aptitude")
            self.assertGreaterEqual(len(qa_originals), 140)

            for topic in REQUIRED_QA_TOPICS:
                topic_qs = get_questions(
                    conn,
                    category="original",
                    section="Quantitative Aptitude",
                    topic=topic,
                )
                self.assertGreaterEqual(
                    len(topic_qs),
                    10,
                    f"Expected at least 10 original QA questions for {topic}, got {len(topic_qs)}",
                )
                diffs_present = {q["difficulty"] for q in topic_qs}
                for diff in DIFFICULTIES:
                    self.assertIn(
                        diff,
                        diffs_present,
                        f"Missing difficulty {diff} in QA topic {topic}",
                    )

            # Verify all four sections have balanced original practice coverage and all 3 difficulties
            for sec in SECTIONS:
                sec_qs = get_questions(conn, category="original", section=sec)
                self.assertGreaterEqual(len(sec_qs), 40, f"Expected >= 40 original Qs in {sec}")
                self.assertEqual({q["difficulty"] for q in sec_qs}, set(DIFFICULTIES))
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
