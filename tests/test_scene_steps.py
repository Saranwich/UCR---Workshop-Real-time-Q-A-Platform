"""Scene steps, step jumping and session groups (#16)."""

import json
from pathlib import Path
import sqlite3

from fastapi.testclient import TestClient
import pytest

from app.config import Settings
from app.database.db import init_db
from app.main import create_app
import manage_db

HOST = {"X-Host-Pin": "pin"}
SCHEMA = (Path(__file__).resolve().parents[1] / "schema.sql").read_text(encoding="utf-8")

LINEUP = {
    "id": "lineup", "name": "Lineup",
    "questions": [
        {"id": "s_intro", "type": "scene", "text": "Our community", "url": "/static/scenes/example.html?room={group}&scene=today"},
        {"id": "q_go", "type": "single_choice", "text": "Go?", "choices": [{"id": "go", "label": "Go"}, {"id": "stay", "label": "Stay"}],
         "follow_ups": [{"id": "f_when", "type": "free_text", "text": "When?", "show_if": ["go"]}]},
        {"id": "s_hot", "type": "scene", "text": "Hotter", "url": "/static/scenes/example.html?room={group}&scene=hot"},
        {"id": "q_where", "type": "single_choice", "text": "Where?", "choices": [{"id": "home", "label": "Home"}, {"id": "cool", "label": "Cool room"}]},
    ],
}


def _write(path: Path, data: dict) -> Path:
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


@pytest.fixture
def client(tmp_path: Path):
    db_path = tmp_path / "w.db"
    conn = manage_db.init_db(db_path)
    manage_db.import_question_set_from_json(conn, _write(tmp_path / "lineup.json", LINEUP))
    conn.close()
    with TestClient(create_app(Settings(db_path=db_path, static_dir=tmp_path, host_pin="pin"))) as c:
        yield c


def _session(client: TestClient, group: str | None = "lf") -> str:
    body = {"question_set_id": "lineup", "title": "T"} | ({"group_code": group} if group else {})
    res = client.post("/api/sessions", json=body, headers=HOST)
    assert res.status_code == 201, res.text
    return res.json()["id"]


def test_next_walks_scenes_and_questions_in_order(client: TestClient) -> None:
    sid = _session(client)
    seen = [client.post(f"/api/sessions/{sid}/start", headers=HOST).json()]
    for _ in range(3):
        seen.append(client.post(f"/api/sessions/{sid}/next", headers=HOST).json())
    assert [s["current_question"]["id"] for s in seen] == ["s_intro", "q_go", "s_hot", "q_where"]
    assert [s["current_question"]["type"] for s in seen] == ["scene", "single_choice", "scene", "single_choice"]
    assert seen[0]["current_question"]["choices"] == [] and seen[1]["current_question"]["scene_url"] is None
    assert seen[0]["total_questions"] == 4 and seen[0]["group_code"] == "lf"


@pytest.mark.parametrize(("group", "room"), [("lf", "room=lf&"), ("krt", "room=krt&"), ("agency", "room=agency&"), (None, "room=&")])
def test_scene_link_names_the_session_group(client: TestClient, group: str | None, room: str) -> None:
    sid = _session(client, group)
    state = client.post(f"/api/sessions/{sid}/start", headers=HOST).json()
    assert state["current_question"]["scene_url"] == f"/static/scenes/example.html?{room}scene=today"


def test_unknown_group_is_rejected(client: TestClient) -> None:
    res = client.post("/api/sessions", json={"question_set_id": "lineup", "title": "T", "group_code": "zz"}, headers=HOST)
    assert res.status_code == 422


def test_scene_step_takes_no_answers_lock_or_results(client: TestClient) -> None:
    sid = _session(client)
    client.post(f"/api/sessions/{sid}/start", headers=HOST)
    pid = client.post(f"/api/sessions/{sid}/join", json={"age": 40}).json()["participant_id"]
    res = client.put(f"/api/sessions/{sid}/responses", json={"participant_id": pid, "question_id": "s_intro", "choice_ids": []})
    assert res.status_code == 409
    assert client.post(f"/api/sessions/{sid}/lock", headers=HOST).status_code == 409
    with client.websocket_connect(f"/ws/sessions/{sid}?role=host&pin=pin") as ws:
        stats = next(m["data"] for m in (ws.receive_json(), ws.receive_json()) if m["event"] == "stats_updated")
    assert stats["current_question_id"] == "s_intro" and stats["results"] is None and stats["is_complete"] is False


def test_jump_back_to_a_scene_and_return(client: TestClient) -> None:
    sid = _session(client)
    client.post(f"/api/sessions/{sid}/start", headers=HOST)
    for _ in range(3):
        client.post(f"/api/sessions/{sid}/next", headers=HOST)
    back = client.post(f"/api/sessions/{sid}/jump", json={"question_id": "s_intro"}, headers=HOST)
    assert back.status_code == 200 and back.json()["current_question_index"] == 1
    again = client.post(f"/api/sessions/{sid}/jump", json={"question_id": "q_where"}, headers=HOST).json()
    assert again["current_question_id"] == "q_where" and again["current_question_index"] == 4


@pytest.mark.parametrize("target", ["f_when", "nope"])
def test_jump_only_to_steps_of_the_lineup(client: TestClient, target: str) -> None:
    sid = _session(client)
    client.post(f"/api/sessions/{sid}/start", headers=HOST)
    assert client.post(f"/api/sessions/{sid}/jump", json={"question_id": target}, headers=HOST).status_code == 409


def test_jump_and_steps_need_the_host_pin(client: TestClient) -> None:
    sid = _session(client)
    client.post(f"/api/sessions/{sid}/start", headers=HOST)
    assert client.post(f"/api/sessions/{sid}/jump", json={"question_id": "q_go"}).status_code == 401
    assert client.get(f"/api/sessions/{sid}/steps").status_code == 401
    steps = client.get(f"/api/sessions/{sid}/steps", headers=HOST).json()
    assert [(s["index"], s["id"], s["type"]) for s in steps] == [
        (1, "s_intro", "scene"), (2, "q_go", "single_choice"), (3, "s_hot", "scene"), (4, "q_where", "single_choice")]


def test_answers_stay_locked_after_jumping_back(client: TestClient) -> None:
    sid = _session(client)
    client.post(f"/api/sessions/{sid}/start", headers=HOST)
    client.post(f"/api/sessions/{sid}/next", headers=HOST)
    pid = client.post(f"/api/sessions/{sid}/join", json={"age": 40}).json()["participant_id"]
    answer = {"participant_id": pid, "question_id": "q_go", "choice_ids": ["go"]}
    assert client.put(f"/api/sessions/{sid}/responses", json=answer).status_code == 200
    client.post(f"/api/sessions/{sid}/lock", headers=HOST)
    client.post(f"/api/sessions/{sid}/next", headers=HOST)
    state = client.post(f"/api/sessions/{sid}/jump", json={"question_id": "q_go"}, headers=HOST).json()
    assert state["is_current_question_locked"] is True
    assert client.put(f"/api/sessions/{sid}/responses", json=answer | {"choice_ids": ["stay"]}).status_code == 409
    mine = client.get(f"/api/sessions/{sid}/participants/{pid}").json()
    assert mine["my_response"]["choice_ids"] == ["go"]


def test_summary_numbers_question_steps_only(client: TestClient) -> None:
    sid = _session(client)
    client.post(f"/api/sessions/{sid}/start", headers=HOST)
    for _ in range(3):
        client.post(f"/api/sessions/{sid}/next", headers=HOST)
        if client.get(f"/api/sessions/{sid}").json()["current_question"]["type"] != "scene":
            client.post(f"/api/sessions/{sid}/lock", headers=HOST)
    summary = client.get(f"/api/sessions/{sid}/summary").json()
    assert [(q["index"], q["question_id"]) for q in summary["questions"]] == [(1, "q_go"), (2, "q_where")]


@pytest.mark.parametrize(
    ("step", "message"),
    [
        ({"id": "s", "type": "scene", "text": "S"}, "need a 'url'"),
        ({"id": "s", "type": "scene", "text": "S", "url": "/x", "choices": [{"id": "a", "label": "A"}]}, "cannot have choices"),
        ({"id": "q", "type": "free_text", "text": "Q", "url": "/x"}, "only scene steps"),
        ({"id": "q", "type": "single_choice", "text": "Q", "choices": [{"id": "a", "label": "A"}],
          "follow_ups": [{"id": "f", "type": "scene", "text": "S", "url": "/x", "show_if": ["a"]}]}, "cannot be a scene"),
    ],
)
def test_import_rejects_bad_scene_steps(tmp_path: Path, step: dict, message: str) -> None:
    conn = manage_db.init_db(tmp_path / "w.db")
    with pytest.raises(ValueError, match=message):
        manage_db.import_question_set_from_json(conn, _write(tmp_path / "bad.json", {"id": "b", "name": "B", "questions": [step]}))
    assert conn.execute("SELECT COUNT(*) FROM question_sets").fetchone()[0] == 0
    conn.close()


def test_database_from_before_scene_steps_keeps_its_data(tmp_path: Path) -> None:
    old_schema = (
        SCHEMA.replace("'free_text', 'scene')", "'free_text')")
        .replace("    scene_url TEXT,\n", "")
        .replace("    group_code TEXT CHECK (group_code IN ('lf', 'krt', 'agency')),\n", "")
    )
    assert "scene_url TEXT" not in old_schema and "group_code" not in old_schema
    db_path = tmp_path / "old.db"
    with sqlite3.connect(db_path) as old:
        old.execute("PRAGMA foreign_keys = ON")
        old.executescript(old_schema)
        old.execute("INSERT INTO question_sets VALUES ('s', 'S', 't')")
        old.execute("INSERT INTO questions (id, question_set_id, order_index, type, text) VALUES ('q', 's', 1, 'single_choice', 'Q')")
        old.execute("INSERT INTO questions (id, question_set_id, order_index, type, text, parent_question_id) VALUES ('f', 's', 2, 'free_text', 'F', 'q')")
        old.execute("INSERT INTO choices (question_id, id, order_index, label) VALUES ('q', 'a', 1, 'A')")
        old.execute("INSERT INTO follow_up_triggers VALUES ('f', 'q', 'a')")
        old.execute("INSERT INTO sessions (id, question_set_id, title, status, current_question_id, updated_at) VALUES ('x', 's', 'X', 'IN_PROGRESS', 'q', 't')")
        old.execute("INSERT INTO session_locked_questions VALUES ('x', 'q', 't')")
        old.execute("INSERT INTO participants (id, session_id, age, created_at) VALUES ('p', 'x', 30, 't')")
        old.execute("INSERT INTO responses (session_id, participant_id, question_id, updated_at) VALUES ('x', 'p', 'q', 't')")
        old.execute("INSERT INTO response_choices VALUES (1, 'q', 'a')")

    conn = init_db(db_path)
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    assert conn.execute("SELECT id, parent_question_id, scene_url FROM questions ORDER BY id").fetchall() == [("f", "q", None), ("q", None, None)]
    assert conn.execute("SELECT current_question_id, group_code FROM sessions").fetchall() == [("q", None)]
    assert conn.execute("SELECT choice_id FROM response_choices").fetchall() == [("a",)]
    assert conn.execute("SELECT * FROM follow_up_triggers").fetchall() == [("f", "q", "a")]
    conn.execute("INSERT INTO questions (id, question_set_id, order_index, type, text, scene_url) VALUES ('sc', 's', 3, 'scene', 'S', '/x')")
    conn.commit()
    conn.close()
    manage_db.init_db(db_path).close()  # second run, other entry point: no-op


def test_scenes_lists_the_lineup_scene_links_for_the_screen(client: TestClient) -> None:
    sid = _session(client, "krt")
    res = client.get(f"/api/sessions/{sid}/scenes")  # public: the big screen loads them ahead
    assert res.status_code == 200
    steps = client.get(f"/api/sessions/{sid}/steps", headers=HOST).json()
    expected = [s["scene_url"].replace("{group}", "krt") for s in steps if s["type"] == "scene"]
    assert res.json() == list(dict.fromkeys(expected)) and res.json()
    assert client.get("/api/sessions/nope/scenes").status_code == 404
