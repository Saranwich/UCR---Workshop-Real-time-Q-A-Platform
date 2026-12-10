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
