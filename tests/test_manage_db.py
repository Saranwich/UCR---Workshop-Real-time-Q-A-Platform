import json
from pathlib import Path
import sqlite3

import pytest

from manage_db import (
    add_choice,
    add_question,
    create_question_set,
    export_session_json,
    import_question_set_from_json,
    init_db,
    list_question_sets,
    list_questions,
    remove_question,
    run_cli,
    switch_questions,
    update_question_choices,
    update_question_image,
    update_question_text,
    update_question_type,
)


@pytest.fixture
def cli_db_conn(tmp_path: Path):
    """Create a fresh initialized SQLite database via standalone manage_db."""
    conn = init_db(tmp_path / "cli_test.db")
    yield conn
    conn.close()


# =============================================================================
# กลุ่ม 1: Question Sets, Questions และ Choices (manage_db.py)
# =============================================================================


def test_create_and_list_question_sets(cli_db_conn: sqlite3.Connection):
    create_question_set(cli_db_conn, "dec19_v1", "Workshop Main Set")
    create_question_set(cli_db_conn, "dry_run", "Practice Set")

    sets = list_question_sets(cli_db_conn)
    assert [s["id"] for s in sets] == ["dec19_v1", "dry_run"]
    assert [s["name"] for s in sets] == ["Workshop Main Set", "Practice Set"]

    with pytest.raises(sqlite3.IntegrityError):
        create_question_set(cli_db_conn, "dec19_v1", "Duplicate ID")


def test_insert_question_with_choices_and_view(cli_db_conn: sqlite3.Connection):
    create_question_set(cli_db_conn, "s1", "Set 1")

    add_question(
        cli_db_conn,
        question_set_id="s1",
        question_id="q2",
        order_index=2,
        q_type="multi_select",
        text="Pick topics",
        image_path="images/q2.png",
        choices=[
            {"id": "c1", "order_index": 1, "label": "AI", "image_path": None},
            {"id": "c2", "order_index": 2, "label": "Security", "image_path": None},
        ],
    )
    add_question(
        cli_db_conn,
        question_set_id="s1",
        question_id="q1",
        order_index=1,
        q_type="single_choice",
        text="Favorite OS?",
        choices=[
            {"id": "c1", "order_index": 1, "label": "Linux"},
            {"id": "c2", "order_index": 2, "label": "macOS"},
        ],
    )

    questions = list_questions(cli_db_conn, "s1")
    assert [q["id"] for q in questions] == ["q1", "q2"]
    assert questions[0]["type"] == "single_choice"
    assert [c["label"] for c in questions[0]["choices"]] == ["Linux", "macOS"]
    assert questions[1]["image_path"] == "images/q2.png"
    assert [c["id"] for c in questions[1]["choices"]] == ["c1", "c2"]


def test_invalid_question_type_rejected(cli_db_conn: sqlite3.Connection):
    create_question_set(cli_db_conn, "s1", "Set 1")

    with pytest.raises((ValueError, sqlite3.IntegrityError)):
        add_question(cli_db_conn, "s1", "q1", 1, "rating", "Rate 1-5")


def test_free_text_choices_rules(cli_db_conn: sqlite3.Connection):
    create_question_set(cli_db_conn, "s1", "Set 1")

    with pytest.raises(ValueError):
        add_question(
            cli_db_conn,
            "s1",
            "q_bad",
            1,
            "free_text",
            "Any thoughts?",
            choices=[{"id": "c1", "order_index": 1, "label": "Should fail"}],
        )

    add_question(cli_db_conn, "s1", "q1", 1, "free_text", "Share your feedback")

    questions = list_questions(cli_db_conn, "s1")
    assert len(questions) == 1
    assert questions[0]["choices"] == []

    with pytest.raises(ValueError):
        add_choice(cli_db_conn, "q1", "c1", 1, "Not allowed")


def test_choices_limit_max_six(cli_db_conn: sqlite3.Connection):
    create_question_set(cli_db_conn, "s1", "Set 1")

    seven_choices = [{"id": f"c{i}", "order_index": i, "label": f"Choice {i}"} for i in range(1, 8)]
    with pytest.raises(ValueError):
        add_question(cli_db_conn, "s1", "q_seven", 1, "single_choice", "Too many choices", choices=seven_choices)

    add_question(cli_db_conn, "s1", "q1", 1, "single_choice", "Six choices", choices=seven_choices[:6])

    with pytest.raises(ValueError):
        add_choice(cli_db_conn, "q1", "c7", 7, "Seventh choice")


# =============================================================================
# กลุ่ม 2: Edit, Remove และ Switch คำถาม (manage_db.py)
# =============================================================================


def test_edit_question_fields(cli_db_conn: sqlite3.Connection):
    create_question_set(cli_db_conn, "s1", "Set 1")
    add_question(
        cli_db_conn,
        "s1",
        "q1",
        1,
        "single_choice",
        "Old text",
        image_path="images/old.png",
        choices=[
            {"id": "c1", "order_index": 1, "label": "Yes"},
            {"id": "c2", "order_index": 2, "label": "No"},
        ],
    )

    update_question_text(cli_db_conn, "q1", "New text")
    update_question_image(cli_db_conn, "q1", None)
    update_question_choices(
        cli_db_conn,
        "q1",
        [
            {"id": "c1", "order_index": 1, "label": "Agree"},
            {"id": "c2", "order_index": 2, "label": "Neutral"},
            {"id": "c3", "order_index": 3, "label": "Disagree"},
        ],
    )

    q = list_questions(cli_db_conn, "s1")[0]
    assert q["text"] == "New text"
    assert q["image_path"] is None
    assert [c["label"] for c in q["choices"]] == ["Agree", "Neutral", "Disagree"]

    # เปลี่ยนเป็น free_text ต้องล้าง choices เดิมออกทั้งหมด
    update_question_type(cli_db_conn, "q1", "free_text")
    q_after = list_questions(cli_db_conn, "s1")[0]
    assert q_after["type"] == "free_text"
    assert q_after["choices"] == []


def test_remove_question_without_responses(cli_db_conn: sqlite3.Connection):
    create_question_set(cli_db_conn, "s1", "Set 1")
    add_question(
        cli_db_conn,
        "s1",
        "q1",
        1,
        "single_choice",
        "Deletable question",
        choices=[{"id": "c1", "order_index": 1, "label": "Only option"}],
    )

    remove_question(cli_db_conn, "q1")

    assert list_questions(cli_db_conn, "s1") == []
    choice_count = cli_db_conn.execute(
        "SELECT COUNT(*) FROM choices WHERE question_id = ?;", ("q1",)
    ).fetchone()[0]
    assert choice_count == 0


def test_remove_question_blocked_when_responses_exist(cli_db_conn: sqlite3.Connection):
    create_question_set(cli_db_conn, "s1", "Set 1")
    add_question(cli_db_conn, "s1", "q1", 1, "free_text", "Answered question")

    cli_db_conn.execute(
        """
        INSERT INTO sessions (id, question_set_id, title, status, current_question_id, updated_at)
        VALUES (?, ?, ?, ?, ?, ?);
        """,
        ("sess1", "s1", "Workshop", "IN_PROGRESS", "q1", "2026-12-19T00:00:00Z"),
    )
    cli_db_conn.execute(
        "INSERT INTO participants (id, session_id, age, created_at) VALUES (?, ?, ?, ?);",
        ("p1", "sess1", 21, "2026-12-19T00:00:00Z"),
    )
    cli_db_conn.execute(
        """
        INSERT INTO responses (session_id, participant_id, question_id, answer_text, updated_at)
        VALUES (?, ?, ?, ?, ?);
        """,
        ("sess1", "p1", "q1", "hello", "2026-12-19T00:00:00Z"),
    )
    cli_db_conn.commit()

    with pytest.raises((ValueError, sqlite3.IntegrityError)):
        remove_question(cli_db_conn, "q1")

    assert len(list_questions(cli_db_conn, "s1")) == 1
    resp_count = cli_db_conn.execute(
        "SELECT COUNT(*) FROM responses WHERE question_id = ?;", ("q1",)
    ).fetchone()[0]
    assert resp_count == 1


def test_switch_questions_swaps_order_index(cli_db_conn: sqlite3.Connection):
    create_question_set(cli_db_conn, "s1", "Set 1")
    add_question(cli_db_conn, "s1", "q1", 1, "free_text", "First")
    add_question(cli_db_conn, "s1", "q2", 2, "free_text", "Second")
    add_question(cli_db_conn, "s1", "q3", 3, "free_text", "Third")

    switch_questions(cli_db_conn, "s1", "q1-q3")

    questions = list_questions(cli_db_conn, "s1")
    assert [(q["id"], q["order_index"]) for q in questions] == [
        ("q3", 1),
        ("q2", 2),
        ("q1", 3),
    ]


@pytest.mark.parametrize(
    "bad_spec",
    [
        "q1q2",        # ไม่มีเครื่องหมาย -
        "q1-",         # ขาด idB
        "-q2",         # ขาด idA
        "q1-q2-q3",    # มี - เกิน 1 ตัว
        "q1-q1",       # สลับข้อเดียวกัน
        "q1-ghost",    # id ไม่มีอยู่จริง
        "q1-s2_q1",    # อยู่คนละ question_set_id
    ],
)
def test_switch_questions_invalid_input_rejected(cli_db_conn: sqlite3.Connection, bad_spec: str):
    create_question_set(cli_db_conn, "s1", "Set 1")
    create_question_set(cli_db_conn, "s2", "Set 2")
    add_question(cli_db_conn, "s1", "q1", 1, "free_text", "First")
    add_question(cli_db_conn, "s1", "q2", 2, "free_text", "Second")
    add_question(cli_db_conn, "s2", "s2_q1", 1, "free_text", "Other set")

    with pytest.raises(ValueError):
        switch_questions(cli_db_conn, "s1", bad_spec)

    assert [(q["id"], q["order_index"]) for q in list_questions(cli_db_conn, "s1")] == [
        ("q1", 1),
        ("q2", 2),
    ]


# =============================================================================
# กลุ่ม 3: Export และ CLI Menu Smoke Test (manage_db.py)
# =============================================================================


def test_export_session_json(cli_db_conn: sqlite3.Connection, tmp_path: Path):
    create_question_set(cli_db_conn, "s1", "Set 1")
    add_question(
        cli_db_conn,
        "s1",
        "q1",
        1,
        "single_choice",
        "Q1",
        choices=[{"id": "c1", "order_index": 1, "label": "Yes"}],
    )
    add_question(cli_db_conn, "s1", "q2", 2, "free_text", "Q2 (unanswered)")

    cli_db_conn.execute(
        """
        INSERT INTO sessions (id, question_set_id, title, status, current_question_id, updated_at)
        VALUES (?, ?, ?, ?, ?, ?);
        """,
        ("sess1", "s1", "Dec 19 Workshop", "ENDED", None, "2026-12-19T01:00:00Z"),
    )
    cli_db_conn.executemany(
        "INSERT INTO session_locked_questions (session_id, question_id, locked_at) VALUES (?, ?, ?);",
        [
            ("sess1", "q1", "2026-12-19T00:20:00Z"),
            ("sess1", "q2", "2026-12-19T00:40:00Z"),
        ],
    )
    cli_db_conn.execute(
        "INSERT INTO participants (id, session_id, age, created_at) VALUES (?, ?, ?, ?);",
        ("p1", "sess1", 22, "2026-12-19T00:10:00Z"),
    )
    # ตอบเฉพาะ q1 ไม่ตอบ q2 (Anti-Bias: ต้องไม่มีคำตอบปลอมของ q2)
    cur = cli_db_conn.execute(
        """
        INSERT INTO responses (session_id, participant_id, question_id, answer_text, updated_at)
        VALUES (?, ?, ?, ?, ?);
        """,
        ("sess1", "p1", "q1", None, "2026-12-19T00:15:00Z"),
    )
    cli_db_conn.execute(
        "INSERT INTO response_choices (response_id, question_id, choice_id) VALUES (?, ?, ?);",
        (cur.lastrowid, "q1", "c1"),
    )
    cli_db_conn.commit()

    out_file = tmp_path / "export.json"
    exported = export_session_json(cli_db_conn, "sess1", out_file)

    assert out_file.is_file()
    loaded = json.loads(out_file.read_text(encoding="utf-8"))
    assert loaded == exported
    assert loaded["session"]["id"] == "sess1"
    assert len(loaded["questions"]) == 2
    assert len(loaded["participants"]) == 1
    assert len(loaded["responses"]) == 1
    assert loaded["responses"][0]["question_id"] == "q1"


def test_cli_menu_flow_smoke(tmp_path: Path, monkeypatch, capsys):
    db_file = tmp_path / "cli_menu.db"

    # จำลองการกดเมนู:
    # a -> สร้าง set ใหม่ ("s1", "Demo Set")
    # 1 -> เข้าไปใน set แรก ("s1")
    # 1 -> View Questions
    # 0 -> กลับ Main Menu
    # 0 -> Exit
    inputs = iter(["a", "s1", "Demo Set", "1", "1", "0", "0"])
    monkeypatch.setattr("builtins.input", lambda _prompt="": next(inputs))

    run_cli(db_file)

    output = capsys.readouterr().out
    assert "Demo Set" in output


def test_import_question_set_from_sample_json(cli_db_conn):
    sample_path = Path(__file__).resolve().parents[1] / "samples" / "smoke_test_set.json"
    set_id = import_question_set_from_json(cli_db_conn, sample_path)
    assert set_id == "smoke_test"

    questions = list_questions(cli_db_conn, set_id)
    assert len(questions) == 3
    assert questions[0]["image_path"] == "images/sample_q1.svg"
    assert len(questions[0]["choices"]) == 3
    assert questions[1]["type"] == "multi_select"
    assert questions[2]["type"] == "free_text"

    sample_img = Path(__file__).resolve().parents[1] / "static" / "images" / "sample_q1.svg"
    assert sample_img.is_file()


def test_import_question_set_rolls_back_atomically_on_invalid_question(cli_db_conn, tmp_path: Path):
    bad_file = tmp_path / "bad_set.json"
    bad_file.write_text(
        json.dumps(
            {
                "id": "broken_set",
                "name": "Broken",
                "questions": [
                    {"id": "ok_q1", "order_index": 1, "type": "free_text", "text": "Valid"},
                    {"id": "bad_q2", "order_index": 2, "type": "invalid_type", "text": "Boom"},
                ],
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="Invalid question type"):
        import_question_set_from_json(cli_db_conn, bad_file)

    assert list_question_sets(cli_db_conn) == []
