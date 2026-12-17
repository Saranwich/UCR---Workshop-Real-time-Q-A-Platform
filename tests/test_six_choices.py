"""Up to 9 choices per question (#15, raised from 6 for the reason lists), including databases created with the old 4- and 6-choice checks."""

import json
from pathlib import Path
import sqlite3

from fastapi.testclient import TestClient
import pytest

from app.config import Settings
from app.database.db import init_db
from app.main import create_app
import manage_db

HOST_HEADERS = {"X-Host-Pin": "pin"}
OLD_SCHEMA = (Path(__file__).resolve().parents[1] / "schema.sql").read_text(encoding="utf-8").replace(
    "BETWEEN 1 AND 9", "BETWEEN 1 AND 4"
)


def _set(path: Path, n: int) -> Path:
    path.write_text(json.dumps({"id": "s", "name": "S", "questions": [
        {"id": "q", "type": "single_choice", "text": "Q", "choices": [{"id": f"c{i}", "label": f"C{i}"} for i in range(1, n + 1)]}
    ]}), encoding="utf-8")
    return path


def test_import_accepts_nine_and_rejects_ten(tmp_path: Path) -> None:
    conn = manage_db.init_db(tmp_path / "w.db")
    with pytest.raises(ValueError, match="At most 9"):
        manage_db.import_question_set_from_json(conn, _set(tmp_path / "ten.json", 10))
    manage_db.import_question_set_from_json(conn, _set(tmp_path / "nine.json", 9))
    assert conn.execute("SELECT COUNT(*) FROM choices").fetchone()[0] == 9
    conn.close()


def test_old_four_choice_database_is_rebuilt_with_its_data(tmp_path: Path) -> None:
    db_path = tmp_path / "old.db"
    with sqlite3.connect(db_path) as old:  # a database made before #15, with an answer already recorded
        old.executescript(OLD_SCHEMA)
        old.execute("INSERT INTO question_sets VALUES ('s', 'S', 't')")
        old.execute("INSERT INTO questions (id, question_set_id, order_index, type, text) VALUES ('q', 's', 1, 'single_choice', 'Q')")
        old.executemany("INSERT INTO choices (question_id, id, order_index, label) VALUES ('q', ?, ?, ?)", [("a", 1, "A"), ("b", 2, "B")])
        old.execute("INSERT INTO sessions (id, question_set_id, title, status, current_question_id, updated_at) VALUES ('x', 's', 'X', 'IN_PROGRESS', 'q', 't')")
        old.execute("INSERT INTO participants (id, session_id, age, created_at) VALUES ('p', 'x', 30, 't')")
        old.execute("INSERT INTO responses (session_id, participant_id, question_id, updated_at) VALUES ('x', 'p', 'q', 't')")
        old.execute("INSERT INTO response_choices VALUES (1, 'q', 'b')")
        with pytest.raises(sqlite3.IntegrityError):
            old.execute("INSERT INTO choices (question_id, id, order_index, label) VALUES ('q', 'e', 5, 'E')")

    conn = init_db(db_path)
    conn.execute("INSERT INTO choices (question_id, id, order_index, label) VALUES ('q', 'i', 9, 'I')")
    conn.commit()
    assert conn.execute("SELECT id FROM choices ORDER BY order_index").fetchall() == [("a",), ("b",), ("i",)]
    assert conn.execute("SELECT choice_id FROM response_choices").fetchall() == [("b",)]
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    conn.close()
    init_db(db_path).close()  # running the migration again is a no-op


def test_six_choices_are_answerable_and_counted(tmp_path: Path) -> None:
    db_path = tmp_path / "w.db"
    conn = manage_db.init_db(db_path)
    manage_db.import_question_set_from_json(conn, _set(tmp_path / "six.json", 6))
    conn.close()
    with TestClient(create_app(Settings(db_path=db_path, static_dir=tmp_path, host_pin="pin"))) as client:
        sid = client.post("/api/sessions", json={"question_set_id": "s", "title": "T"}, headers=HOST_HEADERS).json()["id"]
        client.post(f"/api/sessions/{sid}/start", headers=HOST_HEADERS)
        pid = client.post(f"/api/sessions/{sid}/join", json={"age": 50}).json()["participant_id"]
        assert client.put(f"/api/sessions/{sid}/responses", json={"participant_id": pid, "question_id": "q", "choice_ids": ["c6"]}).status_code == 200
        client.post(f"/api/sessions/{sid}/lock", headers=HOST_HEADERS)
        counts = client.get(f"/api/sessions/{sid}/summary").json()["questions"][0]["results"]["choice_counts"]
        assert [c["count"] for c in counts] == [0, 0, 0, 0, 0, 1]
