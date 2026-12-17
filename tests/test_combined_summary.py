"""Combined summary page (#17): served publicly; the big screen's end recap with the sessions taken as one room."""

from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


def test_combined_page_is_served(tmp_path: Path) -> None:
    with TestClient(create_app(Settings(db_path=tmp_path / "w.db", static_dir=tmp_path, host_pin="pin"))) as client:
        res = client.get("/combined?sessions=a,b")
        assert res.status_code == 200
        assert "/assets/screen.js" in res.text  # screen.js reads ?sessions= and shows the recap of them together
