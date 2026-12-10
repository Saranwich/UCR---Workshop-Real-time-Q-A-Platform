"""Application settings loaded from environment variables."""

from dataclasses import dataclass
import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB_PATH = PROJECT_ROOT / "data" / "workshop.db"
DEFAULT_STATIC_DIR = PROJECT_ROOT / "static"


@dataclass(frozen=True)
class Settings:
    """Runtime configuration for the FastAPI application."""

    db_path: Path = DEFAULT_DB_PATH
    static_dir: Path = DEFAULT_STATIC_DIR
    host_pin: str = ""


def load_settings() -> Settings:
    """Load application settings from .env and process environment."""
    load_dotenv()
    db_path = Path(os.getenv("DB_PATH", str(DEFAULT_DB_PATH)))
    static_dir = Path(os.getenv("STATIC_DIR", str(DEFAULT_STATIC_DIR)))
    host_pin = os.getenv("HOST_PIN", "")
    return Settings(db_path=db_path, static_dir=static_dir, host_pin=host_pin)
