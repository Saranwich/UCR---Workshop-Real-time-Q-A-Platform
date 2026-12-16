"""Bring an existing workshop database up to schema.sql.

`CREATE TABLE IF NOT EXISTS` leaves tables made by older versions untouched, so new columns and
changed CHECK constraints are applied here. Shared by app/database/db.py and manage_db.py.
"""

from collections import Counter
from pathlib import Path
import re
import sqlite3

SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"


def _table_sql(conn: sqlite3.Connection, table: str) -> str:
    row = conn.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?;", (table,)).fetchone()
    return row[0] if row else ""


def _columns(conn: sqlite3.Connection, table: str) -> list[str]:
    return [row[1] for row in conn.execute(f"PRAGMA table_info({table});")]


def _fk_problems(conn: sqlite3.Connection) -> Counter:
    return Counter((row[0], row[2], row[3]) for row in conn.execute("PRAGMA foreign_key_check;"))


def _rebuild(conn: sqlite3.Connection, table: str) -> None:
    """Recreate a table from its schema.sql definition, keeping its rows (SQLite cannot alter a CHECK)."""
    match = re.search(rf"CREATE TABLE IF NOT EXISTS {table} \((.*?)\n\);", SCHEMA_PATH.read_text(encoding="utf-8"), re.S)
    assert match is not None, f"{table} missing from schema.sql"
    old_columns = _columns(conn, table)
    conn.commit()
    conn.execute("PRAGMA foreign_keys = OFF;")  # other tables keep pointing at the name while it is swapped
    try:
        conn.execute("BEGIN;")
        before = _fk_problems(conn)
        conn.execute(f"CREATE TABLE {table}__new ({match.group(1)}\n);")
        shared = ", ".join(c for c in _columns(conn, f"{table}__new") if c in old_columns)
        conn.execute(f"INSERT INTO {table}__new ({shared}) SELECT {shared} FROM {table};")
        conn.execute(f"DROP TABLE {table};")
        conn.execute(f"ALTER TABLE {table}__new RENAME TO {table};")
        problems = _fk_problems(conn) - before  # only what the rebuild itself broke
        if problems:
            raise sqlite3.IntegrityError(f"Rebuilding {table} broke foreign keys: {list(problems)[:3]}")
        conn.execute("COMMIT;")
    except Exception:
        conn.execute("ROLLBACK;")
        raise
    finally:
        conn.execute("PRAGMA foreign_keys = ON;")


def migrate(conn: sqlite3.Connection) -> None:
    """Apply every change made to schema.sql since a database was created. Safe to run on every start."""
    if "parent_question_id" not in _columns(conn, "questions"):
        with conn:
            conn.execute("ALTER TABLE questions ADD COLUMN parent_question_id TEXT REFERENCES questions(id);")
    choices_sql = _table_sql(conn, "choices")
    if "BETWEEN 1 AND 4" in choices_sql or "BETWEEN 1 AND 6" in choices_sql:  # up to 9 choices per question
        _rebuild(conn, "choices")
    if "scene_url" not in _columns(conn, "questions"):  # scene steps: new type in the CHECK plus scene_url
        _rebuild(conn, "questions")
    if "compare_with_question_id" not in _columns(conn, "questions"):  # "why did you move?" follow-ups
        with conn:
            conn.execute("ALTER TABLE questions ADD COLUMN compare_with_question_id TEXT REFERENCES questions(id);")
            conn.execute(
                "ALTER TABLE questions ADD COLUMN only_if_changed INTEGER NOT NULL DEFAULT 0 CHECK (only_if_changed IN (0, 1));"
            )
    if "only_if_same" not in _columns(conn, "questions"):  # "why did you stay?" follow-ups
        with conn:
            conn.execute("ALTER TABLE questions ADD COLUMN only_if_same INTEGER NOT NULL DEFAULT 0 CHECK (only_if_same IN (0, 1));")
    if "edit_count" not in _columns(conn, "responses"):  # first answer and edit count for the model export
        with conn:
            conn.execute("ALTER TABLE responses ADD COLUMN created_at TEXT;")
            conn.execute("ALTER TABLE responses ADD COLUMN first_choice_id TEXT;")
            conn.execute("ALTER TABLE responses ADD COLUMN edit_count INTEGER NOT NULL DEFAULT 0;")
    if "nickname" not in _columns(conn, "participants"):
        with conn:
            conn.execute("ALTER TABLE participants ADD COLUMN nickname TEXT;")
    if "avatar" not in _columns(conn, "participants"):
        with conn:
            conn.execute("ALTER TABLE participants ADD COLUMN avatar TEXT;")
    if "group_code" not in _columns(conn, "sessions"):
        with conn:
            conn.execute("ALTER TABLE sessions ADD COLUMN group_code TEXT CHECK (group_code IN ('lf', 'krt', 'agency'));")
