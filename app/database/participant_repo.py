"""SQLite repository queries for participants and participant responses."""

import sqlite3


def create_participant(conn: sqlite3.Connection, participant_id: str, session_id: str, age: int, created_at: str, nickname: str | None = None, avatar: str | None = None) -> dict:
    """Insert a new anonymous participant into a session and return the row."""
    with conn:
        conn.execute(
            """
            INSERT INTO participants (id, session_id, age, created_at, nickname, avatar)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (participant_id, session_id, age, created_at, nickname, avatar),
        )
    row = get_participant_in_session(conn, session_id, participant_id)
    assert row is not None
    return row


def get_participant_in_session(conn: sqlite3.Connection, session_id: str, participant_id: str) -> dict | None:
    """Fetch a participant only if they belong to the specified session."""
    row = conn.execute(
        """
        SELECT id, session_id, age, created_at, nickname, avatar
        FROM participants
        WHERE id = ? AND session_id = ?
        """,
        (participant_id, session_id),
    ).fetchone()
    return dict(row) if row is not None else None


def set_avatar(conn: sqlite3.Connection, session_id: str, participant_id: str, avatar: str) -> None:
    with conn:
        conn.execute("UPDATE participants SET avatar = ? WHERE id = ? AND session_id = ?", (avatar, participant_id, session_id))


def get_routine_choice_id(conn: sqlite3.Connection, session_id: str, participant_id: str) -> str | None:
    """The participant's answer to the daily-routine question (id ending in _q1_routine), which sets their agent type.
    An answer with several choices (from when it was multi-select) gives its first."""
    row = conn.execute(
        r"""
        SELECT rc.choice_id
        FROM responses AS r
        JOIN response_choices AS rc ON rc.response_id = r.id
        JOIN choices AS c ON c.question_id = rc.question_id AND c.id = rc.choice_id
        WHERE r.session_id = ? AND r.participant_id = ? AND r.question_id LIKE '%\_q1\_routine' ESCAPE '\'
        ORDER BY c.order_index
        LIMIT 1
        """,
        (session_id, participant_id),
    ).fetchone()
    return row[0] if row is not None else None


def get_question(conn: sqlite3.Connection, question_id: str) -> dict | None:
    """Fetch a question row by ID, or None if not found."""
    row = conn.execute(
        """
        SELECT id, question_set_id, order_index, type, text, image_path, parent_question_id, compare_with_question_id
        FROM questions
        WHERE id = ?
        """,
        (question_id,),
    ).fetchone()
    return dict(row) if row is not None else None


def is_question_locked(conn: sqlite3.Connection, session_id: str, question_id: str) -> bool:
    """Return True if the question is permanently locked in the session."""
    row = conn.execute(
        """
        SELECT 1
        FROM session_locked_questions
        WHERE session_id = ? AND question_id = ?
        """,
        (session_id, question_id),
    ).fetchone()
    return row is not None


def get_response(conn: sqlite3.Connection, session_id: str, participant_id: str, question_id: str) -> dict | None:
    """Fetch a participant's saved response and ordered choice IDs for a question."""
    row = conn.execute(
        """
        SELECT id, question_id, answer_text, updated_at
        FROM responses
        WHERE session_id = ? AND participant_id = ? AND question_id = ?
        """,
        (session_id, participant_id, question_id),
    ).fetchone()
    if row is None:
        return None

    choice_rows = conn.execute(
        """
        SELECT rc.choice_id
        FROM response_choices AS rc
        JOIN choices AS c
          ON c.question_id = rc.question_id AND c.id = rc.choice_id
        WHERE rc.response_id = ?
        ORDER BY c.order_index ASC
        """,
        (row["id"],),
    ).fetchall()

    return {
        "question_id": row["question_id"],
        "choice_ids": [choice_row["choice_id"] for choice_row in choice_rows],
        "answer_text": row["answer_text"],
        "updated_at": row["updated_at"],
    }


def _delete_responses(conn: sqlite3.Connection, session_id: str, participant_id: str, question_ids: list[str]) -> None:
    for question_id in question_ids:
        conn.execute(
            "DELETE FROM responses WHERE session_id = ? AND participant_id = ? AND question_id = ?",
            (session_id, participant_id, question_id),
        )


def upsert_response(conn: sqlite3.Connection, session_id: str, participant_id: str, question_id: str, answer_text: str | None, choice_ids: list[str], updated_at: str, stale_question_ids: list[str] | None = None) -> dict:
    """Atomically insert or overwrite a participant's response and selected choices.

    stale_question_ids: the participant's follow-up answers that the new answer no longer reveals,
    deleted in the same transaction so counts never include them.
    """
    with conn:
        _delete_responses(conn, session_id, participant_id, stale_question_ids or [])
        before = get_response(conn, session_id, participant_id, question_id)
        changed = before is not None and (
            set(before["choice_ids"]) != set(choice_ids) or (before["answer_text"] or None) != (answer_text or None)
        )
        # created_at and first_choice_id are set on the first answer only; edit_count counts real changes.
        conn.execute(
            """
            INSERT INTO responses (session_id, participant_id, question_id, answer_text, updated_at, created_at, first_choice_id)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(session_id, participant_id, question_id)
            DO UPDATE SET
                answer_text = excluded.answer_text,
                updated_at = excluded.updated_at,
                edit_count = edit_count + ?
            """,
            (session_id, participant_id, question_id, answer_text, updated_at, updated_at,
             choice_ids[0] if choice_ids else None, 1 if changed else 0),
        )
        response_row = conn.execute(
            """
            SELECT id
            FROM responses
            WHERE session_id = ? AND participant_id = ? AND question_id = ?
            """,
            (session_id, participant_id, question_id),
        ).fetchone()
        assert response_row is not None
        response_id = response_row["id"]

        conn.execute("DELETE FROM response_choices WHERE response_id = ?", (response_id,))
        for choice_id in choice_ids:
            conn.execute(
                """
                INSERT INTO response_choices (response_id, question_id, choice_id)
                VALUES (?, ?, ?)
                """,
                (response_id, question_id, choice_id),
            )

    saved = get_response(conn, session_id, participant_id, question_id)
    assert saved is not None
    return saved


def delete_response(conn: sqlite3.Connection, session_id: str, participant_id: str, question_id: str, stale_question_ids: list[str] | None = None) -> None:
    """Delete a participant's response (cascading to response_choices), plus any stale follow-up answers."""
    with conn:
        _delete_responses(conn, session_id, participant_id, stale_question_ids or [])
        conn.execute(
            """
            DELETE FROM responses
            WHERE session_id = ? AND participant_id = ? AND question_id = ?
            """,
            (session_id, participant_id, question_id),
        )
