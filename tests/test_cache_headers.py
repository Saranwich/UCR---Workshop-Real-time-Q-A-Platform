"""Pages, scripts and stylesheets must be revalidated so an update shows on a normal reload."""

from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


def test_pages_and_assets_are_revalidated(tmp_path: Path) -> None:
    with TestClient(create_app(Settings(db_path=tmp_path / "w.db", static_dir=tmp_path, host_pin="pin"))) as client:
        for path in ("/host", "/assets/theme.css", "/assets/host.js"):
            res = client.get(path)
            assert res.status_code == 200
            assert res.headers["cache-control"] == "no-cache", path
