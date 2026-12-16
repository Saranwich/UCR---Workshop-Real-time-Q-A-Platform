"""SQLite aggregation queries for real-time workshop statistics."""

import sqlite3


def count_participants(conn: sqlite3.Connection, session_id: str) -> int:
    """Return total registered participants in a session."""
    row = conn.execute(
        "SELECT COUNT(*) AS cnt FROM participants WHERE session_id = ?",
        (session_id,),
    ).fetchone()
    return int(row["cnt"])


def count_responses_for_question(conn: sqlite3.Connection, session_id: str, question_id: str) -> int:
    """Return number of participants who have an active response for a question."""
    row = conn.execute(
        """
        SELECT COUNT(*) AS cnt
        FROM responses
        WHERE session_id = ? AND question_id = ?
        """,
        (session_id, question_id),
    ).fetchone()
    return int(row["cnt"])


def list_responder_ids(conn: sqlite3.Connection, session_id: str, question_id: str) -> set[str]:
    """Return IDs of participants who have a response for a question."""
    rows = conn.execute(
        "SELECT participant_id FROM responses WHERE session_id = ? AND question_id = ?",
        (session_id, question_id),
    ).fetchall()
    return {row["participant_id"] for row in rows}


def list_answers(conn: sqlite3.Connection, session_id: str, question_id: str) -> dict[str, tuple[set[str], str]]:
    """Return each responding participant's (selected choice IDs, typed text) for a question."""
    rows = conn.execute(
        """
        SELECT r.participant_id, r.answer_text, rc.choice_id
        FROM responses AS r
        LEFT JOIN response_choices AS rc ON rc.response_id = r.id
        WHERE r.session_id = ? AND r.question_id = ?
        """,
        (session_id, question_id),
    ).fetchall()
    answers: dict[str, tuple[set[str], str]] = {}
    for row in rows:
        picked, _ = answers.setdefault(row["participant_id"], (set(), (row["answer_text"] or "").strip()))
        if row["choice_id"] is not None:
            picked.add(row["choice_id"])
    return answers


def list_chosen_choice_ids(conn: sqlite3.Connection, session_id: str, question_id: str) -> dict[str, set[str]]:
    """Return each responding participant's selected choice IDs for a question."""
    rows = conn.execute(
        """
        SELECT r.participant_id, rc.choice_id
        FROM responses AS r
        JOIN response_choices AS rc ON rc.response_id = r.id
        WHERE r.session_id = ? AND r.question_id = ?
        """,
        (session_id, question_id),
    ).fetchall()
    chosen: dict[str, set[str]] = {}
    for row in rows:
        chosen.setdefault(row["participant_id"], set()).add(row["choice_id"])
    return chosen


def list_choice_counts(conn: sqlite3.Connection, session_id: str, question_id: str) -> list[dict]:
    """Return vote counts for every choice of a question, ordered by choice order_index."""
    rows = conn.execute(
        """
        SELECT
            c.id AS choice_id,
            c.label AS label,
            COUNT(r.id) AS count
        FROM choices AS c
        LEFT JOIN response_choices AS rc
          ON rc.question_id = c.question_id AND rc.choice_id = c.id
        LEFT JOIN responses AS r
          ON r.id = rc.response_id AND r.session_id = ?
        WHERE c.question_id = ?
        GROUP BY c.id, c.label, c.order_index
        ORDER BY c.order_index ASC
        """,
        (session_id, question_id),
    ).fetchall()
    return [
        {
            "choice_id": row["choice_id"],
            "label": row["label"],
            "count": int(row["count"]),
        }
        for row in rows
    ]


def list_free_text_answers(conn: sqlite3.Connection, session_id: str, question_id: str) -> list[str]:
    """Return non-empty free-text responses for a question ordered chronologically."""
    rows = conn.execute(
        """
        SELECT answer_text
        FROM responses
        WHERE session_id = ? AND question_id = ? AND answer_text IS NOT NULL AND answer_text != ''
        ORDER BY updated_at ASC, id ASC
        """,
        (session_id, question_id),
    ).fetchall()
    return [row["answer_text"] for row in rows]
