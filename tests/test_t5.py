"""Automated test suite for T5: Frontend 3 Views static serving and QR SVG endpoint."""

from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from app.config import Settings
from app.database.db import init_db
from app.main import create_app

HOST_PIN = "secret-workshop-pin"
HOST_HEADERS = {"X-Host-Pin": HOST_PIN}


def _seed_question_set(db_path: Path, set_id: str = "set_t5") -> None:
    conn = init_db(db_path)
    try:
        with conn:
            conn.execute(
                "INSERT INTO question_sets (id, name, created_at) VALUES (?, ?, ?)",
                (set_id, "T5 Set", "2026-12-19T00:00:00+00:00"),
            )
            conn.execute(
                """
                INSERT INTO questions (id, question_set_id, order_index, type, text, image_path)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                ("q1", set_id, 1, "free_text", "Hello?", None),
            )
    finally:
        conn.close()


@pytest.fixture()
def client(tmp_path: Path) -> TestClient:
    db_path = tmp_path / "workshop.db"
    static_dir = tmp_path / "static"
    static_dir.mkdir()
    _seed_question_set(db_path)

    settings = Settings(db_path=db_path, static_dir=static_dir, host_pin=HOST_PIN)
    app = create_app(settings)
    with TestClient(app) as test_client:
        yield test_client


def test_host_page_served(client: TestClient) -> None:
    res = client.get("/host")
    assert res.status_code == 200
    assert "text/html" in res.headers["content-type"]
    assert "/assets/host.css" in res.text
    assert "/assets/host.js" in res.text


def test_participant_page_served(client: TestClient) -> None:
    res = client.get("/s/any-session-id")
    assert res.status_code == 200
    assert "text/html" in res.headers["content-type"]
    assert "/assets/participant.css" in res.text
    assert "/assets/participant.js" in res.text


def test_screen_page_served(client: TestClient) -> None:
    res = client.get("/screen/any-session-id")
    assert res.status_code == 200
    assert "text/html" in res.headers["content-type"]
    assert "/assets/screen.css" in res.text
    assert "/assets/screen.js" in res.text


@pytest.mark.parametrize(
    "asset_path",
    [
        "/assets/host.css",
        "/assets/host.js",
        "/assets/participant.css",
        "/assets/participant.js",
        "/assets/screen.css",
        "/assets/screen.js",
    ],
)
def test_frontend_assets_served(client: TestClient, asset_path: str) -> None:
    res = client.get(asset_path)
    assert res.status_code == 200
    assert len(res.text.strip()) > 0


def test_qr_svg_endpoint_returns_svg_for_existing_session(client: TestClient) -> None:
    created = client.post(
        "/api/sessions",
        json={"question_set_id": "set_t5", "title": "QR Test"},
        headers=HOST_HEADERS,
    )
    assert created.status_code == 201
    sid = created.json()["id"]

    res = client.get(f"/api/sessions/{sid}/qr.svg")
    assert res.status_code == 200
    assert "image/svg+xml" in res.headers["content-type"]
    assert "<svg" in res.text


def test_qr_svg_endpoint_returns_404_for_unknown_session(client: TestClient) -> None:
    res = client.get("/api/sessions/no-such-session/qr.svg")
    assert res.status_code == 404
