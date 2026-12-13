"""Automated test suite for T4: Real-time WebSocket Broadcast."""

import asyncio
from pathlib import Path

from fastapi.testclient import TestClient
import pytest
from starlette.websockets import WebSocketDisconnect

from app.config import Settings
from app.database.db import init_db
from app.main import create_app

HOST_PIN = "secret-workshop-pin"
HOST_HEADERS = {"X-Host-Pin": HOST_PIN}


def _seed_t4_question_set(db_path: Path, set_id: str = "set_t4") -> None:
    """Seed a 3-question set covering single_choice, multi_select, and free_text."""
    conn = init_db(db_path)
    try:
        with conn:
            conn.execute(
                "INSERT INTO question_sets (id, name, created_at) VALUES (?, ?, ?)",
                (set_id, "T4 Realtime Set", "2026-12-19T00:00:00+00:00"),
            )
            conn.execute(
                """
                INSERT INTO questions (id, question_set_id, order_index, type, text, image_path)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                ("q1", set_id, 1, "single_choice", "Favorite language?", None),
            )
            for idx, (cid, label) in enumerate([("c1", "Python"), ("c2", "Go")], start=1):
                conn.execute(
                    """
                    INSERT INTO choices (question_id, id, order_index, label, image_path)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    ("q1", cid, idx, label, None),
                )

            conn.execute(
                """
                INSERT INTO questions (id, question_set_id, order_index, type, text, image_path)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                ("q2", set_id, 2, "multi_select", "Select tools", None),
            )
            for idx, (cid, label) in enumerate([("m1", "SQLite"), ("m2", "FastAPI"), ("m3", "Docker")], start=1):
                conn.execute(
                    """
                    INSERT INTO choices (question_id, id, order_index, label, image_path)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    ("q2", cid, idx, label, None),
                )

            conn.execute(
                """
                INSERT INTO questions (id, question_set_id, order_index, type, text, image_path)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                ("q3", set_id, 3, "free_text", "Any feedback?", None),
            )
    finally:
        conn.close()


@pytest.fixture()
def client(tmp_path: Path) -> TestClient:
    """Create an isolated FastAPI TestClient backed by a temp SQLite DB."""
    db_path = tmp_path / "workshop.db"
    static_dir = tmp_path / "static"
    static_dir.mkdir()
    _seed_t4_question_set(db_path)

    settings = Settings(db_path=db_path, static_dir=static_dir, host_pin=HOST_PIN)
    app = create_app(settings)
    with TestClient(app) as test_client:
        yield test_client


def _create_session(client: TestClient, title: str = "T4 Workshop") -> str:
    res = client.post(
        "/api/sessions",
        json={"question_set_id": "set_t4", "title": title},
        headers=HOST_HEADERS,
    )
    assert res.status_code == 201
    return res.json()["id"]


def _join(client: TestClient, session_id: str, age: int = 20) -> str:
    res = client.post(f"/api/sessions/{session_id}/join", json={"age": age})
    assert res.status_code == 201
    return res.json()["participant_id"]


# --- Group A: Connection & Auth Guards (TC-01 to TC-05) ---


def test_ws_rejects_invalid_or_missing_role_with_4000(client: TestClient) -> None:
    sid = _create_session(client)
    with pytest.raises(WebSocketDisconnect) as exc_info:
        with client.websocket_connect(f"/ws/sessions/{sid}?role=admin") as ws:
            ws.receive_json()
    assert exc_info.value.code == 4000


def test_ws_rejects_host_with_missing_or_wrong_pin_with_4001(client: TestClient) -> None:
    sid = _create_session(client)

    for query in ["role=host", "role=host&pin=wrong-pin"]:
        with pytest.raises(WebSocketDisconnect) as exc_info:
            with client.websocket_connect(f"/ws/sessions/{sid}?{query}") as ws:
                ws.receive_json()
        assert exc_info.value.code == 4001


def test_ws_host_fails_closed_when_host_pin_unconfigured(tmp_path: Path) -> None:
    db_path = tmp_path / "unconfigured.db"
    static_dir = tmp_path / "static"
    static_dir.mkdir()
    _seed_t4_question_set(db_path)

    # Create session with configured pin first, then boot app without pin
    app_with_pin = create_app(Settings(db_path=db_path, static_dir=static_dir, host_pin=HOST_PIN))
    with TestClient(app_with_pin) as c1:
        sid = _create_session(c1)

    app_no_pin = create_app(Settings(db_path=db_path, static_dir=static_dir, host_pin=""))
    with TestClient(app_no_pin) as c2:
        with pytest.raises(WebSocketDisconnect) as exc_info:
            with c2.websocket_connect(f"/ws/sessions/{sid}?role=host&pin={HOST_PIN}") as ws:
                ws.receive_json()
        assert exc_info.value.code == 4001


def test_ws_rejects_unknown_session_with_4004(client: TestClient) -> None:
    with pytest.raises(WebSocketDisconnect) as exc_info:
        with client.websocket_connect("/ws/sessions/no-such-session?role=screen") as ws:
            ws.receive_json()
    assert exc_info.value.code == 4004


def test_ws_initial_push_for_all_three_roles(client: TestClient) -> None:
    sid = _create_session(client)

    with client.websocket_connect(f"/ws/sessions/{sid}?role=participant") as ws_p:
        msg_p = ws_p.receive_json()
        assert msg_p["event"] == "session_updated"
        assert msg_p["data"]["id"] == sid
        assert msg_p["data"]["status"] == "LOBBY"

    with client.websocket_connect(f"/ws/sessions/{sid}?role=screen") as ws_s:
        msg_s1 = ws_s.receive_json()
        msg_s2 = ws_s.receive_json()
        assert msg_s1["event"] == "session_updated"
        assert msg_s2["event"] == "stats_updated"
        assert msg_s2["data"]["total_participants"] == 0
        assert msg_s2["data"]["answered_count"] == 0
        assert msg_s2["data"]["results"] is None

    with client.websocket_connect(f"/ws/sessions/{sid}?role=host&pin={HOST_PIN}") as ws_h:
        msg_h1 = ws_h.receive_json()
        msg_h2 = ws_h.receive_json()
        assert msg_h1["event"] == "session_updated"
        assert msg_h2["event"] == "stats_updated"


# --- Group B: T2 Host Control Broadcasts (TC-06) ---


def test_host_control_actions_broadcast_to_all_roles(client: TestClient) -> None:
    sid = _create_session(client)

    with (
        client.websocket_connect(f"/ws/sessions/{sid}?role=participant") as ws_p,
        client.websocket_connect(f"/ws/sessions/{sid}?role=host&pin={HOST_PIN}") as ws_h,
        client.websocket_connect(f"/ws/sessions/{sid}?role=screen") as ws_s,
    ):
        # Drain initial pushes
        assert ws_p.receive_json()["event"] == "session_updated"
        assert ws_h.receive_json()["event"] == "session_updated"
        assert ws_h.receive_json()["event"] == "stats_updated"
        assert ws_s.receive_json()["event"] == "session_updated"
        assert ws_s.receive_json()["event"] == "stats_updated"

        # /start -> q1
        assert client.post(f"/api/sessions/{sid}/start", headers=HOST_HEADERS).status_code == 200
        for ws in (ws_p, ws_h, ws_s):
            ev = ws.receive_json()
            assert ev["event"] == "session_updated"
            assert ev["data"]["status"] == "IN_PROGRESS"
            assert ev["data"]["current_question_id"] == "q1"
        for ws in (ws_h, ws_s):
            st = ws.receive_json()
            assert st["event"] == "stats_updated"
            assert st["data"]["current_question_id"] == "q1"

        # /lock -> q1 locked
        assert client.post(f"/api/sessions/{sid}/lock", headers=HOST_HEADERS).status_code == 200
        for ws in (ws_p, ws_h, ws_s):
            ev = ws.receive_json()
            assert ev["event"] == "session_updated"
            assert ev["data"]["is_current_question_locked"] is True
        for ws in (ws_h, ws_s):
            assert ws.receive_json()["event"] == "stats_updated"

        # /next -> q2
        assert client.post(f"/api/sessions/{sid}/next", headers=HOST_HEADERS).status_code == 200
        for ws in (ws_p, ws_h, ws_s):
            ev = ws.receive_json()
            assert ev["event"] == "session_updated"
            assert ev["data"]["current_question_id"] == "q2"
        for ws in (ws_h, ws_s):
            st = ws.receive_json()
            assert st["event"] == "stats_updated"
            assert st["data"]["current_question_id"] == "q2"

        # /prev -> back to q1 (still locked)
        assert client.post(f"/api/sessions/{sid}/prev", headers=HOST_HEADERS).status_code == 200
        for ws in (ws_p, ws_h, ws_s):
            ev = ws.receive_json()
            assert ev["event"] == "session_updated"
            assert ev["data"]["current_question_id"] == "q1"
            assert ev["data"]["is_current_question_locked"] is True
        for ws in (ws_h, ws_s):
            assert ws.receive_json()["event"] == "stats_updated"

        # /end -> ENDED
        assert client.post(f"/api/sessions/{sid}/end", headers=HOST_HEADERS).status_code == 200
        for ws in (ws_p, ws_h, ws_s):
            ev = ws.receive_json()
            assert ev["event"] == "session_updated"
            assert ev["data"]["status"] == "ENDED"
        for ws in (ws_h, ws_s):
            assert ws.receive_json()["event"] == "stats_updated"


# --- Group C: T3 Participant Flow Broadcasts & Stats Aggregation (TC-07 to TC-08) ---


def test_join_and_responses_broadcast_stats_only_to_host_and_screen(client: TestClient) -> None:
    sid = _create_session(client)
    assert client.post(f"/api/sessions/{sid}/start", headers=HOST_HEADERS).status_code == 200

    with (
        client.websocket_connect(f"/ws/sessions/{sid}?role=participant") as ws_p,
        client.websocket_connect(f"/ws/sessions/{sid}?role=host&pin={HOST_PIN}") as ws_h,
        client.websocket_connect(f"/ws/sessions/{sid}?role=screen") as ws_s,
    ):
        # Drain initial pushes
        ws_p.receive_json()
        ws_h.receive_json()
        ws_h.receive_json()
        ws_s.receive_json()
        ws_s.receive_json()

        # Participant joins -> host & screen get stats_updated
        pid1 = _join(client, sid, age=20)
        for ws in (ws_h, ws_s):
            st = ws.receive_json()
            assert st["event"] == "stats_updated"
            assert st["data"]["total_participants"] == 1
            assert st["data"]["answered_count"] == 0

        # Participant answers q1 (single_choice: c1)
        assert client.put(
            f"/api/sessions/{sid}/responses",
            json={"participant_id": pid1, "question_id": "q1", "choice_ids": ["c1"]},
        ).status_code == 200

        st = ws_h.receive_json()
        assert st["event"] == "stats_updated"
        assert st["data"]["answered_count"] == 1
        counts = st["data"]["results"]["choice_counts"]
        assert counts == [
            {"choice_id": "c1", "label": "Python", "count": 1},
            {"choice_id": "c2", "label": "Go", "count": 0},
        ]
        # The big screen gets the count but no results until the host locks the question.
        st = ws_s.receive_json()
        assert st["event"] == "stats_updated"
        assert (st["data"]["answered_count"], st["data"]["results"], st["data"]["revealed"]) == (1, None, False)

        # Participant overwrites q1 -> c2, then clears -> 0
        assert client.put(
            f"/api/sessions/{sid}/responses",
            json={"participant_id": pid1, "question_id": "q1", "choice_ids": ["c2"]},
        ).status_code == 200
        st = ws_h.receive_json()
        assert st["data"]["results"]["choice_counts"] == [
            {"choice_id": "c1", "label": "Python", "count": 0},
            {"choice_id": "c2", "label": "Go", "count": 1},
        ]
        assert ws_s.receive_json()["data"]["results"] is None

        assert client.put(
            f"/api/sessions/{sid}/responses",
            json={"participant_id": pid1, "question_id": "q1", "choice_ids": []},
        ).status_code == 200
        st = ws_h.receive_json()
        assert st["data"]["answered_count"] == 0
        assert st["data"]["results"]["choice_counts"] == [
            {"choice_id": "c1", "label": "Python", "count": 0},
            {"choice_id": "c2", "label": "Go", "count": 0},
        ]
        assert ws_s.receive_json()["data"]["answered_count"] == 0

        # Verify participant NEVER received any stats_updated by triggering /next and checking next msg is session_updated
        assert client.post(f"/api/sessions/{sid}/next", headers=HOST_HEADERS).status_code == 200
        next_ev_p = ws_p.receive_json()
        assert next_ev_p["event"] == "session_updated"
        assert next_ev_p["data"]["current_question_id"] == "q2"


def test_stats_aggregation_for_multi_select_and_free_text(client: TestClient) -> None:
    sid = _create_session(client)
    pid1 = _join(client, sid, age=20)
    pid2 = _join(client, sid, age=22)
    assert client.post(f"/api/sessions/{sid}/start", headers=HOST_HEADERS).status_code == 200
    assert client.post(f"/api/sessions/{sid}/next", headers=HOST_HEADERS).status_code == 200  # q2 multi_select

    # Aggregation is checked on the host feed: the big screen only gets results after lock (test_follow_ups.py).
    with client.websocket_connect(f"/ws/sessions/{sid}?role=host&pin={HOST_PIN}") as ws_s:
        ws_s.receive_json()
        ws_s.receive_json()

        assert client.put(
            f"/api/sessions/{sid}/responses",
            json={"participant_id": pid1, "question_id": "q2", "choice_ids": ["m1", "m2"]},
        ).status_code == 200
        ws_s.receive_json()

        assert client.put(
            f"/api/sessions/{sid}/responses",
            json={"participant_id": pid2, "question_id": "q2", "choice_ids": ["m2", "m3"]},
        ).status_code == 200
        st_multi = ws_s.receive_json()
        assert st_multi["data"]["answered_count"] == 2
        assert st_multi["data"]["results"]["choice_counts"] == [
            {"choice_id": "m1", "label": "SQLite", "count": 1},
            {"choice_id": "m2", "label": "FastAPI", "count": 2},
            {"choice_id": "m3", "label": "Docker", "count": 1},
        ]

        # Move to q3 (free_text)
        assert client.post(f"/api/sessions/{sid}/next", headers=HOST_HEADERS).status_code == 200
        ws_s.receive_json()  # session_updated
        ws_s.receive_json()  # stats_updated (empty)

        assert client.put(
            f"/api/sessions/{sid}/responses",
            json={"participant_id": pid1, "question_id": "q3", "answer_text": "Loved it!"},
        ).status_code == 200
        st_text = ws_s.receive_json()
        assert st_text["data"]["answered_count"] == 1
        assert st_text["data"]["results"]["choice_counts"] == []
        assert st_text["data"]["results"]["free_text_answers"] == ["Loved it!"]


# --- Group D: Edge Cases, Isolation & Memory Safety (TC-09 to TC-12) ---


def test_latecomer_and_screen_receive_current_state_and_stats_on_connect(client: TestClient) -> None:
    sid = _create_session(client)
    pid = _join(client, sid, age=23)
    assert client.post(f"/api/sessions/{sid}/start", headers=HOST_HEADERS).status_code == 200
    assert client.put(
        f"/api/sessions/{sid}/responses",
        json={"participant_id": pid, "question_id": "q1", "choice_ids": ["c1"]},
    ).status_code == 200

    with client.websocket_connect(f"/ws/sessions/{sid}?role=screen") as ws_s:
        ev1 = ws_s.receive_json()
        ev2 = ws_s.receive_json()
        assert ev1["event"] == "session_updated"
        assert ev1["data"]["current_question_id"] == "q1"
        assert ev2["event"] == "stats_updated"
        assert ev2["data"]["total_participants"] == 1
        assert ev2["data"]["answered_count"] == 1


def test_broadcasts_are_isolated_per_session(client: TestClient) -> None:
    sid1 = _create_session(client, title="Room 1")
    sid2 = _create_session(client, title="Room 2")

    with (
        client.websocket_connect(f"/ws/sessions/{sid1}?role=participant") as ws1,
        client.websocket_connect(f"/ws/sessions/{sid2}?role=participant") as ws2,
    ):
        ws1.receive_json()
        ws2.receive_json()

        # Start Room 1 only
        assert client.post(f"/api/sessions/{sid1}/start", headers=HOST_HEADERS).status_code == 200
        assert ws1.receive_json()["data"]["status"] == "IN_PROGRESS"

        # Start Room 2 and verify ws2's very first post-initial message is Room 2's own start
        assert client.post(f"/api/sessions/{sid2}/start", headers=HOST_HEADERS).status_code == 200
        ev2 = ws2.receive_json()
        assert ev2["data"]["id"] == sid2
        assert ev2["data"]["status"] == "IN_PROGRESS"


def test_disconnect_cleans_up_manager_and_allows_reconnect(client: TestClient) -> None:
    sid = _create_session(client)
    manager = client.app.state.ws_manager

    with client.websocket_connect(f"/ws/sessions/{sid}?role=participant") as ws1:
        ws1.receive_json()
        assert manager.active_connection_count(sid) == 1

    assert manager.active_connection_count(sid) == 0

    # Reconnect cleanly and receive live broadcast
    with client.websocket_connect(f"/ws/sessions/{sid}?role=participant") as ws2:
        ws2.receive_json()
        assert manager.active_connection_count(sid) == 1
        assert client.post(f"/api/sessions/{sid}/start", headers=HOST_HEADERS).status_code == 200
        assert ws2.receive_json()["data"]["status"] == "IN_PROGRESS"

    assert manager.active_connection_count(sid) == 0


def test_dead_socket_during_broadcast_is_removed_without_breaking_healthy_clients(client: TestClient) -> None:
    sid = _create_session(client)
    manager = client.app.state.ws_manager

    class _BrokenWebSocket:
        async def send_json(self, _payload: dict) -> None:
            raise RuntimeError("Simulated broken pipe")

    broken_ws = _BrokenWebSocket()

    with client.websocket_connect(f"/ws/sessions/{sid}?role=participant") as healthy_ws:
        healthy_ws.receive_json()
        # Inject broken socket directly into manager for the same session & role
        asyncio.run(manager.connect(sid, "participant", broken_ws))
        assert manager.active_connection_count(sid) == 2

        # Trigger broadcast via HTTP /start -> must succeed (200), clean up broken_ws, and deliver to healthy_ws
        res = client.post(f"/api/sessions/{sid}/start", headers=HOST_HEADERS)
        assert res.status_code == 200
        ev = healthy_ws.receive_json()
        assert ev["event"] == "session_updated"
        assert ev["data"]["status"] == "IN_PROGRESS"
        assert manager.active_connection_count(sid) == 1
