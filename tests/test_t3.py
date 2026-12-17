"""Automated test suite for T3: Participant Flow & Response API."""

from pathlib import Path
import sqlite3

from fastapi.testclient import TestClient
import pytest

from app.config import Settings
from app.database.db import init_db
from app.main import create_app

HOST_PIN = "secret-workshop-pin"
HOST_HEADERS = {"X-Host-Pin": HOST_PIN}


def _seed_t3_question_set(db_path: Path, set_id: str = "set_t3") -> None:
    """Seed a 3-question set covering single_choice, multi_select, and free_text."""
    conn = init_db(db_path)
    try:
        with conn:
            conn.execute(
                "INSERT INTO question_sets (id, name, created_at) VALUES (?, ?, ?)",
                (set_id, "T3 Full Types Set", "2026-12-19T00:00:00+00:00"),
            )
            conn.execute(
                """
                INSERT INTO questions (id, question_set_id, order_index, type, text, image_path)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                ("q1", set_id, 1, "single_choice", "Pick one option", None),
            )
            for idx, (cid, label) in enumerate([("c1", "Option A"), ("c2", "Option B")], start=1):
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
                ("q2", set_id, 2, "multi_select", "Pick multiple options", None),
            )
            for idx, (cid, label) in enumerate([("m1", "Fast"), ("m2", "Reliable"), ("m3", "Simple")], start=1):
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
                ("q3", set_id, 3, "free_text", "Share your thoughts", None),
            )
    finally:
        conn.close()


@pytest.fixture()
def env(tmp_path: Path) -> tuple[TestClient, Path]:
    """Create an isolated FastAPI TestClient backed by a temp SQLite DB."""
    db_path = tmp_path / "workshop.db"
    static_dir = tmp_path / "static"
    static_dir.mkdir()
    _seed_t3_question_set(db_path)

    settings = Settings(db_path=db_path, static_dir=static_dir, host_pin=HOST_PIN)
    app = create_app(settings)
    with TestClient(app) as client:
        yield client, db_path


def _create_session(client: TestClient, title: str = "T3 Workshop") -> str:
    res = client.post(
        "/api/sessions",
        json={"question_set_id": "set_t3", "title": title},
        headers=HOST_HEADERS,
    )
    assert res.status_code == 201
    return res.json()["id"]


def _join(client: TestClient, session_id: str, age: int = 20) -> dict:
    res = client.post(f"/api/sessions/{session_id}/join", json={"age": age})
    assert res.status_code == 201
    return res.json()


# --- Group A: Anonymous Join (TC-01 to TC-05) ---


def test_join_in_lobby_persists_participant(env: tuple[TestClient, Path]) -> None:
    client, db_path = env
    sid = _create_session(client)

    res = client.post(f"/api/sessions/{sid}/join", json={"age": 20})
    assert res.status_code == 201
    body = res.json()
    assert body["participant_id"]
    assert body["session_id"] == sid
    assert body["age"] == 20
    assert body["created_at"]

    conn = sqlite3.connect(db_path)
    try:
        row = conn.execute(
            "SELECT id, session_id, age FROM participants WHERE id = ?",
            (body["participant_id"],),
        ).fetchone()
    finally:
        conn.close()
    assert row == (body["participant_id"], sid, 20)


def test_join_stores_the_nickname_trimmed(env: tuple[TestClient, Path]) -> None:
    client, db_path = env
    sid = _create_session(client)

    res = client.post(f"/api/sessions/{sid}/join", json={"age": 30, "nickname": "  ลุงชัย "})
    assert res.status_code == 201
    assert res.json()["nickname"] == "ลุงชัย"
    conn = sqlite3.connect(db_path)
    try:
        row = conn.execute("SELECT nickname FROM participants WHERE id = ?", (res.json()["participant_id"],)).fetchone()
    finally:
        conn.close()
    assert row == ("ลุงชัย",)


def test_blank_nickname_is_stored_as_null(env: tuple[TestClient, Path]) -> None:
    client, _ = env
    sid = _create_session(client)

    res = client.post(f"/api/sessions/{sid}/join", json={"age": 30, "nickname": "   "})
    assert res.status_code == 201
    assert res.json()["nickname"] is None
    assert client.post(f"/api/sessions/{sid}/join", json={"age": 30, "nickname": "ก" * 31}).status_code == 422


def test_latecomer_can_join_in_progress_session(env: tuple[TestClient, Path]) -> None:
    client, _ = env
    sid = _create_session(client)
    assert client.post(f"/api/sessions/{sid}/start", headers=HOST_HEADERS).status_code == 200

    res = client.post(f"/api/sessions/{sid}/join", json={"age": 25})
    assert res.status_code == 201
    assert res.json()["session_id"] == sid


def test_join_ended_session_returns_409(env: tuple[TestClient, Path]) -> None:
    client, _ = env
    sid = _create_session(client)
    assert client.post(f"/api/sessions/{sid}/end", headers=HOST_HEADERS).status_code == 200

    res = client.post(f"/api/sessions/{sid}/join", json={"age": 20})
    assert res.status_code == 409


def test_join_unknown_session_returns_404(env: tuple[TestClient, Path]) -> None:
    client, _ = env
    res = client.post("/api/sessions/no-such-session/join", json={"age": 20})
    assert res.status_code == 404


@pytest.mark.parametrize("bad_age", [0, -5, 120, 999, "twenty", None])
def test_join_invalid_age_returns_422(env: tuple[TestClient, Path], bad_age: object) -> None:
    client, _ = env
    sid = _create_session(client)
    res = client.post(f"/api/sessions/{sid}/join", json={"age": bad_age})
    assert res.status_code == 422


# --- Group B: Reconnect & Anti-Bias State (TC-06 to TC-09) ---


def test_get_participant_state_in_lobby(env: tuple[TestClient, Path]) -> None:
    client, _ = env
    sid = _create_session(client)
    p = _join(client, sid, age=21)

    res = client.get(f"/api/sessions/{sid}/participants/{p['participant_id']}")
    assert res.status_code == 200
    body = res.json()
    assert body["participant"]["participant_id"] == p["participant_id"]
    assert body["session"]["status"] == "LOBBY"
    assert body["session"]["current_question"] is None
    assert body["my_response"] is None


def test_get_participant_state_restores_own_response_on_reconnect(env: tuple[TestClient, Path]) -> None:
    client, _ = env
    sid = _create_session(client)
    p = _join(client, sid, age=22)
    assert client.post(f"/api/sessions/{sid}/start", headers=HOST_HEADERS).status_code == 200

    put_res = client.put(
        f"/api/sessions/{sid}/responses",
        json={"participant_id": p["participant_id"], "question_id": "q1", "choice_ids": ["c1"]},
    )
    assert put_res.status_code == 200

    state_res = client.get(f"/api/sessions/{sid}/participants/{p['participant_id']}")
    assert state_res.status_code == 200
    body = state_res.json()
    assert body["session"]["current_question_id"] == "q1"
    assert body["my_response"]["question_id"] == "q1"
    assert body["my_response"]["choice_ids"] == ["c1"]
    assert body["my_response"]["answer_text"] is None


def test_get_participant_state_enforces_anti_bias_isolation(env: tuple[TestClient, Path]) -> None:
    client, _ = env
    sid = _create_session(client)
    p_a = _join(client, sid, age=20)
    p_b = _join(client, sid, age=21)
    assert client.post(f"/api/sessions/{sid}/start", headers=HOST_HEADERS).status_code == 200

    assert client.put(
        f"/api/sessions/{sid}/responses",
        json={"participant_id": p_a["participant_id"], "question_id": "q1", "choice_ids": ["c1"]},
    ).status_code == 200

    res_b = client.get(f"/api/sessions/{sid}/participants/{p_b['participant_id']}")
    assert res_b.status_code == 200
    body_b = res_b.json()
    assert body_b["my_response"] is None
    assert body_b["my_follow_up_responses"] == []  # only this participant's own follow-up answers
    assert set(body_b.keys()) == {"participant", "session", "my_response", "my_follow_up_responses", "my_previous_choice_ids",
                                 "my_routine_choice_id", "my_prefill"}  # my_prefill: only their own earlier answer


def test_get_participant_state_rejects_unknown_or_cross_session_participant(env: tuple[TestClient, Path]) -> None:
    client, _ = env
    sid1 = _create_session(client, title="Room 1")
    sid2 = _create_session(client, title="Room 2")
    p1 = _join(client, sid1, age=19)

    assert client.get(f"/api/sessions/{sid1}/participants/nonexistent").status_code == 404
    assert client.get(f"/api/sessions/{sid2}/participants/{p1['participant_id']}").status_code == 404
    assert client.get(f"/api/sessions/no-such-room/participants/{p1['participant_id']}").status_code == 404


# --- Group C: Submit, Overwrite & Clear Responses (TC-10 to TC-14) ---


def test_single_choice_submit_and_overwrite_atomically(env: tuple[TestClient, Path]) -> None:
    client, db_path = env
    sid = _create_session(client)
    p = _join(client, sid)
    assert client.post(f"/api/sessions/{sid}/start", headers=HOST_HEADERS).status_code == 200

    res1 = client.put(
        f"/api/sessions/{sid}/responses",
        json={"participant_id": p["participant_id"], "question_id": "q1", "choice_ids": ["c1"]},
    )
    assert res1.status_code == 200
    assert res1.json()["my_response"]["choice_ids"] == ["c1"]

    res2 = client.put(
        f"/api/sessions/{sid}/responses",
        json={"participant_id": p["participant_id"], "question_id": "q1", "choice_ids": ["c2"]},
    )
    assert res2.status_code == 200
    assert res2.json()["my_response"]["choice_ids"] == ["c2"]

    conn = sqlite3.connect(db_path)
    try:
        resp_count = conn.execute("SELECT COUNT(*) FROM responses").fetchone()[0]
        choice_rows = conn.execute("SELECT choice_id FROM response_choices").fetchall()
    finally:
        conn.close()
    assert resp_count == 1
    assert choice_rows == [("c2",)]


def test_multi_select_submit_and_overwrite(env: tuple[TestClient, Path]) -> None:
    client, _ = env
    sid = _create_session(client)
    p = _join(client, sid)
    assert client.post(f"/api/sessions/{sid}/start", headers=HOST_HEADERS).status_code == 200
    assert client.post(f"/api/sessions/{sid}/next", headers=HOST_HEADERS).status_code == 200

    res1 = client.put(
        f"/api/sessions/{sid}/responses",
        json={"participant_id": p["participant_id"], "question_id": "q2", "choice_ids": ["m1", "m3"]},
    )
    assert res1.status_code == 200
    assert set(res1.json()["my_response"]["choice_ids"]) == {"m1", "m3"}

    res2 = client.put(
        f"/api/sessions/{sid}/responses",
        json={"participant_id": p["participant_id"], "question_id": "q2", "choice_ids": ["m2"]},
    )
    assert res2.status_code == 200
    assert res2.json()["my_response"]["choice_ids"] == ["m2"]


def test_free_text_submit_and_overwrite_trims_whitespace(env: tuple[TestClient, Path]) -> None:
    client, _ = env
    sid = _create_session(client)
    p = _join(client, sid)
    assert client.post(f"/api/sessions/{sid}/start", headers=HOST_HEADERS).status_code == 200
    assert client.post(f"/api/sessions/{sid}/next", headers=HOST_HEADERS).status_code == 200
    assert client.post(f"/api/sessions/{sid}/next", headers=HOST_HEADERS).status_code == 200

    res1 = client.put(
        f"/api/sessions/{sid}/responses",
        json={"participant_id": p["participant_id"], "question_id": "q3", "answer_text": "  Great workshop!  "},
    )
    assert res1.status_code == 200
    assert res1.json()["my_response"]["answer_text"] == "Great workshop!"
    assert res1.json()["my_response"]["choice_ids"] == []

    res2 = client.put(
        f"/api/sessions/{sid}/responses",
        json={"participant_id": p["participant_id"], "question_id": "q3", "answer_text": "Updated thought"},
    )
    assert res2.status_code == 200
    assert res2.json()["my_response"]["answer_text"] == "Updated thought"


def test_clear_response_deletes_row_and_returns_null(env: tuple[TestClient, Path]) -> None:
    client, db_path = env
    sid = _create_session(client)
    p = _join(client, sid)
    assert client.post(f"/api/sessions/{sid}/start", headers=HOST_HEADERS).status_code == 200

    # Save choice, then clear with empty list
    assert client.put(
        f"/api/sessions/{sid}/responses",
        json={"participant_id": p["participant_id"], "question_id": "q1", "choice_ids": ["c1"]},
    ).status_code == 200

    clear_res = client.put(
        f"/api/sessions/{sid}/responses",
        json={"participant_id": p["participant_id"], "question_id": "q1", "choice_ids": []},
    )
    assert clear_res.status_code == 200
    assert clear_res.json()["my_response"] is None

    conn = sqlite3.connect(db_path)
    try:
        resp_count = conn.execute("SELECT COUNT(*) FROM responses").fetchone()[0]
        choice_count = conn.execute("SELECT COUNT(*) FROM response_choices").fetchone()[0]
    finally:
        conn.close()
    assert resp_count == 0
    assert choice_count == 0

    # Also test clearing free_text with whitespace-only string
    assert client.post(f"/api/sessions/{sid}/next", headers=HOST_HEADERS).status_code == 200
    assert client.post(f"/api/sessions/{sid}/next", headers=HOST_HEADERS).status_code == 200
    assert client.put(
        f"/api/sessions/{sid}/responses",
        json={"participant_id": p["participant_id"], "question_id": "q3", "answer_text": "Hello"},
    ).status_code == 200
    clear_text = client.put(
        f"/api/sessions/{sid}/responses",
        json={"participant_id": p["participant_id"], "question_id": "q3", "answer_text": "   "},
    )
    assert clear_text.status_code == 200
    assert clear_text.json()["my_response"] is None


def test_put_response_is_idempotent(env: tuple[TestClient, Path]) -> None:
    client, db_path = env
    sid = _create_session(client)
    p = _join(client, sid)
    assert client.post(f"/api/sessions/{sid}/start", headers=HOST_HEADERS).status_code == 200

    payload = {"participant_id": p["participant_id"], "question_id": "q1", "choice_ids": ["c1"]}
    for _ in range(3):
        res = client.put(f"/api/sessions/{sid}/responses", json=payload)
        assert res.status_code == 200
        assert res.json()["my_response"]["choice_ids"] == ["c1"]

    conn = sqlite3.connect(db_path)
    try:
        resp_count = conn.execute("SELECT COUNT(*) FROM responses").fetchone()[0]
    finally:
        conn.close()
    assert resp_count == 1


# --- Group D: Guards & Validation Edge Cases (TC-15 to TC-20) ---


def test_submit_in_lobby_or_ended_returns_409(env: tuple[TestClient, Path]) -> None:
    client, _ = env
    sid = _create_session(client)
    p = _join(client, sid)

    res_lobby = client.put(
        f"/api/sessions/{sid}/responses",
        json={"participant_id": p["participant_id"], "question_id": "q1", "choice_ids": ["c1"]},
    )
    assert res_lobby.status_code == 409

    assert client.post(f"/api/sessions/{sid}/start", headers=HOST_HEADERS).status_code == 200
    assert client.post(f"/api/sessions/{sid}/end", headers=HOST_HEADERS).status_code == 200

    res_ended = client.put(
        f"/api/sessions/{sid}/responses",
        json={"participant_id": p["participant_id"], "question_id": "q1", "choice_ids": ["c1"]},
    )
    assert res_ended.status_code == 409


def test_submit_for_non_current_question_returns_409(env: tuple[TestClient, Path]) -> None:
    client, _ = env
    sid = _create_session(client)
    p = _join(client, sid)
    assert client.post(f"/api/sessions/{sid}/start", headers=HOST_HEADERS).status_code == 200

    # Currently on q1, try to answer q2 (skip ahead)
    res_skip = client.put(
        f"/api/sessions/{sid}/responses",
        json={"participant_id": p["participant_id"], "question_id": "q2", "choice_ids": ["m1"]},
    )
    assert res_skip.status_code == 409

    # Move to q2, try to edit q1
    assert client.post(f"/api/sessions/{sid}/next", headers=HOST_HEADERS).status_code == 200
    res_past = client.put(
        f"/api/sessions/{sid}/responses",
        json={"participant_id": p["participant_id"], "question_id": "q1", "choice_ids": ["c1"]},
    )
    assert res_past.status_code == 409


def test_submit_or_edit_locked_question_returns_409_even_after_prev(env: tuple[TestClient, Path]) -> None:
    client, _ = env
    sid = _create_session(client)
    p = _join(client, sid)
    assert client.post(f"/api/sessions/{sid}/start", headers=HOST_HEADERS).status_code == 200

    # Answer q1 before lock
    assert client.put(
        f"/api/sessions/{sid}/responses",
        json={"participant_id": p["participant_id"], "question_id": "q1", "choice_ids": ["c1"]},
    ).status_code == 200

    # Host locks q1
    assert client.post(f"/api/sessions/{sid}/lock", headers=HOST_HEADERS).status_code == 200

    # Attempt to overwrite q1 -> 409
    res_locked = client.put(
        f"/api/sessions/{sid}/responses",
        json={"participant_id": p["participant_id"], "question_id": "q1", "choice_ids": ["c2"]},
    )
    assert res_locked.status_code == 409

    # Host goes /next then /prev back to q1 -> still locked -> 409
    assert client.post(f"/api/sessions/{sid}/next", headers=HOST_HEADERS).status_code == 200
    assert client.post(f"/api/sessions/{sid}/prev", headers=HOST_HEADERS).status_code == 200
    res_prev_locked = client.put(
        f"/api/sessions/{sid}/responses",
        json={"participant_id": p["participant_id"], "question_id": "q1", "choice_ids": ["c2"]},
    )
    assert res_prev_locked.status_code == 409

    # Original answer c1 must still be intact
    state = client.get(f"/api/sessions/{sid}/participants/{p['participant_id']}").json()
    assert state["my_response"]["choice_ids"] == ["c1"]


def test_submit_rejects_unknown_or_cross_session_participant(env: tuple[TestClient, Path]) -> None:
    client, _ = env
    sid1 = _create_session(client, title="Room 1")
    sid2 = _create_session(client, title="Room 2")
    p1 = _join(client, sid1)
    assert client.post(f"/api/sessions/{sid2}/start", headers=HOST_HEADERS).status_code == 200

    res_unknown = client.put(
        f"/api/sessions/{sid2}/responses",
        json={"participant_id": "ghost", "question_id": "q1", "choice_ids": ["c1"]},
    )
    assert res_unknown.status_code == 404

    res_cross = client.put(
        f"/api/sessions/{sid2}/responses",
        json={"participant_id": p1["participant_id"], "question_id": "q1", "choice_ids": ["c1"]},
    )
    assert res_cross.status_code == 404


def test_submit_type_mismatch_returns_422(env: tuple[TestClient, Path]) -> None:
    client, _ = env
    sid = _create_session(client)
    p = _join(client, sid)
    assert client.post(f"/api/sessions/{sid}/start", headers=HOST_HEADERS).status_code == 200

    # q1 is single_choice: >1 choice or non-empty text must fail with 422
    assert client.put(
        f"/api/sessions/{sid}/responses",
        json={"participant_id": p["participant_id"], "question_id": "q1", "choice_ids": ["c1", "c2"]},
    ).status_code == 422
    assert client.put(
        f"/api/sessions/{sid}/responses",
        json={"participant_id": p["participant_id"], "question_id": "q1", "answer_text": "not allowed"},
    ).status_code == 422

    # q2 is multi_select: duplicate choices must fail with 422; typed text is its "อื่น ๆ" and is accepted
    assert client.post(f"/api/sessions/{sid}/next", headers=HOST_HEADERS).status_code == 200
    assert client.put(
        f"/api/sessions/{sid}/responses",
        json={"participant_id": p["participant_id"], "question_id": "q2", "choice_ids": ["m1", "m1"]},
    ).status_code == 422
    assert client.put(
        f"/api/sessions/{sid}/responses",
        json={"participant_id": p["participant_id"], "question_id": "q2", "answer_text": "อื่น ๆ ที่พิมพ์เอง"},
    ).status_code == 200

    # q3 is free_text: non-empty choice_ids must fail with 422
    assert client.post(f"/api/sessions/{sid}/next", headers=HOST_HEADERS).status_code == 200
    assert client.put(
        f"/api/sessions/{sid}/responses",
        json={"participant_id": p["participant_id"], "question_id": "q3", "choice_ids": ["c1"], "answer_text": "hi"},
    ).status_code == 422


def test_submit_invalid_choice_id_returns_422_without_corrupting_saved_answer(env: tuple[TestClient, Path]) -> None:
    client, _ = env
    sid = _create_session(client)
    p = _join(client, sid)
    assert client.post(f"/api/sessions/{sid}/start", headers=HOST_HEADERS).status_code == 200

    # Save valid c1 first
    assert client.put(
        f"/api/sessions/{sid}/responses",
        json={"participant_id": p["participant_id"], "question_id": "q1", "choice_ids": ["c1"]},
    ).status_code == 200

    # Submit fake choice or choice from q2 ("m1") -> 422
    assert client.put(
        f"/api/sessions/{sid}/responses",
        json={"participant_id": p["participant_id"], "question_id": "q1", "choice_ids": ["fake"]},
    ).status_code == 422
    assert client.put(
        f"/api/sessions/{sid}/responses",
        json={"participant_id": p["participant_id"], "question_id": "q1", "choice_ids": ["m1"]},
    ).status_code == 422

    # Previously saved c1 must remain untouched
    state = client.get(f"/api/sessions/{sid}/participants/{p['participant_id']}").json()
    assert state["my_response"]["choice_ids"] == ["c1"]
