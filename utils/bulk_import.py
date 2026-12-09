"""Safe JSON and CSV bulk question parsing, schema validation, and batch import helpers."""

import csv
import io
import json
import sqlite3
from typing import Any

from database.db import validate_question_data


SUPPORTED_IMPORT_FIELDS = [
    "question_code",
    "category",
    "section",
    "topic",
    "difficulty",
    "question_text",
    "option_a",
    "option_b",
    "option_c",
    "option_d",
    "correct_option",
    "explanation",
    "exam_year",
    "exam_tier",
    "exam_shift",
    "source",
    "is_verified_pyq",
]

SUPPORTED_IMPORT_FIELD_SET = set(SUPPORTED_IMPORT_FIELDS)


def build_blank_json_template() -> str:
    """Return a formatted blank JSON import template using only schema-supported fields."""
    template = {
        "questions": [
            {
                "question_code": "",
                "category": "pyq",
                "section": "",
                "topic": "",
                "difficulty": "",
                "question_text": "",
                "option_a": "",
                "option_b": "",
                "option_c": "",
                "option_d": "",
                "correct_option": "",
                "explanation": "",
                "exam_year": 2024,
                "exam_tier": "Tier-I",
                "exam_shift": "Shift 1 (1 July 2024) — Memory-Based",
                "source": "",
                "is_verified_pyq": 0,
            }
        ]
    }
    return json.dumps(template, indent=2) + "\n"


def build_blank_csv_template() -> str:
    """Return a blank CSV import template using only schema-supported columns."""
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(SUPPORTED_IMPORT_FIELDS)
    writer.writerow([
        "",
        "pyq",
        "",
        "",
        "",
        "",
        "",
        "",
        "",
        "",
        "",
        "",
        "2024",
        "Tier-I",
        "Shift 1 (1 July 2024) — Memory-Based",
        "",
        "0",
    ])
    return buf.getvalue()


def parse_import_payload(filename: str, raw_bytes: bytes) -> list[dict[str, Any]]:
    """Parse an uploaded JSON or CSV question file into a list of raw row dictionaries."""
    if not raw_bytes:
        raise ValueError("Uploaded file is empty.")

    try:
        text = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("File must be UTF-8 encoded.") from exc

    lower_name = (filename or "").lower().strip()
    if lower_name.endswith(".json"):
        return _parse_json_rows(text)
    if lower_name.endswith(".csv"):
        return _parse_csv_rows(text)
    raise ValueError("Unsupported file type. Please upload a .json or .csv file.")


def _parse_json_rows(text: str) -> list[dict[str, Any]]:
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON syntax: {exc.msg} (line {exc.lineno}).") from exc

    if isinstance(parsed, dict):
        if "questions" not in parsed or not isinstance(parsed["questions"], list):
            raise ValueError("JSON object must contain a 'questions' list.")
        extra_top = set(parsed.keys()) - {"questions"}
        if extra_top:
            raise ValueError(
                f"Unsupported top-level JSON key(s): {', '.join(sorted(extra_top))}. "
                "Use only {\"questions\": [...]} or a JSON array."
            )
        rows = parsed["questions"]
    elif isinstance(parsed, list):
        rows = parsed
    else:
        raise ValueError("JSON root must be an array of question objects or {\"questions\": [...]}.")

    if not rows:
        raise ValueError("The uploaded JSON contains zero questions.")
    return rows


def _parse_csv_rows(text: str) -> list[dict[str, Any]]:
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise ValueError("CSV file is missing a header row.")

    cleaned_fields = [f.strip() for f in reader.fieldnames if f is not None]
    if None in reader.fieldnames or any(f == "" for f in cleaned_fields):
        raise ValueError("CSV header contains empty column names.")

    unsupported_cols = sorted(set(cleaned_fields) - SUPPORTED_IMPORT_FIELD_SET)
    if unsupported_cols:
        raise ValueError(
            f"Unsupported CSV column(s): {', '.join(unsupported_cols)}. "
            "Use only schema-supported columns from the downloadable template."
        )

    rows: list[dict[str, Any]] = []
    for raw_row in reader:
        if None in raw_row:
            raise ValueError("CSV row contains extra columns beyond the header.")
        normalized = {k.strip(): (v if v is not None else "") for k, v in raw_row.items()}
        if any(str(val).strip() for val in normalized.values()):
            rows.append(normalized)

    if not rows:
        raise ValueError("The uploaded CSV contains zero data rows.")
    return rows


def preview_bulk_import(conn: sqlite3.Connection, rows: list[Any]) -> dict[str, Any]:
    """Validate rows without writing to the database, reporting row-level errors and duplicates."""
    existing_codes = {
        r["question_code"]: True
        for r in conn.execute("SELECT question_code FROM questions").fetchall()
    }
    seen_in_file: dict[str, int] = {}

    preview_rows: list[dict[str, Any]] = []
    valid_records: list[dict[str, Any]] = []
    error_count = 0

    for idx, raw in enumerate(rows, start=1):
        row_errors: list[str] = []
        row_notes: list[str] = []

        if not isinstance(raw, dict):
            error_count += 1
            preview_rows.append({
                "row_num": idx,
                "question_code": "",
                "category": "",
                "section": "",
                "topic": "",
                "correct_option": "",
                "source": "",
                "is_verified_pyq": 0,
                "valid": False,
                "errors": ["Each question entry must be a JSON/CSV object."],
                "notes": [],
            })
            continue

        unsupported = sorted(set(raw.keys()) - SUPPORTED_IMPORT_FIELD_SET)
        if unsupported:
            row_errors.append(
                f"Unsupported field(s): {', '.join(unsupported)}. "
                "Store date in exam_shift and URL in source."
            )

        raw_code = str(raw.get("question_code", "") or "").strip()
        if raw_code:
            if raw_code in seen_in_file:
                row_errors.append(
                    f"Duplicate question_code '{raw_code}' (first appeared at row {seen_in_file[raw_code]})."
                )
            else:
                seen_in_file[raw_code] = idx
            if raw_code in existing_codes:
                row_errors.append(f"Duplicate question_code '{raw_code}' already exists in database.")

        # Enforce unverified default (is_verified_pyq = 0) on all bulk-imported rows
        sanitized = {k: raw.get(k, "") for k in SUPPORTED_IMPORT_FIELDS}
        requested_verified = str(raw.get("is_verified_pyq", "")).strip().lower()
        if requested_verified in ("1", "true", "on", "yes"):
            row_notes.append("Forced is_verified_pyq = 0 (bulk imports remain unverified until confirmed).")
        sanitized["is_verified_pyq"] = 0

        cleaned = None
        if not row_errors:
            try:
                cleaned = validate_question_data(sanitized)
            except ValueError as exc:
                row_errors.append(str(exc))

        is_valid = len(row_errors) == 0 and cleaned is not None
        if is_valid:
            valid_records.append(cleaned)
        else:
            error_count += 1

        preview_rows.append({
            "row_num": idx,
            "question_code": (cleaned["question_code"] if cleaned else raw_code) or "(auto)",
            "category": str(raw.get("category", "") or "").strip(),
            "section": str(raw.get("section", "") or "").strip(),
            "topic": str(raw.get("topic", "") or "").strip(),
            "correct_option": str(raw.get("correct_option", "") or "").strip().upper(),
            "source": str(raw.get("source", "") or "").strip(),
            "is_verified_pyq": 0,
            "valid": is_valid,
            "errors": row_errors,
            "notes": row_notes,
        })

    return {
        "total_rows": len(rows),
        "valid_count": len(valid_records),
        "error_count": error_count,
        "can_confirm": len(valid_records) > 0 and error_count == 0,
        "preview_rows": preview_rows,
        "valid_records": valid_records,
    }


def commit_bulk_import(conn: sqlite3.Connection, records: list[dict[str, Any]]) -> int:
    """Insert validated bulk-import records atomically after explicit admin confirmation."""
    if not records:
        raise ValueError("No validated questions to import.")

    codes = [r["question_code"] for r in records]
    if len(codes) != len(set(codes)):
        raise ValueError("Duplicate question codes found in import batch.")

    placeholders = ",".join("?" for _ in codes)
    existing = conn.execute(
        f"SELECT question_code FROM questions WHERE question_code IN ({placeholders})",
        codes,
    ).fetchall()
    if existing:
        dup_list = ", ".join(r["question_code"] for r in existing)
        raise ValueError(f"Duplicate question_code(s) already exist in database: {dup_list}")

    insert_sql = """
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
        :source, 0
    )
    """
    safe_records = [{**rec, "is_verified_pyq": 0} for rec in records]
    conn.executemany(insert_sql, safe_records)
    conn.commit()
    return len(safe_records)
