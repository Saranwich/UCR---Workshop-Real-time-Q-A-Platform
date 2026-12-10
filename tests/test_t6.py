"""Automated test suite for T6: Healthcheck, 40-user Concurrency, Restart Persistence & Docker Hygiene."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sqlite3

from fastapi.testclient import TestClient

from app.config import PROJECT_ROOT, Settings
from app.database.db import init_db
from app.main import create_app

HOST_PIN = "secret-workshop-pin"
HOST_HEADERS = {"X-Host-Pin": HOST_PIN}
CONCURRENT_USERS = 40


def _seed_t6_question_set(db_path: Path, set_id: str = "set_t6") -> None:
    conn = init_db(db_path)
    try:
        with conn:
            conn.execute(
                "INSERT INTO question_sets (id, name, created_at) VALUES (?, ?, ?)",
                (set_id, "T6 Load Set", "2026-12-19T00:00:00+00:00"),
            )
            conn.execute(
                """
                INSERT INTO questions (id, question_set_id, order_index, type, text, image_path)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                ("q1", set_id, 1, "single_choice", "Concurrency test?", None),
            )
            for idx, (cid, label) in enumerate([("c1", "Yes"), ("c2", "No")], start=1):
                conn.execute(
                    """
                    INSERT INTO choices (question_id, id, order_index, label, image_path)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    ("q1", cid, idx, label, None),
                )
    finally:
        conn.close()


def test_health_endpoint_returns_ok(tmp_path: Path) -> None:
    db_path = tmp_path / "health.db"
    static_dir = tmp_path / "static"
    static_dir.mkdir()
    settings = Settings(db_path=db_path, static_dir=static_dir, host_pin=HOST_PIN)
    with TestClient(create_app(settings)) as client:
        res = client.get("/health")
        assert res.status_code == 200
        assert res.json() == {"status": "ok"}


def test_40_concurrent_participants_join_answer_and_survive_restart(tmp_path: Path) -> None:
    db_path = tmp_path / "load.db"
    static_dir = tmp_path / "static"
    static_dir.mkdir()
    _seed_t6_question_set(db_path)
    settings = Settings(db_path=db_path, static_dir=static_dir, host_pin=HOST_PIN)

    # First container lifecycle: create session, start, 40 concurrent joins + answers, lock
    with TestClient(create_app(settings)) as client:
        created = client.post(
            "/api/sessions",
            json={"question_set_id": "set_t6", "title": "40-User Load Workshop"},
            headers=HOST_HEADERS,
        )
        assert created.status_code == 201
        sid = created.json()["id"]
        assert client.post(f"/api/sessions/{sid}/start", headers=HOST_HEADERS).status_code == 200

        def _join_user(idx: int) -> str:
            res = client.post(f"/api/sessions/{sid}/join", json={"age": 18 + (idx % 10)})
            assert res.status_code == 201, f"Join failed for user {idx}: {res.text}"
            return res.json()["participant_id"]

        with ThreadPoolExecutor(max_workers=CONCURRENT_USERS) as pool:
            participant_ids = list(pool.map(_join_user, range(CONCURRENT_USERS)))

        assert len(set(participant_ids)) == CONCURRENT_USERS

        def _submit_answer(args: tuple[int, str]) -> int:
            idx, pid = args
            choice = "c1" if idx % 2 == 0 else "c2"
            res = client.put(
                f"/api/sessions/{sid}/responses",
                json={"participant_id": pid, "question_id": "q1", "choice_ids": [choice]},
            )
            return res.status_code

        with ThreadPoolExecutor(max_workers=CONCURRENT_USERS) as pool:
            statuses = list(pool.map(_submit_answer, enumerate(participant_ids)))

        assert statuses == [200] * CONCURRENT_USERS
        assert client.post(f"/api/sessions/{sid}/lock", headers=HOST_HEADERS).status_code == 200

    # Second container lifecycle (simulating docker compose restart on same external volume)
    with TestClient(create_app(settings)) as restarted_client:
        state_res = restarted_client.get(f"/api/sessions/{sid}")
        assert state_res.status_code == 200
        state = state_res.json()
        assert state["status"] == "IN_PROGRESS"
        assert state["current_question_id"] == "q1"
        assert state["is_current_question_locked"] is True

        # Verify stats via WebSocket initial push after restart
        with restarted_client.websocket_connect(f"/ws/sessions/{sid}?role=screen") as ws_s:
            assert ws_s.receive_json()["event"] == "session_updated"
            stats_ev = ws_s.receive_json()
            assert stats_ev["event"] == "stats_updated"
            assert stats_ev["data"]["total_participants"] == CONCURRENT_USERS
            assert stats_ev["data"]["answered_count"] == CONCURRENT_USERS
            assert stats_ev["data"]["results"]["choice_counts"] == [
                {"choice_id": "c1", "label": "Yes", "count": 20},
                {"choice_id": "c2", "label": "No", "count": 20},
            ]

    # Direct SQLite check
    conn = sqlite3.connect(db_path)
    try:
        p_count = conn.execute("SELECT COUNT(*) FROM participants WHERE session_id = ?", (sid,)).fetchone()[0]
        r_count = conn.execute("SELECT COUNT(*) FROM responses WHERE session_id = ?", (sid,)).fetchone()[0]
    finally:
        conn.close()
    assert p_count == CONCURRENT_USERS
    assert r_count == CONCURRENT_USERS


def test_docker_packaging_hygiene() -> None:
    dockerfile = (PROJECT_ROOT / "Dockerfile").read_text(encoding="utf-8")
    dockerignore = (PROJECT_ROOT / ".dockerignore").read_text(encoding="utf-8")
    compose = (PROJECT_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    env_example = (PROJECT_ROOT / ".env.example").read_text(encoding="utf-8")

    assert "--workers" in dockerfile and "1" in dockerfile
    assert "uvicorn" in dockerfile
    assert ".env" in dockerignore
    assert "*.db" in dockerignore
    assert "/app/data" in compose
    assert "HOST_PIN" in env_example
