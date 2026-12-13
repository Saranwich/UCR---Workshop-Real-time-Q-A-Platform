"""Database connection and payload helpers for the FastAPI app."""

import logging
from pathlib import Path
import sqlite3
from fastapi import Request
from collections.abc import Iterator

logger = logging.getLogger(__name__)

SCHEMA_PATH = Path(__file__).resolve().parents[2] / "schema.sql"
BUSY_TIMEOUT_MS = 5000


def init_db(db_path: Path | str) -> sqlite3.Connection:
    """Initialize SQLite DB from schema.sql with WAL, foreign keys, and busy_timeout."""
    path_str = str(db_path)
    if path_str != ":memory:":
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS};")
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    migrate_schema(conn)
    return conn


def migrate_schema(conn: sqlite3.Connection) -> None:
    """Add columns introduced after a database was created (CREATE TABLE IF NOT EXISTS skips them)."""
    columns = {row[1] for row in conn.execute("PRAGMA table_info(questions);")}
    if "parent_question_id" not in columns:
        with conn:
            conn.execute("ALTER TABLE questions ADD COLUMN parent_question_id TEXT REFERENCES questions(id);")


def resolve_image_url(image_path: str | None, static_dir: Path, context_id: str = "") -> str | None:
    """Return '/static/<path>' if file exists on disk, else log WARNING and return None."""
    if not image_path:
        return None

    rel_path = image_path.lstrip("/")
    static_root = Path(static_dir).resolve()
    candidate = (static_root / rel_path).resolve()

    if candidate.is_relative_to(static_root) and candidate.is_file():
        return f"/static/{rel_path}"

    logger.warning("Missing image for %s: %s", context_id or "unknown", image_path)
    return None

def open_connection(db_path: Path | str) -> sqlite3.Connection:
    """Open a per-request SQLite connection with Row factory and safety PRAGMAs."""
    conn = sqlite3.connect(db_path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS};")
    return conn


def get_db(request: Request) -> Iterator[sqlite3.Connection]:
    """Yield a per-request SQLite connection and guarantee closure."""
    conn = open_connection(request.app.state.settings.db_path)
    try:
        yield conn
    finally:
        conn.close()