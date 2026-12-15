"""Hazard levels: a question compared with the previous level, "why did you move?" follow-ups asked only of
people whose answer changed, and the count of people who changed."""

import json
from pathlib import Path
import sqlite3

from fastapi.testclient import TestClient
import pytest

from app.config import Settings
from app.database.db import init_db
import manage_db
from app.main import create_app

HOST_PIN = "pin"
HOST_HEADERS = {"X-Host-Pin": HOST_PIN}
PLACES = [{"id": "home", "label": "อยู่บ้าน"}, {"id": "park", "label": "ไปนั่งสวนหย่อม"}, {"id": "center", "label": "ไปศูนย์ชุมชน"}]
LEVELS = {
    "id": "levels",
    "name": "Levels",
    "questions": [
        {"id": "l1", "type": "single_choice", "text": "Level 1", "choices": PLACES,
         "follow_ups": [{"id": "l1_why_park", "type": "single_choice", "text": "เหตุผลหลักที่เลือกไปนั่งสวนหย่อม คืออะไรคะ?",
                         "show_if": ["park"], "choices": [{"id": "comfort", "label": "ร่ม"}, {"id": "cost", "label": "ฟรี"}]}]},
        {"id": "l2", "type": "single_choice", "text": "Level 2", "choices": PLACES, "compare_with": "l1",
         "follow_ups": [{"id": "l2_why_park", "type": "single_choice", "only_if_changed": True,
                         "text": "เมื่อกี้{previous} ตอนนี้ไปนั่งสวนหย่อม เหตุผลหลักที่เปลี่ยนคืออะไรคะ?",
                         "show_if": ["park"], "choices": [{"id": "comfort", "label": "ร่ม"}, {"id": "cost", "label": "ฟรี"}]}]},
    ],
}


def _write(tmp_path: Path, data: dict, name: str = "set.json") -> Path:
    path = tmp_path / name
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


@pytest.fixture()
def client(tmp_path: Path):
    db_path = tmp_path / "w.db"
    conn = manage_db.init_db(db_path)
    manage_db.import_question_set_from_json(conn, _write(tmp_path, LEVELS))
    conn.close()
    with TestClient(create_app(Settings(db_path=db_path, static_dir=tmp_path, host_pin=HOST_PIN))) as c:
        yield c


def _session(client: TestClient) -> str:
    sid = client.post("/api/sessions", json={"question_set_id": "levels", "title": "L"}, headers=HOST_HEADERS).json()["id"]
    assert client.post(f"/api/sessions/{sid}/start", headers=HOST_HEADERS).status_code == 200
    return sid


def _join(client: TestClient, sid: str) -> str:
    return client.post(f"/api/sessions/{sid}/join", json={"age": 60}).json()["participant_id"]


def _answer(client: TestClient, sid: str, pid: str, qid: str, *choice_ids: str):
    return client.put(f"/api/sessions/{sid}/responses", json={"participant_id": pid, "question_id": qid, "choice_ids": list(choice_ids)})


def _stats(client: TestClient, sid: str, role: str = "host") -> dict:
    query = f"role=host&pin={HOST_PIN}" if role == "host" else "role=screen"
    with client.websocket_connect(f"/ws/sessions/{sid}?{query}") as ws:
        while True:
            msg = ws.receive_json()
            if msg["event"] == "stats_updated":
                return msg["data"]


def test_reason_is_asked_only_of_people_who_moved(client: TestClient) -> None:
    sid = _session(client)
    moved, stayed, late = _join(client, sid), _join(client, sid), _join(client, sid)
    assert _answer(client, sid, moved, "l1", "home").status_code == 200
    assert _answer(client, sid, stayed, "l1", "park").status_code == 200
    client.post(f"/api/sessions/{sid}/next", headers=HOST_HEADERS)

    for pid in (moved, stayed, late):
        assert _answer(client, sid, pid, "l2", "park").status_code == 200
    assert _answer(client, sid, moved, "l2_why_park", "cost").status_code == 200
    assert _answer(client, sid, stayed, "l2_why_park", "cost").status_code == 409  # same place as before
    assert _answer(client, sid, late, "l2_why_park", "cost").status_code == 409  # no earlier answer to compare

    state = client.get(f"/api/sessions/{sid}/participants/{moved}").json()
    assert state["my_previous_choice_ids"] == ["home"]
    assert state["session"]["current_question"]["follow_ups"][0]["only_if_changed"] is True
    assert client.get(f"/api/sessions/{sid}/participants/{late}").json()["my_previous_choice_ids"] is None

    stats = _stats(client, sid)
    assert (stats["changed_count"], stats["compared_count"]) == (1, 2)
    follow_up = stats["follow_ups"][0]
    assert (follow_up["eligible_count"], follow_up["answered_count"]) == (1, 1)
    assert "{previous}" not in follow_up["text"]
    assert stats["complete_count"] == 3  # stayed and late are not owed a reason


def test_moving_back_drops_the_reason_and_the_screen_waits_for_lock(client: TestClient) -> None:
    sid = _session(client)
    pid = _join(client, sid)
    _answer(client, sid, pid, "l1", "home")
    client.post(f"/api/sessions/{sid}/next", headers=HOST_HEADERS)
    _answer(client, sid, pid, "l2", "park")
    assert _answer(client, sid, pid, "l2_why_park", "comfort").status_code == 200

    _answer(client, sid, pid, "l2", "home")  # back to the same place: the reason no longer applies
    assert client.get(f"/api/sessions/{sid}/participants/{pid}").json()["my_follow_up_responses"] == []

    screen = _stats(client, sid, role="screen")
    assert screen["changed_count"] is None and screen["compared_count"] is None  # hidden until Lock
    client.post(f"/api/sessions/{sid}/lock", headers=HOST_HEADERS)
    screen = _stats(client, sid, role="screen")
    assert (screen["changed_count"], screen["compared_count"]) == (0, 1)


def test_first_level_reason_is_asked_of_everyone_who_picked_it(client: TestClient) -> None:
    sid = _session(client)
    pid = _join(client, sid)
    _answer(client, sid, pid, "l1", "park")
    assert _answer(client, sid, pid, "l1_why_park", "comfort").status_code == 200
    stats = _stats(client, sid)
    assert stats["changed_count"] is None  # level 1 has nothing to compare with


@pytest.mark.parametrize(("change", "message"), [
    (lambda d: d["questions"][1].update(compare_with="l9"), "earlier main question"),
    (lambda d: d["questions"][0].update(compare_with="l2"), "earlier main question"),
    (lambda d: d["questions"][0]["follow_ups"][0].update(only_if_changed=True), "no compare_with"),
    (lambda d: d["questions"][1].update(only_if_changed=True), "follow-ups only"),
])
def test_import_rejects_a_broken_comparison(tmp_path: Path, change, message: str) -> None:
    data = json.loads(json.dumps(LEVELS))
    change(data)
    conn = manage_db.init_db(tmp_path / "x.db")
    with pytest.raises(ValueError, match=message):
        manage_db.import_question_set_from_json(conn, _write(tmp_path, data))


def test_database_from_before_gets_the_new_columns_and_nine_choices(tmp_path: Path) -> None:
    schema = (Path(__file__).resolve().parents[1] / "schema.sql").read_text(encoding="utf-8")
    old_schema = schema.replace("BETWEEN 1 AND 9", "BETWEEN 1 AND 6")
    start = old_schema.index("    -- Hazard levels:")
    end = old_schema.index("    UNIQUE (question_set_id, order_index),")
    old_schema = old_schema[:start] + old_schema[end:]
    db_path = tmp_path / "old.db"
    with sqlite3.connect(db_path) as old:
        old.executescript(old_schema)
        old.execute("INSERT INTO question_sets VALUES ('s', 'S', 't')")
        old.execute("INSERT INTO questions (id, question_set_id, order_index, type, text) VALUES ('q', 's', 1, 'single_choice', 'Q')")
        old.execute("INSERT INTO choices (question_id, id, order_index, label) VALUES ('q', 'a', 1, 'A')")
        with pytest.raises(sqlite3.IntegrityError):
            old.execute("INSERT INTO choices (question_id, id, order_index, label) VALUES ('q', 'g', 7, 'G')")

    conn = init_db(db_path)
    conn.execute("INSERT INTO choices (question_id, id, order_index, label) VALUES ('q', 'i', 9, 'I')")
    row = conn.execute("SELECT compare_with_question_id, only_if_changed FROM questions WHERE id = 'q'").fetchone()
    assert tuple(row) == (None, 0)
    assert [r[0] for r in conn.execute("SELECT id FROM choices ORDER BY order_index")] == ["a", "i"]
    conn.close()
    init_db(db_path).close()  # running the migration again is a no-op
