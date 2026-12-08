"""Standalone CLI & database management tool (zero dependency on app/)."""

from pathlib import Path
import sqlite3


def init_db(db_path: Path | str) -> sqlite3.Connection:
    """Initialize SQLite DB from schema.sql with WAL, foreign keys, and busy_timeout."""
    raise NotImplementedError


def create_question_set(conn: sqlite3.Connection, set_id: str, name: str) -> None:
    """Create a new question set."""
    raise NotImplementedError


def list_question_sets(conn: sqlite3.Connection) -> list[dict]:
    """Return all question sets."""
    raise NotImplementedError


def add_question(conn: sqlite3.Connection, question_set_id: str, question_id: str, order_index: int, q_type: str, text: str, image_path: str | None = None, choices: list[dict] | None = None) -> None:
    """Insert a question and optional choices (1-4 for choice types, 0 for free_text)."""
    raise NotImplementedError


def add_choice(conn: sqlite3.Connection, question_id: str, choice_id: str, order_index: int, label: str, image_path: str | None = None) -> None:
    """Add a single choice to a non-free_text question (max 4 choices)."""
    raise NotImplementedError


def list_questions(conn: sqlite3.Connection, question_set_id: str) -> list[dict]:
    """Return all questions in a set (ordered by order_index) with nested choices."""
    raise NotImplementedError


def update_question_text(conn: sqlite3.Connection, question_id: str, text: str) -> None:
    """Update the main text of a question."""
    raise NotImplementedError


def update_question_image(conn: sqlite3.Connection, question_id: str, image_path: str | None) -> None:
    """Update or clear (None) the image path of a question."""
    raise NotImplementedError


def update_question_choices(conn: sqlite3.Connection, question_id: str, choices: list[dict]) -> None:
    """Replace choices of a non-free_text question (1-4 choices)."""
    raise NotImplementedError


def update_question_type(conn: sqlite3.Connection, question_id: str, new_type: str) -> None:
    """Change question type; clears existing choices when switching to free_text."""
    raise NotImplementedError


def remove_question(conn: sqlite3.Connection, question_id: str) -> None:
    """Delete a question and its choices, blocking if responses already exist."""
    raise NotImplementedError


def switch_questions(conn: sqlite3.Connection, question_set_id: str, swap_spec: str) -> None:
    """Swap order_index of two questions in the same set using '<idA>-<idB>' format."""
    raise NotImplementedError


def export_session_json(conn: sqlite3.Connection, session_id: str, output_path: Path | str) -> dict:
    """Export session metadata, questions, participants, and responses to a JSON file."""
    raise NotImplementedError


def run_cli(db_path: Path | str) -> None:
    """Run the 3-level interactive CLI menu."""
    raise NotImplementedError
