"""SQLite repository queries for sessions, questions, choices, and question locks."""

import sqlite3


def question_set_exists(conn: sqlite3.Connection, question_set_id: str) -> bool:
    """Return True if a question set with the given ID exists."""
    row = conn.execute(
        "SELECT 1 FROM question_sets WHERE id = ?",
        (question_set_id,),
    ).fetchone()
    return row is not None


def create_session(conn: sqlite3.Connection, session_id: str, question_set_id: str, title: str, updated_at: str, group_code: str | None = None) -> dict:
    """Insert a new session in LOBBY state and return it as a dict."""
    with conn:
        conn.execute(
            """
            INSERT INTO sessions (id, question_set_id, title, group_code, status, current_question_id, updated_at)
            VALUES (?, ?, ?, ?, 'LOBBY', NULL, ?)
            """,
            (session_id, question_set_id, title, group_code, updated_at),
        )
    row = get_session(conn, session_id)
    assert row is not None
    return row


def get_session(conn: sqlite3.Connection, session_id: str) -> dict | None:
    """Fetch a session row by ID, or None if not found."""
    row = conn.execute(
        """
        SELECT id, question_set_id, title, group_code, status, current_question_id, updated_at
        FROM sessions
        WHERE id = ?
        """,
        (session_id,),
    ).fetchone()
    return dict(row) if row is not None else None


def list_questions_for_set(conn: sqlite3.Connection, question_set_id: str) -> list[dict]:
    """Return the steps of a set (main questions and scene steps) ordered by order_index; follow-ups are excluded."""
    rows = conn.execute(
        """
        SELECT id, question_set_id, order_index, type, text, image_path, scene_url
        FROM questions
        WHERE question_set_id = ? AND parent_question_id IS NULL
        ORDER BY order_index ASC
        """,
        (question_set_id,),
    ).fetchall()
    return [dict(row) for row in rows]


def list_follow_ups(conn: sqlite3.Connection, parent_question_id: str) -> list[dict]:
    """Return follow-up questions of a parent ordered by order_index, each with its trigger choice IDs."""
    rows = conn.execute(
        """
        SELECT id, question_set_id, order_index, type, text, image_path
        FROM questions
        WHERE parent_question_id = ?
        ORDER BY order_index ASC
        """,
        (parent_question_id,),
    ).fetchall()
    follow_ups = []
    for row in rows:
        item = dict(row)
        item["show_if"] = list_trigger_choice_ids(conn, item["id"])
        follow_ups.append(item)
    return follow_ups


def list_trigger_choice_ids(conn: sqlite3.Connection, question_id: str) -> list[str]:
    """Return the parent choice IDs that reveal a follow-up question, in the parent's choice order."""
    rows = conn.execute(
        """
        SELECT t.choice_id
        FROM follow_up_triggers AS t
        JOIN choices AS c ON c.question_id = t.parent_question_id AND c.id = t.choice_id
        WHERE t.question_id = ?
        ORDER BY c.order_index ASC
        """,
        (question_id,),
    ).fetchall()
    return [row["choice_id"] for row in rows]


def list_choices_for_question(conn: sqlite3.Connection, question_id: str) -> list[dict]:
    """Return all choices for a question ordered by order_index ascending."""
    rows = conn.execute(
        """
        SELECT id, order_index, label, image_path
        FROM choices
        WHERE question_id = ?
        ORDER BY order_index ASC
        """,
        (question_id,),
    ).fetchall()
    return [dict(row) for row in rows]


def list_locked_question_ids(conn: sqlite3.Connection, session_id: str) -> list[str]:
    """Return all permanently locked question IDs for a session ordered by lock time."""
    rows = conn.execute(
        """
        SELECT question_id
        FROM session_locked_questions
        WHERE session_id = ?
        ORDER BY locked_at ASC, question_id ASC
        """,
        (session_id,),
    ).fetchall()
    return [row["question_id"] for row in rows]


def update_session_state(conn: sqlite3.Connection, session_id: str, status: str, current_question_id: str | None, updated_at: str) -> None:
    """Update a session's status, current question pointer, and timestamp."""
    with conn:
        conn.execute(
            """
            UPDATE sessions
            SET status = ?, current_question_id = ?, updated_at = ?
            WHERE id = ?
            """,
            (status, current_question_id, updated_at, session_id),
        )


def lock_question(conn: sqlite3.Connection, session_id: str, question_id: str, locked_at: str) -> None:
    """Permanently lock a question in a session (idempotent via INSERT OR IGNORE)."""
    with conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO session_locked_questions (session_id, question_id, locked_at)
            VALUES (?, ?, ?)
            """,
            (session_id, question_id, locked_at),
        )

