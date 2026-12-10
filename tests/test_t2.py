"""Automated test suite for T2: Session Engine & Host Control API."""

import logging
from pathlib import Path
import sqlite3

from fastapi.testclient import TestClient
import pytest

from app.config import Settings
from app.database.db import init_db
from app.main import create_app

HOST_PIN = "secret-workshop-pin"
HOST_HEADERS = {"X-Host-Pin": HOST_PIN}


def _seed_question_set(db_path: Path, set_id: str = "set1", num_questions: int = 3) -> None:
    """Seed a question set with ordered questions and choices using T1 schema."""
    conn = init_db(db_path)
    try:
        with conn:
            conn.execute(
                "INSERT INTO question_sets (id, name, created_at) VALUES (?, ?, ?)",
                (set_id, f"Set {set_id}", "2026-12-19T00:00:00+00:00"),
            )
            for idx in range(1, num_questions + 1):
                q_id = f"{set_id}_q{idx}"
                q_type = "free_text" if idx == 3 else "single_choice"
                q_img = "images/q1.png" if idx == 1 else None
                conn.execute(
                    """
                    INSERT INTO questions (id, question_set_id, order_index, type, text, image_path)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (q_id, set_id, idx, q_type, f"Question {idx}?", q_img),
                )
                if q_type != "free_text":
                    conn.execute(
                        """
                        INSERT INTO choices (question_id, id, order_index, label, image_path)
                        VALUES (?, ?, ?, ?, ?)
                        """,
                        (q_id, "c1", 1, "Choice A", "images/missing.png" if idx == 1 else None),
                    )
                    conn.execute(
                        """
                        INSERT INTO choices (question_id, id, order_index, label, image_path)
                        VALUES (?, ?, ?, ?, ?)
                        """,
                        (q_id, "c2", 2, "Choice B", None),
                    )
    finally:
        conn.close()


@pytest.fixture()
def env(tmp_path: Path) -> tuple[TestClient, Path, Path]:
    """Create an isolated FastAPI TestClient backed by a temp SQLite DB and static dir."""
    db_path = tmp_path / "workshop.db"
    static_dir = tmp_path / "static"
    (static_dir / "images").mkdir(parents=True)
    (static_dir / "images" / "q1.png").write_bytes(b"fake-png-bytes")

    _seed_question_set(db_path, set_id="set1", num_questions=3)
    _seed_question_set(db_path, set_id="empty_set", num_questions=0)

    settings = Settings(db_path=db_path, static_dir=static_dir, host_pin=HOST_PIN)
    app = create_app(settings)
    with TestClient(app) as client:
        yield client, db_path, static_dir


def _create_session(client: TestClient, set_id: str = "set1", title: str = "UCR Workshop") -> dict:
    """Helper to create a session with valid Host PIN."""
    res = client.post(
        "/api/sessions",
        json={"question_set_id": set_id, "title": title},
        headers=HOST_HEADERS,
    )
    assert res.status_code == 201
    return res.json()


# --- Auth & Security (TC-01 to TC-04) ---


def test_host_endpoints_reject_missing_or_wrong_pin(env: tuple[TestClient, Path, Path]) -> None:
    client, _, _ = env
    session = _create_session(client)
    sid = session["id"]

    endpoints = [
        ("POST", "/api/sessions", {"question_set_id": "set1", "title": "Nope"}),
        ("POST", f"/api/sessions/{sid}/start", None),
        ("POST", f"/api/sessions/{sid}/next", None),
        ("POST", f"/api/sessions/{sid}/prev", None),
        ("POST", f"/api/sessions/{sid}/lock", None),
        ("POST", f"/api/sessions/{sid}/end", None),
    ]

    for method, url, body in endpoints:
        res_missing = client.request(method, url, json=body)
        assert res_missing.status_code == 401, f"Expected 401 for missing PIN on {url}"

        res_wrong = client.request(method, url, json=body, headers={"X-Host-Pin": "wrong-pin"})
        assert res_wrong.status_code == 401, f"Expected 401 for wrong PIN on {url}"


def test_unconfigured_host_pin_fails_closed(tmp_path: Path) -> None:
    db_path = tmp_path / "unconfigured.db"
    static_dir = tmp_path / "static"
    static_dir.mkdir()
    _seed_question_set(db_path)

    settings = Settings(db_path=db_path, static_dir=static_dir, host_pin="")
    app = create_app(settings)
    with TestClient(app) as client:
        res = client.post(
            "/api/sessions",
            json={"question_set_id": "set1", "title": "Should Fail"},
            headers={"X-Host-Pin": ""},
        )
        assert res.status_code == 500


def test_get_session_is_public_without_host_pin(env: tuple[TestClient, Path, Path]) -> None:
    client, _, _ = env
    session = _create_session(client)

    res = client.get(f"/api/sessions/{session['id']}")
    assert res.status_code == 200
    assert res.json()["id"] == session["id"]
    assert res.json()["status"] == "LOBBY"


# --- Creation & Not Found (TC-05 to TC-08) ---


def test_create_session_starts_in_lobby(env: tuple[TestClient, Path, Path]) -> None:
    client, _, _ = env
    data = _create_session(client, set_id="set1", title="19 Dec Workshop")

    assert data["question_set_id"] == "set1"
    assert data["title"] == "19 Dec Workshop"
    assert data["status"] == "LOBBY"
    assert data["current_question_id"] is None
    assert data["current_question_index"] is None
    assert data["current_question"] is None
    assert data["total_questions"] == 3
    assert data["is_current_question_locked"] is False
    assert data["locked_question_ids"] == []


def test_create_session_with_unknown_question_set_returns_404(env: tuple[TestClient, Path, Path]) -> None:
    client, _, _ = env
    res = client.post(
        "/api/sessions",
        json={"question_set_id": "does_not_exist", "title": "Ghost"},
        headers=HOST_HEADERS,
    )
    assert res.status_code == 404


def test_create_session_with_blank_title_returns_422(env: tuple[TestClient, Path, Path]) -> None:
    client, _, _ = env
    res = client.post(
        "/api/sessions",
        json={"question_set_id": "set1", "title": "   "},
        headers=HOST_HEADERS,
    )
    assert res.status_code == 422


def test_unknown_session_id_returns_404_on_all_routes(env: tuple[TestClient, Path, Path]) -> None:
    client, _, _ = env
    assert client.get("/api/sessions/nope").status_code == 404
    for action in ("start", "next", "prev", "lock", "end"):
        res = client.post(f"/api/sessions/nope/{action}", headers=HOST_HEADERS)
        assert res.status_code == 404


# --- Happy Path Lifecycle & Lock Semantics (TC-09 to TC-11) ---


def test_full_host_lifecycle_and_prev_to_locked_question(env: tuple[TestClient, Path, Path]) -> None:
    client, _, _ = env
    sid = _create_session(client)["id"]

    # Start -> Q1
    res = client.post(f"/api/sessions/{sid}/start", headers=HOST_HEADERS)
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "IN_PROGRESS"
    assert body["current_question_id"] == "set1_q1"
    assert body["current_question_index"] == 1
    assert len(body["current_question"]["choices"]) == 2

    # Next -> Q2 (Q1 stays unlocked since /next and /lock are separate)
    res = client.post(f"/api/sessions/{sid}/next", headers=HOST_HEADERS)
    assert res.status_code == 200
    assert res.json()["current_question_id"] == "set1_q2"
    assert res.json()["current_question_index"] == 2
    assert res.json()["locked_question_ids"] == []

    # Lock Q2
    res = client.post(f"/api/sessions/{sid}/lock", headers=HOST_HEADERS)
    assert res.status_code == 200
    assert res.json()["is_current_question_locked"] is True
    assert res.json()["locked_question_ids"] == ["set1_q2"]

    # Next -> Q3 (not locked)
    res = client.post(f"/api/sessions/{sid}/next", headers=HOST_HEADERS)
    assert res.status_code == 200
    assert res.json()["current_question_id"] == "set1_q3"
    assert res.json()["is_current_question_locked"] is False

    # Prev -> back to Q2 (allowed to view, still permanently locked)
    res = client.post(f"/api/sessions/{sid}/prev", headers=HOST_HEADERS)
    assert res.status_code == 200
    assert res.json()["current_question_id"] == "set1_q2"
    assert res.json()["is_current_question_locked"] is True
    assert res.json()["locked_question_ids"] == ["set1_q2"]

    # End -> ENDED
    res = client.post(f"/api/sessions/{sid}/end", headers=HOST_HEADERS)
    assert res.status_code == 200
    assert res.json()["status"] == "ENDED"


def test_lock_question_is_idempotent(env: tuple[TestClient, Path, Path]) -> None:
    client, db_path, _ = env
    sid = _create_session(client)["id"]
    client.post(f"/api/sessions/{sid}/start", headers=HOST_HEADERS)

    res1 = client.post(f"/api/sessions/{sid}/lock", headers=HOST_HEADERS)
    res2 = client.post(f"/api/sessions/{sid}/lock", headers=HOST_HEADERS)
    assert res1.status_code == 200
    assert res2.status_code == 200
    assert res2.json()["locked_question_ids"] == ["set1_q1"]

    conn = sqlite3.connect(db_path)
    try:
        count = conn.execute(
            "SELECT COUNT(*) FROM session_locked_questions WHERE session_id = ? AND question_id = ?",
            (sid, "set1_q1"),
        ).fetchone()[0]
        assert count == 1
    finally:
        conn.close()


# --- State & Boundary Edge Cases (TC-12 to TC-17) ---


def test_start_empty_question_set_returns_400_and_stays_in_lobby(env: tuple[TestClient, Path, Path]) -> None:
    client, _, _ = env
    sid = _create_session(client, set_id="empty_set")["id"]

    res = client.post(f"/api/sessions/{sid}/start", headers=HOST_HEADERS)
    assert res.status_code == 400

    state = client.get(f"/api/sessions/{sid}").json()
    assert state["status"] == "LOBBY"
    assert state["current_question_id"] is None


def test_mutations_disallowed_in_lobby_return_409(env: tuple[TestClient, Path, Path]) -> None:
    client, _, _ = env
    sid = _create_session(client)["id"]

    for action in ("next", "prev", "lock"):
        res = client.post(f"/api/sessions/{sid}/{action}", headers=HOST_HEADERS)
        assert res.status_code == 409


def test_start_twice_returns_409(env: tuple[TestClient, Path, Path]) -> None:
    client, _, _ = env
    sid = _create_session(client)["id"]
    assert client.post(f"/api/sessions/{sid}/start", headers=HOST_HEADERS).status_code == 200
    assert client.post(f"/api/sessions/{sid}/start", headers=HOST_HEADERS).status_code == 409


def test_prev_on_first_and_next_on_last_return_409(env: tuple[TestClient, Path, Path]) -> None:
    client, _, _ = env
    sid = _create_session(client)["id"]
    client.post(f"/api/sessions/{sid}/start", headers=HOST_HEADERS)

    # Prev on first question -> 409
    assert client.post(f"/api/sessions/{sid}/prev", headers=HOST_HEADERS).status_code == 409

    # Move to last question (Q3)
    assert client.post(f"/api/sessions/{sid}/next", headers=HOST_HEADERS).status_code == 200
    assert client.post(f"/api/sessions/{sid}/next", headers=HOST_HEADERS).status_code == 200

    # Next past last question -> 409 (does not auto-end)
    assert client.post(f"/api/sessions/{sid}/next", headers=HOST_HEADERS).status_code == 409
    state = client.get(f"/api/sessions/{sid}").json()
    assert state["status"] == "IN_PROGRESS"
    assert state["current_question_id"] == "set1_q3"


def test_end_from_lobby_and_ended_is_terminal(env: tuple[TestClient, Path, Path]) -> None:
    client, _, _ = env
    sid = _create_session(client)["id"]

    res = client.post(f"/api/sessions/{sid}/end", headers=HOST_HEADERS)
    assert res.status_code == 200
    assert res.json()["status"] == "ENDED"

    for action in ("start", "next", "prev", "lock", "end"):
        res = client.post(f"/api/sessions/{sid}/{action}", headers=HOST_HEADERS)
        assert res.status_code == 409, f"Expected 409 for /{action} in ENDED state"


# --- Persistence & Image Fallback (TC-18 to TC-19) ---


def test_state_persists_across_app_restart(env: tuple[TestClient, Path, Path]) -> None:
    client, db_path, static_dir = env
    sid = _create_session(client)["id"]
    client.post(f"/api/sessions/{sid}/start", headers=HOST_HEADERS)
    client.post(f"/api/sessions/{sid}/lock", headers=HOST_HEADERS)
    client.post(f"/api/sessions/{sid}/next", headers=HOST_HEADERS)

    # Simulate fresh app instance (e.g. server restart / browser refresh)
    new_app = create_app(Settings(db_path=db_path, static_dir=static_dir, host_pin=HOST_PIN))
    with TestClient(new_app) as fresh_client:
        res = fresh_client.get(f"/api/sessions/{sid}")
        assert res.status_code == 200
        body = res.json()
        assert body["status"] == "IN_PROGRESS"
        assert body["current_question_id"] == "set1_q2"
        assert body["locked_question_ids"] == ["set1_q1"]
        assert body["is_current_question_locked"] is False


def test_image_url_resolves_valid_and_falls_back_on_missing(env: tuple[TestClient, Path, Path], caplog: pytest.LogCaptureFixture) -> None:
    client, _, _ = env
    sid = _create_session(client)["id"]

    with caplog.at_level(logging.WARNING):
        res = client.post(f"/api/sessions/{sid}/start", headers=HOST_HEADERS)

    assert res.status_code == 200
    q = res.json()["current_question"]
    assert q["image_url"] == "/static/images/q1.png"
    assert q["choices"][0]["image_url"] is None
    assert "Missing image" in caplog.text
