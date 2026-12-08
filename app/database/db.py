"""Database connection and payload helpers for the FastAPI app."""

from pathlib import Path
import sqlite3


def init_db(db_path: Path | str) -> sqlite3.Connection:
    """Initialize SQLite DB from schema.sql with WAL, foreign keys, and busy_timeout."""
    raise NotImplementedError


def resolve_image_url(image_path: str | None, static_dir: Path, context_id: str = "") -> str | None:
    """Return '/static/<path>' if file exists on disk, else log WARNING and return None."""
    raise NotImplementedError
