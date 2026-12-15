import logging
from pathlib import Path
import sqlite3

import pytest

from app.database.db import init_db, resolve_image_url


@pytest.fixture
def db_conn(tmp_path: Path):
    """Create a fresh initialized SQLite database via app.db for each test."""
    conn = init_db(tmp_path / "test.db")
    yield conn
    conn.close()


# =============================================================================
# กลุ่ม 1: Schema และ Connection (app/db.py + schema.sql)
# =============================================================================


def test_init_db_creates_all_tables_and_pragmas(db_conn: sqlite3.Connection):
    rows = db_conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%';"
    ).fetchall()
    tables = {row[0] for row in rows}

    expected_tables = {
        "question_sets",
        "questions",
        "choices",
        "follow_up_triggers",
        "sessions",
        "session_locked_questions",
        "participants",
        "responses",
        "discussion_notes",
        "response_choices",
    }
    assert tables == expected_tables

    journal_mode = db_conn.execute("PRAGMA journal_mode;").fetchone()[0]
    assert journal_mode.lower() == "wal"

    foreign_keys = db_conn.execute("PRAGMA foreign_keys;").fetchone()[0]
    assert foreign_keys == 1


def test_init_db_is_idempotent(tmp_path: Path):
    db_file = tmp_path / "test.db"

    conn1 = init_db(db_file)
    conn1.execute(
        "INSERT INTO question_sets (id, name, created_at) VALUES (?, ?, ?);",
        ("set1", "Demo Set", "2026-12-19T00:00:00Z"),
    )
    conn1.commit()
    conn1.close()

    conn2 = init_db(db_file)
    row = conn2.execute(
        "SELECT id, name FROM question_sets WHERE id = ?;",
        ("set1",),
    ).fetchone()
    conn2.close()

    assert row == ("set1", "Demo Set")


def test_foreign_keys_enforced(db_conn: sqlite3.Connection):
    with pytest.raises(sqlite3.IntegrityError):
        db_conn.execute(
            "INSERT INTO choices (question_id, id, order_index, label) VALUES (?, ?, ?, ?);",
            ("ghost_q", "c1", 1, "Option A"),
        )

    with pytest.raises(sqlite3.IntegrityError):
        db_conn.execute(
            """
            INSERT INTO responses (session_id, participant_id, question_id, answer_text, updated_at)
            VALUES (?, ?, ?, ?, ?);
            """,
            ("ghost_s", "ghost_p", "ghost_q", "hello", "2026-12-19T00:00:00Z"),
        )


# =============================================================================
# กลุ่ม 2: Schema Constraints (type, order_index, age, response upsert)
# =============================================================================


def test_invalid_question_type_rejected_by_schema(db_conn: sqlite3.Connection):
    db_conn.execute(
        "INSERT INTO question_sets (id, name, created_at) VALUES (?, ?, ?);",
        ("s1", "Set 1", "2026-12-19T00:00:00Z"),
    )

    with pytest.raises(sqlite3.IntegrityError):
        db_conn.execute(
            """
            INSERT INTO questions (id, question_set_id, order_index, type, text)
            VALUES (?, ?, ?, ?, ?);
            """,
            ("q_bad", "s1", 1, "rating", "Invalid type"),
        )


def test_order_index_unique_per_set_in_schema(db_conn: sqlite3.Connection):
    db_conn.execute(
        "INSERT INTO question_sets (id, name, created_at) VALUES (?, ?, ?);",
        ("s1", "Set 1", "2026-12-19T00:00:00Z"),
    )
    db_conn.execute(
        "INSERT INTO question_sets (id, name, created_at) VALUES (?, ?, ?);",
        ("s2", "Set 2", "2026-12-19T00:00:00Z"),
    )
    db_conn.execute(
        """
        INSERT INTO questions (id, question_set_id, order_index, type, text)
        VALUES (?, ?, ?, ?, ?);
        """,
        ("s1_q1", "s1", 1, "free_text", "Q1 in S1"),
    )

    with pytest.raises(sqlite3.IntegrityError):
        db_conn.execute(
            """
            INSERT INTO questions (id, question_set_id, order_index, type, text)
            VALUES (?, ?, ?, ?, ?);
            """,
            ("s1_q1_dup", "s1", 1, "free_text", "Duplicate order in S1"),
        )

    # คนละ question_set_id ใช้ order_index = 1 ซ้ำได้
    db_conn.execute(
        """
        INSERT INTO questions (id, question_set_id, order_index, type, text)
        VALUES (?, ?, ?, ?, ?);
        """,
        ("s2_q1", "s2", 1, "free_text", "Q1 in S2"),
    )
    count = db_conn.execute(
        "SELECT COUNT(*) FROM questions WHERE question_set_id = ?;", ("s2",)
    ).fetchone()[0]
    assert count == 1


@pytest.mark.parametrize("valid_age", [1, 25, 119])
def test_participant_age_bounds_valid(db_conn: sqlite3.Connection, valid_age: int):
    db_conn.execute(
        "INSERT INTO question_sets (id, name, created_at) VALUES (?, ?, ?);",
        ("s1", "Set 1", "2026-12-19T00:00:00Z"),
    )
    db_conn.execute(
        """
        INSERT INTO sessions (id, question_set_id, title, status, current_question_id, updated_at)
        VALUES (?, ?, ?, ?, ?, ?);
        """,
        ("sess1", "s1", "Workshop", "LOBBY", None, "2026-12-19T00:00:00Z"),
    )
    db_conn.execute(
        "INSERT INTO participants (id, session_id, age, created_at) VALUES (?, ?, ?, ?);",
        (f"p_{valid_age}", "sess1", valid_age, "2026-12-19T00:00:00Z"),
    )
    db_conn.commit()

    saved_age = db_conn.execute(
        "SELECT age FROM participants WHERE id = ?;", (f"p_{valid_age}",)
    ).fetchone()[0]
    assert saved_age == valid_age


@pytest.mark.parametrize("invalid_age", [-1, 0, 120, 200])
def test_participant_age_bounds_invalid(db_conn: sqlite3.Connection, invalid_age: int):
    db_conn.execute(
        "INSERT INTO question_sets (id, name, created_at) VALUES (?, ?, ?);",
        ("s1", "Set 1", "2026-12-19T00:00:00Z"),
    )
    db_conn.execute(
        """
        INSERT INTO sessions (id, question_set_id, title, status, current_question_id, updated_at)
        VALUES (?, ?, ?, ?, ?, ?);
        """,
        ("sess1", "s1", "Workshop", "LOBBY", None, "2026-12-19T00:00:00Z"),
    )

    with pytest.raises(sqlite3.IntegrityError):
        db_conn.execute(
            "INSERT INTO participants (id, session_id, age, created_at) VALUES (?, ?, ?, ?);",
            (f"p_{invalid_age}", "sess1", invalid_age, "2026-12-19T00:00:00Z"),
        )


def test_response_upsert_updates_existing_row(db_conn: sqlite3.Connection):
    db_conn.execute(
        "INSERT INTO question_sets (id, name, created_at) VALUES (?, ?, ?);",
        ("s1", "Set 1", "2026-12-19T00:00:00Z"),
    )
    db_conn.execute(
        """
        INSERT INTO questions (id, question_set_id, order_index, type, text)
        VALUES (?, ?, ?, ?, ?);
        """,
        ("q1", "s1", 1, "free_text", "Q1"),
    )
    db_conn.execute(
        """
        INSERT INTO sessions (id, question_set_id, title, status, current_question_id, updated_at)
        VALUES (?, ?, ?, ?, ?, ?);
        """,
        ("sess1", "s1", "Workshop", "IN_PROGRESS", "q1", "2026-12-19T00:00:00Z"),
    )
    db_conn.execute(
        "INSERT INTO participants (id, session_id, age, created_at) VALUES (?, ?, ?, ?);",
        ("p1", "sess1", 20, "2026-12-19T00:00:00Z"),
    )

    upsert_sql = """
        INSERT INTO responses (session_id, participant_id, question_id, answer_text, updated_at)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(session_id, participant_id, question_id)
        DO UPDATE SET
            answer_text = excluded.answer_text,
            updated_at = excluded.updated_at;
    """
    db_conn.execute(upsert_sql, ("sess1", "p1", "q1", "first", "2026-12-19T00:01:00Z"))
    db_conn.execute(upsert_sql, ("sess1", "p1", "q1", "edited", "2026-12-19T00:02:00Z"))
    db_conn.commit()

    rows = db_conn.execute(
        "SELECT answer_text FROM responses WHERE session_id = ? AND participant_id = ? AND question_id = ?;",
        ("sess1", "p1", "q1"),
    ).fetchall()
    assert len(rows) == 1
    assert rows[0][0] == "edited"


# =============================================================================
# กลุ่ม 3: Image Graceful Fallback (app/db.py)
# =============================================================================


def test_image_graceful_fallback_logs_warning(tmp_path: Path, caplog):
    static_dir = tmp_path / "static"
    images_dir = static_dir / "images"
    images_dir.mkdir(parents=True)

    existing_img = images_dir / "q1.jpg"
    existing_img.write_bytes(b"fake-jpg-bytes")

    # 1. กรณีมีไฟล์จริง -> คืน /static/<path>
    assert resolve_image_url("images/q1.jpg", static_dir, context_id="q1") == "/static/images/q1.jpg"

    # 2. กรณีไม่มีรูป (None) -> คืน None โดยไม่ต้อง log warning
    caplog.clear()
    with caplog.at_level(logging.WARNING):
        assert resolve_image_url(None, static_dir, context_id="q1") is None
    assert len(caplog.records) == 0

    # 3. กรณีไฟล์หายบน disk -> คืน None พร้อม log WARNING ระบุ context และ path
    caplog.clear()
    with caplog.at_level(logging.WARNING):
        result = resolve_image_url("images/missing.jpg", static_dir, context_id="q2")
    assert result is None
    assert any(
        record.levelno == logging.WARNING
        and "q2" in record.message
        and "images/missing.jpg" in record.message
        for record in caplog.records
    )