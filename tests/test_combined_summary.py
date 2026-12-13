"""Combined summary page (#17): served publicly; it is built from each session's /summary."""

from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


def test_combined_page_is_served(tmp_path: Path) -> None:
    with TestClient(create_app(Settings(db_path=tmp_path / "w.db", static_dir=tmp_path, host_pin="pin"))) as client:
        res = client.get("/combined?sessions=a,b")
        assert res.status_code == 200
        assert "สรุปรวมทุกกลุ่ม" in res.text and "/assets/combined.js" in res.text
        assert client.get("/assets/results.js").status_code == 200
