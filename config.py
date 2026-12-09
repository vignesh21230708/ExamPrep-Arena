"""Configuration settings and SSC CHSL Tier-I exam constants for ExamPrep Arena."""

import os
import secrets
from werkzeug.security import generate_password_hash


BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DEFAULT_DB_PATH = os.path.join(BASE_DIR, "database", "examprep_arena.db")


SECTIONS = [
    "General Intelligence",
    "General Awareness",
    "Quantitative Aptitude",
    "English Language",
]

DIFFICULTIES = ["Beginner", "Intermediate", "Advanced"]

CATEGORIES = ["original", "pyq", "mock"]

MOCK_QUESTION_COUNTS = {
    10: 6,
    25: 15,
    50: 30,
    100: 60,
}

MOCK_TEST_PRESETS = {
    "q10": {
        "title": "SSC CHSL Tier-I 10-Question Quick Drill",
        "test_type": "q10",
        "total_questions": 10,
        "duration_minutes": 6,
        "marks_correct": 2.0,
        "marks_negative": 0.5,
        "description": "Fast 6-minute mixed drill: 10 questions distributed across all 4 Tier-I sections (+2.0 / -0.50).",
    },
    "q25": {
        "title": "SSC CHSL Tier-I 25-Question Mixed Mock",
        "test_type": "q25",
        "total_questions": 25,
        "duration_minutes": 15,
        "marks_correct": 2.0,
        "marks_negative": 0.5,
        "description": "15-minute mixed mock: 25 questions distributed across all 4 Tier-I sections (+2.0 / -0.50).",
    },
    "q50": {
        "title": "SSC CHSL Tier-I 50-Question Half Mock",
        "test_type": "q50",
        "total_questions": 50,
        "duration_minutes": 30,
        "marks_correct": 2.0,
        "marks_negative": 0.5,
        "description": "30-minute half-length mock: 50 questions distributed across all 4 Tier-I sections (+2.0 / -0.50).",
    },
    "full": {
        "title": "SSC CHSL Tier-I Full-Length Mock Test",
        "test_type": "full",
        "questions_per_section": 25,
        "total_questions": 100,
        "duration_minutes": 60,
        "marks_correct": 2.0,
        "marks_negative": 0.5,
        "description": "Official SSC CHSL Tier-I pattern: 100 questions across 4 sections, 60 minutes, +2.0 / -0.50 marking.",
    },
    "mini": {
        "title": "SSC CHSL Tier-I Quick Sprint Mock (20 Qs)",
        "test_type": "mini",
        "questions_per_section": 5,
        "total_questions": 20,
        "duration_minutes": 12,
        "marks_correct": 2.0,
        "marks_negative": 0.5,
        "description": "Balanced 12-minute sprint: 5 questions from each of the 4 Tier-I sections (+2.0 / -0.50).",
    },
    "sectional": {
        "title": "SSC CHSL Tier-I Sectional Mock",
        "test_type": "sectional",
        "questions_per_section": 25,
        "total_questions": 25,
        "duration_minutes": 15,
        "marks_correct": 2.0,
        "marks_negative": 0.5,
        "description": "Single-section timed test (10 or 25 questions) with official +2.0 / -0.50 marking.",
    },
}


def _resolve_admin_password_hash() -> str:
    """Resolve admin password hash strictly from environment variables."""
    explicit_hash = os.environ.get("EXAMPREP_ADMIN_PASSWORD_HASH", "").strip()
    if explicit_hash:
        return explicit_hash
    raw_password = os.environ.get("EXAMPREP_ADMIN_PASSWORD", "")
    if raw_password:
        return generate_password_hash(raw_password)
    return ""


class Config:
    """Base Flask configuration without hardcoded secret fallbacks."""

    SECRET_KEY = os.environ.get("EXAMPREP_SECRET_KEY") or secrets.token_hex(32)
    DATABASE_PATH = os.environ.get("EXAMPREP_DB_PATH", DEFAULT_DB_PATH)
    DEBUG = os.environ.get("EXAMPREP_DEBUG", "false").lower() == "true"
    TESTING = False
    CSRF_ENABLED = True
    TRUSTED_PROXY_COUNT = max(0, int(os.environ.get("EXAMPREP_PROXY_COUNT", "1")))
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    ADMIN_USERNAME = os.environ.get("EXAMPREP_ADMIN_USERNAME", "").strip()
    ADMIN_PASSWORD_HASH = _resolve_admin_password_hash()


class ProductionConfig(Config):
    """Production configuration requiring explicit environment SECRET_KEY."""

    DEBUG = False
    SESSION_COOKIE_SECURE = os.environ.get("EXAMPREP_COOKIE_SECURE", "true").lower() == "true"

    @classmethod
    def validate(cls) -> None:
        if not os.environ.get("EXAMPREP_SECRET_KEY"):
            raise RuntimeError("EXAMPREP_SECRET_KEY environment variable must be set in production.")


class TestConfig(Config):
    """Testing Flask configuration."""

    TESTING = True
    DEBUG = False
    CSRF_ENABLED = True
