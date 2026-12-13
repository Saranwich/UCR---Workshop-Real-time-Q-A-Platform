"""Follow-up questions: shown only to participants whose answer reveals them, inside the host's current step."""

from pathlib import Path
import sqlite3

from fastapi.testclient import TestClient
import pytest

from app.config import Settings
from app.database.db import init_db
from app.main import create_app
import manage_db

HOST_PIN = "secret-workshop-pin"
HOST_HEADERS = {"X-Host-Pin": HOST_PIN}
SAMPLE = Path(__file__).resolve().parents[1] / "samples" / "follow_up_set.json"


@pytest.fixture()
def env(tmp_path: Path):
    db_path = tmp_path / "workshop.db"
    static_dir = tmp_path / "static"
    static_dir.mkdir()
    conn = manage_db.init_db(db_path)
    manage_db.import_question_set_from_json(conn, SAMPLE)
    conn.close()
    with TestClient(create_app(Settings(db_path=db_path, static_dir=static_dir, host_pin=HOST_PIN))) as client:
        yield client, db_path


def _start(client: TestClient) -> str:
    res = client.post("/api/sessions", json={"question_set_id": "follow_up_demo", "title": "FU"}, headers=HOST_HEADERS)
    sid = res.json()["id"]
    assert client.post(f"/api/sessions/{sid}/start", headers=HOST_HEADERS).status_code == 200
    return sid


def _join(client: TestClient, sid: str) -> str:
    return client.post(f"/api/sessions/{sid}/join", json={"age": 70}).json()["participant_id"]


def _answer(client: TestClient, sid: str, pid: str, qid: str, *choice_ids: str):
    return client.put(f"/api/sessions/{sid}/responses", json={"participant_id": pid, "question_id": qid, "choice_ids": list(choice_ids)})


def _stats(client: TestClient, sid: str) -> dict:
    with client.websocket_connect(f"/ws/sessions/{sid}?role=host&pin={HOST_PIN}") as ws:
        while True:
            msg = ws.receive_json()
            if msg["event"] == "stats_updated":
                return msg["data"]


def test_follow_ups_are_not_steps_and_are_listed_on_their_parent(env) -> None:
    client, _ = env
    sid = _start(client)
    state = client.get(f"/api/sessions/{sid}").json()
    assert state["total_questions"] == 2
    assert state["current_question_id"] == "q_go"
    assert [(f["id"], f["show_if"]) for f in state["current_question"]["follow_ups"]] == [
        ("q_go_when", ["go", "maybe"]),
        ("q_go_need", ["maybe"]),
    ]
    nxt = client.post(f"/api/sessions/{sid}/next", headers=HOST_HEADERS).json()
    assert nxt["current_question_id"] == "q_next"  # Next skips the follow-ups
    assert nxt["current_question_index"] == 2
    assert nxt["current_question"]["follow_ups"] == []


def test_follow_up_needs_a_revealing_parent_answer(env) -> None:
    client, _ = env
    sid = _start(client)
    pid = _join(client, sid)
    assert _answer(client, sid, pid, "q_go_when", "morning").status_code == 409  # parent not answered
    assert _answer(client, sid, pid, "q_go", "stay").status_code == 200
    assert _answer(client, sid, pid, "q_go_when", "morning").status_code == 409  # "stay" reveals nothing
    assert _answer(client, sid, pid, "q_go", "go").status_code == 200
    assert _answer(client, sid, pid, "q_go_when", "morning").status_code == 200
    assert _answer(client, sid, pid, "q_go_need", "family").status_code == 409  # only for "maybe"


def test_follow_up_of_another_question_is_rejected(env) -> None:
    client, _ = env
    sid = _start(client)
    pid = _join(client, sid)
    assert _answer(client, sid, pid, "q_go", "go").status_code == 200
    client.post(f"/api/sessions/{sid}/next", headers=HOST_HEADERS)
    assert _answer(client, sid, pid, "q_go_when", "morning").status_code == 409


def test_changing_the_parent_answer_drops_follow_ups_it_no_longer_reveals(env) -> None:
    client, db_path = env
    sid = _start(client)
    pid = _join(client, sid)
    _answer(client, sid, pid, "q_go", "maybe")
    _answer(client, sid, pid, "q_go_when", "noon")
    _answer(client, sid, pid, "q_go_need", "family", "neighbor")

    _answer(client, sid, pid, "q_go", "go")  # still reveals q_go_when, no longer q_go_need
    body = client.get(f"/api/sessions/{sid}/participants/{pid}").json()
    assert [r["question_id"] for r in body["my_follow_up_responses"]] == ["q_go_when"]
    assert body["my_follow_up_responses"][0]["choice_ids"] == ["noon"]

    client.put(f"/api/sessions/{sid}/responses", json={"participant_id": pid, "question_id": "q_go", "choice_ids": []})
    body = client.get(f"/api/sessions/{sid}/participants/{pid}").json()
    assert body["my_response"] is None
    assert body["my_follow_up_responses"] == []
    with sqlite3.connect(db_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM responses").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM response_choices").fetchone()[0] == 0


def test_locking_the_parent_closes_its_follow_ups(env) -> None:
    client, _ = env
    sid = _start(client)
    pid = _join(client, sid)
    _answer(client, sid, pid, "q_go", "go")
    client.post(f"/api/sessions/{sid}/lock", headers=HOST_HEADERS)
    assert _answer(client, sid, pid, "q_go_when", "morning").status_code == 409


def test_stats_tell_the_host_when_everyone_is_done(env) -> None:
    client, _ = env
    sid = _start(client)
    goes, maybe, stays = _join(client, sid), _join(client, sid), _join(client, sid)
    _answer(client, sid, goes, "q_go", "go")
    _answer(client, sid, maybe, "q_go", "maybe")
    _answer(client, sid, stays, "q_go", "stay")

    s = _stats(client, sid)
    assert (s["answered_count"], s["complete_count"], s["is_complete"]) == (3, 1, False)  # only "stay" is done
    when, need = s["follow_ups"]
    assert (when["eligible_count"], when["answered_count"], when["show_if_labels"]) == (2, 0, ["ไป", "ไป ถ้ามีคนพาไป"])
    assert (need["eligible_count"], need["answered_count"]) == (1, 0)

    _answer(client, sid, goes, "q_go_when", "morning")
    _answer(client, sid, maybe, "q_go_when", "evening")
    s = _stats(client, sid)
    assert (s["complete_count"], s["is_complete"]) == (2, False)  # "maybe" still owes q_go_need

    _answer(client, sid, maybe, "q_go_need", "volunteer")
    s = _stats(client, sid)
    assert (s["complete_count"], s["is_complete"]) == (3, True)
    assert {c["choice_id"]: c["count"] for c in s["follow_ups"][0]["results"]["choice_counts"]} == {"morning": 1, "noon": 0, "evening": 1}


def test_questions_without_follow_ups_complete_on_their_own_answer(env) -> None:
    client, _ = env
    sid = _start(client)
    pid = _join(client, sid)
    client.post(f"/api/sessions/{sid}/next", headers=HOST_HEADERS)
    _answer(client, sid, pid, "q_next", "a")
    s = _stats(client, sid)
    assert (s["follow_ups"], s["complete_count"], s["is_complete"]) == ([], 1, True)


def test_old_database_gets_the_new_column(tmp_path: Path) -> None:
    db_path = tmp_path / "old.db"
    with sqlite3.connect(db_path) as conn:  # questions table as it was before follow-ups
        conn.execute(
            "CREATE TABLE questions (id TEXT PRIMARY KEY, question_set_id TEXT NOT NULL, order_index INTEGER NOT NULL,"
            " type TEXT NOT NULL, text TEXT NOT NULL, image_path TEXT, UNIQUE (question_set_id, order_index))"
        )
        conn.execute("CREATE TABLE question_sets (id TEXT PRIMARY KEY, name TEXT NOT NULL, created_at TEXT NOT NULL)")
        conn.execute("INSERT INTO question_sets VALUES ('s', 'S', 't')")
        conn.execute("INSERT INTO questions VALUES ('q1', 's', 1, 'free_text', 'old', NULL)")
    for init in (init_db, manage_db.init_db):
        conn = init(db_path)
        columns = {row[1] for row in conn.execute("PRAGMA table_info(questions)")}
        assert "parent_question_id" in columns
        assert conn.execute("SELECT text, parent_question_id FROM questions").fetchall() == [("old", None)]
        conn.close()


@pytest.mark.parametrize(
    ("follow_up", "parent_type", "message"),
    [
        ({"id": "f", "type": "free_text", "text": "t", "show_if": ["zzz"]}, "single_choice", "unknown choice"),
        ({"id": "f", "type": "free_text", "text": "t", "show_if": []}, "single_choice", "non-empty 'show_if'"),
        ({"id": "f", "type": "free_text", "text": "t", "show_if": ["a"]}, "free_text", "cannot have follow_ups"),
        ({"id": "f", "type": "free_text", "text": "t", "show_if": ["a"], "follow_ups": [{"id": "g"}]}, "single_choice", "one level only"),
    ],
)
def test_import_rejects_bad_follow_ups(tmp_path: Path, follow_up: dict, parent_type: str, message: str) -> None:
    import json

    choices = [] if parent_type == "free_text" else [{"id": "a", "label": "A"}]
    path = tmp_path / "set.json"
    path.write_text(json.dumps({"id": "s", "name": "S", "questions": [
        {"id": "q", "type": parent_type, "text": "Q", "choices": choices, "follow_ups": [follow_up]}]}), encoding="utf-8")
    conn = manage_db.init_db(tmp_path / "w.db")
    with pytest.raises(ValueError, match=message):
        manage_db.import_question_set_from_json(conn, path)
    assert conn.execute("SELECT COUNT(*) FROM questions").fetchone()[0] == 0
    conn.close()


def test_replacing_parent_choices_keeps_triggers(env) -> None:
    _, db_path = env
    conn = manage_db.init_db(db_path)
    choices = manage_db.list_questions(conn, "follow_up_demo")[0]["choices"]
    manage_db.update_question_choices(conn, "q_go", [{**c, "label": c["label"] + "!"} for c in choices])
    assert conn.execute("SELECT COUNT(*) FROM follow_up_triggers").fetchone()[0] == 3
    conn.close()


def _screen(client: TestClient, sid: str) -> dict:
    with client.websocket_connect(f"/ws/sessions/{sid}?role=screen") as ws:
        while True:
            msg = ws.receive_json()
            if msg["event"] == "stats_updated":
                return msg["data"]


def _room(client: TestClient, sid: str, picks: list[tuple[str, ...]]) -> list[str]:
    """Join one participant per pick: (main choice, follow-up choice for q_go_when or nothing)."""
    pids = []
    for main, *when in picks:
        pid = _join(client, sid)
        _answer(client, sid, pid, "q_go", main)
        if when:
            _answer(client, sid, pid, "q_go_when", *when)
        pids.append(pid)
    return pids


def test_big_screen_gets_results_only_after_lock(env) -> None:
    client, _ = env
    sid = _start(client)
    _room(client, sid, [("go", "morning"), ("go", "noon"), ("go", "noon"), ("stay",)])

    before = _screen(client, sid)
    assert (before["revealed"], before["results"], before["follow_ups"]) == (False, None, [])
    assert (before["answered_count"], before["complete_count"]) == (4, 4)  # progress is still shown
    assert _stats(client, sid)["results"] is not None  # the host always sees results

    client.post(f"/api/sessions/{sid}/lock", headers=HOST_HEADERS)
    after = _screen(client, sid)
    assert after["revealed"] is True
    assert {c["choice_id"]: c["count"] for c in after["results"]["choice_counts"]} == {"go": 3, "maybe": 0, "stay": 1}
    when, need = after["follow_ups"]
    assert (when["small_group"], when["answered_count"]) == (False, 3)
    assert {c["choice_id"]: c["count"] for c in when["results"]["choice_counts"]} == {"morning": 1, "noon": 2, "evening": 0}
    assert (need["small_group"], need["results"], need["eligible_count"]) == (True, None, 0)


def test_follow_up_answered_by_too_few_people_shows_no_numbers(env) -> None:
    client, _ = env
    sid = _start(client)
    _room(client, sid, [("maybe", "noon"), ("go", "morning"), ("stay",), ("stay",)])
    client.post(f"/api/sessions/{sid}/lock", headers=HOST_HEADERS)
    when = _screen(client, sid)["follow_ups"][0]
    assert (when["small_group"], when["results"], when["answered_count"]) == (True, None, 2)
    host_when = _stats(client, sid)["follow_ups"][0]
    assert (host_when["small_group"], host_when["results"] is not None) == (False, True)


def test_summary_lists_locked_questions_only(env) -> None:
    client, _ = env
    sid = _start(client)
    pids = _room(client, sid, [("go", "noon"), ("go", "noon"), ("maybe", "evening")])
    client.post(f"/api/sessions/{sid}/lock", headers=HOST_HEADERS)
    client.post(f"/api/sessions/{sid}/next", headers=HOST_HEADERS)
    _answer(client, sid, pids[0], "q_next", "a")  # q_next is never locked

    summary = client.get(f"/api/sessions/{sid}/summary").json()
    assert summary["title"] == "FU"
    assert [(q["question_id"], q["index"], q["answered_count"]) for q in summary["questions"]] == [("q_go", 1, 3)]
    when, need = summary["questions"][0]["follow_ups"]
    assert {c["choice_id"]: c["count"] for c in when["results"]["choice_counts"]} == {"morning": 0, "noon": 2, "evening": 1}
    assert need["small_group"] is True  # one "maybe" did not answer q_go_need
    assert client.get("/api/sessions/nope/summary").status_code == 404
