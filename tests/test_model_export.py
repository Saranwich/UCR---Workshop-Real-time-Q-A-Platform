"""Model export: the hazard-level answers as the model's CSV files, plus the note-taker's notes."""

import sqlite3
import csv
import io
import json
from pathlib import Path
import zipfile

from fastapi.testclient import TestClient
import pytest

from app.config import Settings
from app.main import create_app
import manage_db

HOST_PIN = "pin"
HOST_HEADERS = {"X-Host-Pin": HOST_PIN}
REASONS = [{"id": r, "label": f"reason {r}"} for r in ("indoor", "comfort", "distance", "care", "preference")]
STAY_REASONS = [{"id": r["id"], "label": f"still {r['label']}"} for r in REASONS]  # stayers' wording, same ids
HEAT_PLACES = [{"id": "home", "label": "อยู่บ้าน"}, {"id": "park", "label": "ไปนั่งสวนหย่อม"},
               {"id": "center", "label": "ไปศูนย์ชุมชน"}, {"id": "elsewhere", "label": "ไปที่อื่น (บอกได้)"}]
FLOOD_PLACES = [p for p in HEAT_PLACES if p["id"] != "park"]


def _level(qid: str, places: list[dict], previous: str | None) -> dict:
    follow_ups = [{"id": f"{qid}_where", "type": "free_text", "text": "ไปที่ไหน", "show_if": ["elsewhere"]}]
    for place in places:
        follow = {"id": f"{qid}_why_{place['id']}", "type": "multi_select", "show_if": [place["id"]],
                  "text": "ทำไม", "choices": REASONS}
        if previous:
            follow["only_if_changed"] = True
            follow_ups.append({"id": f"{qid}_whystay_{place['id']}", "type": "multi_select", "show_if": [place["id"]],
                               "text": "ทำไมยังเลือกอยู่ที่เดิม", "choices": STAY_REASONS, "only_if_same": True})
        follow_ups.append(follow)
    question = {"id": qid, "type": "single_choice", "text": qid, "choices": places, "follow_ups": follow_ups}
    if previous:
        question["compare_with"] = previous
    return question


SET = {
    "id": "levels",
    "name": "Levels",
    "questions": [
        {"id": "t_q1_routine", "type": "multi_select", "text": "routine",
         "choices": [{"id": c, "label": c} for c in ("out_work", "carer", "home_work", "elder_carer", "other")],
         "follow_ups": [{"id": "t_q1_routine_other", "type": "free_text", "text": "อื่น", "show_if": ["other"]}]},
        _level("t_heat1", HEAT_PLACES, None), _level("t_heat2", HEAT_PLACES, "t_heat1"), _level("t_heat3", HEAT_PLACES, "t_heat2"),
        _level("t_flood1", FLOOD_PLACES, None), *[_level(f"t_flood{i}", FLOOD_PLACES, f"t_flood{i - 1}") for i in range(2, 6)],
    ],
}
# Headers of the model's import files, in order.
RESPONSES_HEADER = ["session", "code", "home_community", "agent_type", "n_types", "profile_other", "hazard", "level",
                    "scene", "title", "choice", "why_kind", "prev_place", "reasons", "factors", "other", "first_choice",
                    "edits", "condition", "round", "previous_round", "created", "updated"]
BY_PERSON_HEADER = ["session", "code", "home_community", "agent_type", "ร้อนแบบทุกวันนี้", "ร้อนกว่าเดิม", "ร้อนหลายวันติดกัน",
                    "น้ำท่วมทางเดิน", "น้ำเข้าบ้านถึงข้อเท้า", "น้ำเข้าบ้านถึงเข่า", "น้ำถึงเข่า ขังทั้งวัน", "น้ำถึงเข่า ขังหลายวัน",
                    "ออกจากบ้านครั้งแรก (ร้อน)", "ออกจากบ้านครั้งแรก (น้ำท่วม)"]
RULES_HEADER = ["hazard", "level", "scene", "title", "reconsider", "condition", "choice", "count", "n", "share", "reasons",
                "typed", "round"]
BY_TYPE_HEADER = ["hazard", "level", "scene", "title", "reconsider", "agent_type", "choice", "count", "n_type", "share",
                  "factors", "condition", "round"]


@pytest.fixture()
def client(tmp_path: Path):
    db_path = tmp_path / "w.db"
    path = tmp_path / "set.json"
    path.write_text(json.dumps(SET, ensure_ascii=False), encoding="utf-8")
    conn = manage_db.init_db(db_path)
    manage_db.import_question_set_from_json(conn, path)
    conn.close()
    with TestClient(create_app(Settings(db_path=db_path, static_dir=tmp_path, host_pin=HOST_PIN))) as c:
        yield c


def _session(client: TestClient, group: str) -> str:
    sid = client.post("/api/sessions", json={"question_set_id": "levels", "title": group, "group_code": group}, headers=HOST_HEADERS).json()["id"]
    assert client.post(f"/api/sessions/{sid}/start", headers=HOST_HEADERS).status_code == 200
    return sid


def _go(client: TestClient, sid: str, qid: str) -> None:
    assert client.post(f"/api/sessions/{sid}/jump", json={"question_id": qid}, headers=HOST_HEADERS).status_code == 200


def _answer(client: TestClient, sid: str, pid: str, qid: str, *choice_ids: str, text: str | None = None) -> None:
    body = {"participant_id": pid, "question_id": qid, "choice_ids": list(choice_ids)}
    if text is not None:
        body = {"participant_id": pid, "question_id": qid, "answer_text": text}
    res = client.put(f"/api/sessions/{sid}/responses", json=body)
    assert res.status_code == 200, res.text


def _rows(files: dict, name: str) -> tuple[list[str], list[dict]]:
    text = files[name].decode("utf-8")
    assert text.startswith("﻿")
    rows = list(csv.reader(io.StringIO(text.lstrip("﻿"))))
    return rows[0], [dict(zip(rows[0], r)) for r in rows[1:]]


def _export(client: TestClient, *sids: str) -> dict:
    res = client.get(f"/api/export?sessions={','.join(sids)}", headers=HOST_HEADERS)
    assert res.status_code == 200, res.text
    archive = zipfile.ZipFile(io.BytesIO(res.content))
    return {name: archive.read(name) for name in archive.namelist()}


@pytest.fixture()
def answered(client: TestClient) -> tuple[str, str]:
    """lf: A works out and cares (2 types), stays home then moves to the park; B (other) goes elsewhere.
    krt: C stays home through every level."""
    lf, krt = _session(client, "lf"), _session(client, "krt")
    a = client.post(f"/api/sessions/{lf}/join", json={"age": 50, "nickname": "ป้าแดง"}).json()["participant_id"]
    b = client.post(f"/api/sessions/{lf}/join", json={"age": 60}).json()["participant_id"]
    c = client.post(f"/api/sessions/{krt}/join", json={"age": 70}).json()["participant_id"]
    for sid in (lf, krt):
        _go(client, sid, "t_q1_routine")
    _answer(client, lf, a, "t_q1_routine", "out_work", "carer")
    _answer(client, lf, b, "t_q1_routine", "other")
    _answer(client, lf, b, "t_q1_routine_other", text="ขายของตลาดนัด")
    _answer(client, krt, c, "t_q1_routine", "home_work")

    _go(client, lf, "t_heat1")
    _go(client, krt, "t_heat1")
    _answer(client, lf, a, "t_heat1", "center")  # first pick, then changed: first_choice ศูนย์ชุมชน, edits 1
    _answer(client, lf, a, "t_heat1", "home")
    _answer(client, lf, a, "t_heat1_why_home", "preference")
    _answer(client, lf, b, "t_heat1", "elsewhere")
    _answer(client, lf, b, "t_heat1_where", text="ห้าง")
    _answer(client, krt, c, "t_heat1", "home")
    _answer(client, krt, c, "t_heat1_why_home", "indoor")
    client.post(f"/api/sessions/{lf}/lock", headers=HOST_HEADERS)
    client.post(f"/api/sessions/{lf}/notes", json={"tag": "ความสบายของพื้นที่", "text": "ศูนย์ร้อน"}, headers=HOST_HEADERS)

    _go(client, lf, "t_heat2")
    _go(client, krt, "t_heat2")
    _answer(client, lf, a, "t_heat2", "park")
    _answer(client, lf, a, "t_heat2_why_park", "comfort")
    _answer(client, lf, b, "t_heat2", "elsewhere")
    _answer(client, lf, b, "t_heat2_where", text="ห้าง")
    _answer(client, krt, c, "t_heat2", "home")
    return lf, krt


def test_headers_match_the_model_files(client: TestClient, answered: tuple[str, str]) -> None:
    files = _export(client, *answered)
    assert set(files) == {"responses.csv", "choices_by_person.csv", "decision_rules.csv", "decision_rules_by_type.csv",
                          "participants.csv"}  # no discussion notes: the note-takers write their own
    assert _rows(files, "responses.csv")[0] == RESPONSES_HEADER
    assert _rows(files, "choices_by_person.csv")[0] == BY_PERSON_HEADER
    assert _rows(files, "decision_rules.csv")[0] == RULES_HEADER
    assert _rows(files, "decision_rules_by_type.csv")[0] == BY_TYPE_HEADER


def test_responses_rows(client: TestClient, answered: tuple[str, str]) -> None:
    lf, krt = answered
    _, rows = _rows(_export(client, lf, krt), "responses.csv")
    # Codes run on across sessions, so lf's two people and krt's one never share a code.
    assert [(r["session"], r["code"], r["level"]) for r in rows] == [
        (lf, "P00", "1/3"), (lf, "P01", "1/3"), (krt, "P02", "1/3"), (lf, "P00", "2/3"), (lf, "P01", "2/3"), (krt, "P02", "2/3")]
    a1, b1, c1, a2, b2, c2 = rows
    assert (a1["home_community"], a1["agent_type"], a1["n_types"]) == ("ชุมชนหลังแฟลตร่วมพัฒนา", "คนทั่วไป ทำงานนอกบ้าน | มีกลุ่มเปราะบางในบ้าน ต้องมีคนอยู่บ้านทั้งวัน", "2")
    assert (a1["choice"], a1["why_kind"], a1["reasons"], a1["factors"]) == ("อยู่บ้าน", "เหตุผลตั้งต้น", "reason preference", "ความชอบส่วนบุคคล (ห่วงบ้าน ห่วงของ)")
    assert (a1["first_choice"], a1["edits"]) == ("ศูนย์ชุมชน", "1")
    assert a1["created"].endswith("Z") and a1["updated"].endswith("Z")
    assert (b1["agent_type"], b1["profile_other"], b1["choice"], b1["other"], b1["why_kind"], b1["reasons"]) == (
        "อื่น ๆ", "ขายของตลาดนัด", "ไปที่อื่น (บอกได้)", "ห้าง", "เหตุผลตั้งต้น", "")
    assert (c1["home_community"], c1["agent_type"]) == ("ชุมชนคนรักถิ่น", "หัวหน้าครัวเรือน ทำงานอยู่บ้าน")
    # Level 2: only A moved, so only A's row is a "why did you move" row.
    assert (a2["why_kind"], a2["prev_place"], a2["choice"], a2["factors"]) == ("เหตุผลที่เปลี่ยนที่", "อยู่บ้าน", "ไปนั่งสวนหย่อม", "ความสบายของพื้นที่")
    assert (b2["why_kind"], b2["prev_place"], c2["why_kind"]) == ("", "", "")
    assert a1["round"] == b1["round"] == c1["round"] != a2["round"]
    assert {r["condition"] for r in rows[:3]} == {"สภาพปัจจุบัน"}


def test_choices_by_person_and_rules(client: TestClient, answered: tuple[str, str]) -> None:
    files = _export(client, *answered)
    _, people = _rows(files, "choices_by_person.csv")
    assert [(p["ร้อนแบบทุกวันนี้"], p["ร้อนกว่าเดิม"], p["ร้อนหลายวันติดกัน"], p["ออกจากบ้านครั้งแรก (ร้อน)"], p["ออกจากบ้านครั้งแรก (น้ำท่วม)"]) for p in people] == [
        ("อยู่บ้าน", "ไปนั่งสวนหย่อม", "", "ร้อนกว่าเดิม", "ไม่ออกจากบ้านเลย"),
        ("ไปที่อื่น (บอกได้)", "ไปที่อื่น (บอกได้)", "", "ร้อนแบบทุกวันนี้", "ไม่ออกจากบ้านเลย"),
        ("อยู่บ้าน", "อยู่บ้าน", "", "ไม่ออกจากบ้านเลย", "ไม่ออกจากบ้านเลย"),
    ]
    _, rules = _rows(files, "decision_rules.csv")
    heat1 = {r["choice"]: r for r in rules if r["level"] == "1/3"}
    assert [(r["count"], r["n"], r["share"]) for r in heat1.values()] == [("2", "3", "0.667"), ("0", "3", "0"), ("0", "3", "0"), ("1", "3", "0.333")]
    assert heat1["อยู่บ้าน"]["reasons"] == "reason preference (1) | reason indoor (1)"
    assert heat1["ไปที่อื่น (บอกได้)"]["typed"] == "ห้าง"
    assert {r["reconsider"] for r in rules} == {"false"}
    assert len([r for r in rules if r["level"] == "1/5"]) == 3 and all(r["n"] == "0" for r in rules if r["level"] == "1/5")

    _, by_type = _rows(files, "decision_rules_by_type.csv")
    heat2 = [(r["agent_type"], r["choice"], r["count"], r["n_type"], r["share"], r["factors"]) for r in by_type if r["level"] == "2/3"]
    # A has two types and is counted under both.
    assert heat2 == [
        ("คนทั่วไป ทำงานนอกบ้าน", "ไปนั่งสวนหย่อม", "1", "1", "1", "ความสบายของพื้นที่ (1)"),
        ("มีกลุ่มเปราะบางในบ้าน ต้องมีคนอยู่บ้านทั้งวัน", "ไปนั่งสวนหย่อม", "1", "1", "1", "ความสบายของพื้นที่ (1)"),
        ("หัวหน้าครัวเรือน ทำงานอยู่บ้าน", "อยู่บ้าน", "1", "1", "1", ""),
        ("อื่น ๆ", "ไปที่อื่น (บอกได้)", "1", "1", "1", ""),
    ]


def test_notes_api(client: TestClient, answered: tuple[str, str]) -> None:
    lf, _ = answered
    assert client.get(f"/api/sessions/{lf}/notes").status_code == 401
    assert client.post(f"/api/sessions/{lf}/notes", json={"tag": "ไม่มีแท็กนี้", "text": "x"}, headers=HOST_HEADERS).status_code == 400
    data = client.post(f"/api/sessions/{lf}/notes", json={"tag": "ค่าใช้จ่าย", "text": "ค่ารถ"}, headers=HOST_HEADERS).json()
    assert [(n["tag"], n["phase"], n["question_id"]) for n in data["notes"]][0] == ("ค่าใช้จ่าย", "answering", "t_heat2")
    assert "ระยะทางและร่มเงา (ต้องลุยน้ำ)" in data["tags"]
    newest = data["notes"][0]["id"]
    remaining = client.delete(f"/api/sessions/{lf}/notes/{newest}", headers=HOST_HEADERS).json()["notes"]
    assert [n["text"] for n in remaining] == ["ศูนย์ร้อน"]
    assert client.delete(f"/api/sessions/{lf}/notes/{newest}", headers=HOST_HEADERS).status_code == 400


def test_export_needs_pin_and_the_level_set(client: TestClient, tmp_path: Path, answered: tuple[str, str]) -> None:
    lf, _ = answered
    assert client.get(f"/api/export?sessions={lf}").status_code == 401
    assert client.get("/api/export?sessions=nope", headers=HOST_HEADERS).status_code == 404
    other = {"id": "plain", "name": "Plain", "questions": [{"id": "p1", "type": "free_text", "text": "x"}]}
    path = tmp_path / "plain.json"
    path.write_text(json.dumps(other), encoding="utf-8")
    conn = manage_db.init_db(tmp_path / "w.db")
    manage_db.import_question_set_from_json(conn, path)
    conn.close()
    sid = client.post("/api/sessions", json={"question_set_id": "plain", "title": "p"}, headers=HOST_HEADERS).json()["id"]
    assert client.get(f"/api/export?sessions={sid}", headers=HOST_HEADERS).status_code == 400


def test_re_sending_the_same_answer_is_not_an_edit(client: TestClient, answered: tuple[str, str]) -> None:
    lf, krt = answered
    pid = client.post(f"/api/sessions/{krt}/join", json={"age": 40}).json()["participant_id"]
    _answer(client, krt, pid, "t_heat2", "center")
    _answer(client, krt, pid, "t_heat2", "center")
    rows = _rows(_export(client, krt), "responses.csv")[1]
    mine = [r for r in rows if r["code"] == "P01"][0]
    assert (mine["first_choice"], mine["edits"]) == ("ศูนย์ชุมชน", "0")


def test_answers_from_before_edits_were_kept_leave_those_cells_blank(client: TestClient, tmp_path: Path, answered: tuple[str, str]) -> None:
    lf, krt = answered
    conn = manage_db.init_db(tmp_path / "w.db")
    with conn:
        conn.execute("UPDATE responses SET created_at = NULL, first_choice_id = NULL WHERE session_id = ?", (krt,))
    conn.close()
    rows = [r for r in _rows(_export(client, lf, krt), "responses.csv")[1] if r["session"] == krt]
    assert rows and all((r["first_choice"], r["edits"], r["created"]) == ("", "", "") for r in rows)
    assert all(r["updated"] for r in rows)


def test_participants_file_maps_codes_to_nicknames(client: TestClient, answered: tuple[str, str]) -> None:
    lf, krt = answered
    files = _export(client, lf, krt)
    header, people = _rows(files, "participants.csv")
    assert header == ["session", "code", "nickname", "age", "home_community", "agent_type"]
    assert [list(p.values()) for p in people] == [
        [lf, "P00", "ป้าแดง", "50", "ชุมชนหลังแฟลตร่วมพัฒนา",
         "คนทั่วไป ทำงานนอกบ้าน | มีกลุ่มเปราะบางในบ้าน ต้องมีคนอยู่บ้านทั้งวัน"],
        [lf, "P01", "", "60", "ชุมชนหลังแฟลตร่วมพัฒนา", "อื่น ๆ"],
        [krt, "P02", "", "70", "ชุมชนคนรักถิ่น", "หัวหน้าครัวเรือน ทำงานอยู่บ้าน"],
    ]
    assert all("ป้าแดง" not in data.decode("utf-8") for name, data in files.items() if name != "participants.csv")


def test_a_stayer_asked_why_exports_as_stayed(client: TestClient, answered: tuple[str, str], tmp_path: Path) -> None:
    lf, krt = answered
    pid = sqlite3.connect(tmp_path / "w.db").execute("SELECT id FROM participants WHERE session_id = ?", (krt,)).fetchone()[0]
    assert client.put(f"/api/sessions/{krt}/responses", json={"participant_id": pid, "question_id": "t_heat2_why_home",
                                                             "choice_ids": ["comfort"]}).status_code == 409  # movers only
    _answer(client, krt, pid, "t_heat2_whystay_home", "comfort")
    row = next(r for r in _rows(_export(client, lf, krt), "responses.csv")[1] if r["session"] == krt and r["title"] == "ร้อนกว่าเดิม")
    assert (row["why_kind"], row["reasons"]) == ("เหตุผลที่อยู่ที่เดิม", "still reason comfort")
    assert row["prev_place"]
