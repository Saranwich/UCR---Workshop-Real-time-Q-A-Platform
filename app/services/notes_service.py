"""Notes the note-taker types on the host panel while the circle talks (discussion-notes.json in the export)."""

from datetime import datetime, timezone
import sqlite3

from app.database import session_repo
from app.services.export_service import NOTE_TAGS
from app.services.session_service import SessionNotFoundError


class InvalidNoteError(Exception):
    """Unknown tag, empty text, or a note that does not belong to the session."""


def list_notes(conn: sqlite3.Connection, session_id: str) -> list[dict]:
    if session_repo.get_session(conn, session_id) is None:
        raise SessionNotFoundError(f"Session '{session_id}' not found")
    rows = conn.execute(
        """
        SELECT n.id, n.question_id, q.text AS question_text, n.phase, n.tag, n.text, n.created_at
        FROM discussion_notes AS n
        LEFT JOIN questions AS q ON q.id = n.question_id
        WHERE n.session_id = ?
        ORDER BY n.id DESC
        """,
        (session_id,),
    ).fetchall()
    return [dict(row) for row in rows]


def add_note(conn: sqlite3.Connection, session_id: str, tag: str, text: str) -> list[dict]:
    """Attach a note to the step on screen now; phase says whether its results were showing."""
    session = session_repo.get_session(conn, session_id)
    if session is None:
        raise SessionNotFoundError(f"Session '{session_id}' not found")
    text = text.strip()
    if tag not in NOTE_TAGS:
        raise InvalidNoteError(f"Unknown tag '{tag}'")
    if not text:
        raise InvalidNoteError("Note text is empty")
    question_id = session["current_question_id"] if session["status"] == "IN_PROGRESS" else None
    if question_id is None:
        phase = session["status"].lower()
    else:
        question_type = conn.execute("SELECT type FROM questions WHERE id = ?", (question_id,)).fetchone()["type"]
        locked = question_id in session_repo.list_locked_question_ids(conn, session_id)
        phase = "scene" if question_type == "scene" else ("revealed" if locked else "answering")
    with conn:
        conn.execute(
            "INSERT INTO discussion_notes (session_id, question_id, phase, tag, text, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (session_id, question_id, phase, tag, text, datetime.now(timezone.utc).isoformat()),
        )
    return list_notes(conn, session_id)


def delete_note(conn: sqlite3.Connection, session_id: str, note_id: int) -> list[dict]:
    with conn:
        deleted = conn.execute("DELETE FROM discussion_notes WHERE id = ? AND session_id = ?", (note_id, session_id)).rowcount
    if not deleted:
        raise InvalidNoteError(f"Note {note_id} not found in session '{session_id}'")
    return list_notes(conn, session_id)
