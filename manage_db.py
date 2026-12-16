"""Standalone CLI & database management tool (zero dependency on app/)."""

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3

import schema_migrate

SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"
DEFAULT_DB_PATH = Path(__file__).resolve().parent / "data" / "workshop.db"
BUSY_TIMEOUT_MS = 5000
VALID_QUESTION_TYPES = ("single_choice", "multi_select", "free_text", "scene")
MAX_CHOICES = 9


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def init_db(db_path: Path | str) -> sqlite3.Connection:
    """Initialize SQLite DB from schema.sql with WAL, foreign keys, and busy_timeout."""
    path_str = str(db_path)
    if path_str != ":memory:":
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS};")
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    schema_migrate.migrate(conn)
    return conn


def create_question_set(conn: sqlite3.Connection, set_id: str, name: str) -> None:
    """Create a new question set."""
    set_id = set_id.strip()
    name = name.strip()
    if not set_id or not name:
        raise ValueError("set_id and name must not be empty")

    with conn:
        conn.execute(
            "INSERT INTO question_sets (id, name, created_at) VALUES (?, ?, ?);",
            (set_id, name, _utc_now()),
        )


def list_question_sets(conn: sqlite3.Connection) -> list[dict]:
    """Return all question sets."""
    rows = conn.execute(
        "SELECT id, name, created_at FROM question_sets ORDER BY rowid ASC;"
    ).fetchall()
    return [{"id": r[0], "name": r[1], "created_at": r[2]} for r in rows]


def _validate_choices_payload(q_type: str, choices: list[dict]) -> None:
    if q_type in ("free_text", "scene") and choices:
        raise ValueError(f"{q_type} steps cannot have choices")
    if len(choices) > MAX_CHOICES:
        raise ValueError(f"At most {MAX_CHOICES} choices are allowed per question")
    for choice in choices:
        order_index = choice["order_index"]
        if not (1 <= order_index <= MAX_CHOICES):
            raise ValueError(f"Choice order_index must be between 1 and {MAX_CHOICES}")


def _validate_scene_url(q_type: str, scene_url: str | None) -> None:
    if q_type == "scene" and not scene_url:
        raise ValueError("scene steps need a 'url' (the scenario page to show; {group} becomes lf, krt or agency)")
    if q_type != "scene" and scene_url:
        raise ValueError("only scene steps can have a 'url'")


def add_question(conn: sqlite3.Connection, question_set_id: str, question_id: str, order_index: int, q_type: str, text: str, image_path: str | None = None, choices: list[dict] | None = None, scene_url: str | None = None) -> None:
    """Insert a question and optional choices (1-9 for choice types, 0 for free_text), or a scene step with its url."""
    if q_type not in VALID_QUESTION_TYPES:
        raise ValueError(f"Invalid question type: {q_type}")
    _validate_scene_url(q_type, scene_url)

    choice_list = choices or []
    _validate_choices_payload(q_type, choice_list)

    with conn:
        conn.execute(
            """
            INSERT INTO questions (id, question_set_id, order_index, type, text, image_path, scene_url)
            VALUES (?, ?, ?, ?, ?, ?, ?);
            """,
            (question_id, question_set_id, order_index, q_type, text, image_path, scene_url),
        )
        for choice in choice_list:
            conn.execute(
                """
                INSERT INTO choices (question_id, id, order_index, label, image_path)
                VALUES (?, ?, ?, ?, ?);
                """,
                (question_id, choice["id"], choice["order_index"], choice["label"], choice.get("image_path")),
            )


def add_choice(conn: sqlite3.Connection, question_id: str, choice_id: str, order_index: int, label: str, image_path: str | None = None) -> None:
    """Add a single choice to a non-free_text question (max 9 choices)."""
    row = conn.execute("SELECT type FROM questions WHERE id = ?;", (question_id,)).fetchone()
    if row is None:
        raise ValueError(f"Question '{question_id}' not found")
    if row[0] == "free_text":
        raise ValueError("Cannot add a choice to a free_text question")

    current_count = conn.execute(
        "SELECT COUNT(*) FROM choices WHERE question_id = ?;", (question_id,)
    ).fetchone()[0]
    if current_count >= MAX_CHOICES:
        raise ValueError(f"Question '{question_id}' already has {MAX_CHOICES} choices")
    if not (1 <= order_index <= MAX_CHOICES):
        raise ValueError(f"Choice order_index must be between 1 and {MAX_CHOICES}")

    with conn:
        conn.execute(
            """
            INSERT INTO choices (question_id, id, order_index, label, image_path)
            VALUES (?, ?, ?, ?, ?);
            """,
            (question_id, choice_id, order_index, label, image_path),
        )


def list_questions(conn: sqlite3.Connection, question_set_id: str) -> list[dict]:
    """Return all questions in a set (ordered by order_index) with nested choices."""
    q_rows = conn.execute(
        """
        SELECT id, question_set_id, order_index, type, text, image_path, parent_question_id
        FROM questions
        WHERE question_set_id = ?
        ORDER BY order_index ASC;
        """,
        (question_set_id,),
    ).fetchall()

    result = []
    for q in q_rows:
        c_rows = conn.execute(
            """
            SELECT id, order_index, label, image_path
            FROM choices
            WHERE question_id = ?
            ORDER BY order_index ASC;
            """,
            (q[0],),
        ).fetchall()
        result.append(
            {
                "id": q[0],
                "question_set_id": q[1],
                "order_index": q[2],
                "type": q[3],
                "text": q[4],
                "image_path": q[5],
                "choices": [
                    {"id": c[0], "order_index": c[1], "label": c[2], "image_path": c[3]}
                    for c in c_rows
                ],
                "parent_question_id": q[6],
                "show_if": [
                    row[0]
                    for row in conn.execute(
                        "SELECT choice_id FROM follow_up_triggers WHERE question_id = ? ORDER BY choice_id;", (q[0],)
                    )
                ],
            }
        )
    return result


def update_question_text(conn: sqlite3.Connection, question_id: str, text: str) -> None:
    """Update the main text of a question."""
    with conn:
        cur = conn.execute("UPDATE questions SET text = ? WHERE id = ?;", (text, question_id))
        if cur.rowcount == 0:
            raise ValueError(f"Question '{question_id}' not found")


def update_question_image(conn: sqlite3.Connection, question_id: str, image_path: str | None) -> None:
    """Update or clear (None) the image path of a question."""
    with conn:
        cur = conn.execute(
            "UPDATE questions SET image_path = ? WHERE id = ?;", (image_path, question_id)
        )
        if cur.rowcount == 0:
            raise ValueError(f"Question '{question_id}' not found")


def update_question_choices(conn: sqlite3.Connection, question_id: str, choices: list[dict]) -> None:
    """Replace choices of a non-free_text question (1-9 choices)."""
    row = conn.execute("SELECT type FROM questions WHERE id = ?;", (question_id,)).fetchone()
    if row is None:
        raise ValueError(f"Question '{question_id}' not found")
    q_type = row[0]
    if q_type == "free_text":
        raise ValueError("Cannot set choices on a free_text question")
    _validate_choices_payload(q_type, choices)

    with conn:
        conn.execute("DELETE FROM choices WHERE question_id = ?;", (question_id,))
        for choice in choices:
            conn.execute(
                """
                INSERT INTO choices (question_id, id, order_index, label, image_path)
                VALUES (?, ?, ?, ?, ?);
                """,
                (question_id, choice["id"], choice["order_index"], choice["label"], choice.get("image_path")),
            )


def update_question_type(conn: sqlite3.Connection, question_id: str, new_type: str) -> None:
    """Change question type; clears existing choices when switching to free_text."""
    if new_type not in VALID_QUESTION_TYPES:
        raise ValueError(f"Invalid question type: {new_type}")
    old = conn.execute("SELECT type FROM questions WHERE id = ?;", (question_id,)).fetchone()
    if "scene" in (new_type, old[0] if old else None):
        raise ValueError("Scene steps are added and removed as steps, not converted to or from questions")

    with conn:
        cur = conn.execute("UPDATE questions SET type = ? WHERE id = ?;", (new_type, question_id))
        if cur.rowcount == 0:
            raise ValueError(f"Question '{question_id}' not found")
        if new_type == "free_text":
            conn.execute("DELETE FROM choices WHERE question_id = ?;", (question_id,))


def remove_question(conn: sqlite3.Connection, question_id: str) -> None:
    """Delete a question and its choices, blocking if responses already exist."""
    resp_count = conn.execute(
        "SELECT COUNT(*) FROM responses WHERE question_id = ?;", (question_id,)
    ).fetchone()[0]
    if resp_count > 0:
        raise ValueError(f"Cannot remove question '{question_id}': {resp_count} response(s) exist")

    with conn:
        cur = conn.execute("DELETE FROM questions WHERE id = ?;", (question_id,))
        if cur.rowcount == 0:
            raise ValueError(f"Question '{question_id}' not found")


def switch_questions(conn: sqlite3.Connection, question_set_id: str, swap_spec: str) -> None:
    """Swap order_index of two questions in the same set using '<idA>-<idB>' format."""
    parts = swap_spec.strip().split("-")
    if len(parts) != 2:
        raise ValueError("Swap format must be '<idA>-<idB>'")

    id_a, id_b = parts[0].strip(), parts[1].strip()
    if not id_a or not id_b or id_a == id_b:
        raise ValueError("Two distinct non-empty question IDs are required")

    rows = conn.execute(
        """
        SELECT id, order_index
        FROM questions
        WHERE question_set_id = ? AND id IN (?, ?);
        """,
        (question_set_id, id_a, id_b),
    ).fetchall()
    if len(rows) != 2:
        raise ValueError("Both question IDs must exist in the selected question set")

    orders = {row[0]: row[1] for row in rows}
    temp_order = min(orders.values()) - 1
    if temp_order >= 0:
        temp_order = -1

    with conn:
        conn.execute("UPDATE questions SET order_index = ? WHERE id = ?;", (temp_order, id_a))
        conn.execute("UPDATE questions SET order_index = ? WHERE id = ?;", (orders[id_a], id_b))
        conn.execute("UPDATE questions SET order_index = ? WHERE id = ?;", (orders[id_b], id_a))


def export_session_json(conn: sqlite3.Connection, session_id: str, output_path: Path | str) -> dict:
    """Export session metadata, questions, participants, and responses to a JSON file."""
    sess_row = conn.execute(
        """
        SELECT id, question_set_id, title, status, current_question_id, updated_at
        FROM sessions
        WHERE id = ?;
        """,
        (session_id,),
    ).fetchone()
    if sess_row is None:
        raise ValueError(f"Session '{session_id}' not found")

    locked_rows = conn.execute(
        """
        SELECT question_id
        FROM session_locked_questions
        WHERE session_id = ?
        ORDER BY locked_at ASC, question_id ASC;
        """,
        (session_id,),
    ).fetchall()

    participant_rows = conn.execute(
        """
        SELECT id, age, created_at
        FROM participants
        WHERE session_id = ?
        ORDER BY created_at ASC, id ASC;
        """,
        (session_id,),
    ).fetchall()

    response_rows = conn.execute(
        """
        SELECT id, participant_id, question_id, answer_text, updated_at
        FROM responses
        WHERE session_id = ?
        ORDER BY id ASC;
        """,
        (session_id,),
    ).fetchall()

    responses = []
    for r in response_rows:
        c_rows = conn.execute(
            "SELECT choice_id FROM response_choices WHERE response_id = ? ORDER BY choice_id ASC;",
            (r[0],),
        ).fetchall()
        responses.append(
            {
                "id": r[0],
                "participant_id": r[1],
                "question_id": r[2],
                "answer_text": r[3],
                "choice_ids": [c[0] for c in c_rows],
                "updated_at": r[4],
            }
        )

    payload = {
        "session": {
            "id": sess_row[0],
            "question_set_id": sess_row[1],
            "title": sess_row[2],
            "status": sess_row[3],
            "current_question_id": sess_row[4],
            "locked_question_ids": [row[0] for row in locked_rows],
            "updated_at": sess_row[5],
        },
        "questions": list_questions(conn, sess_row[1]),
        "participants": [
            {"id": p[0], "age": p[1], "created_at": p[2]} for p in participant_rows
        ],
        "responses": responses,
    }

    out_file = Path(output_path)
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return payload


# =============================================================================
# Interactive 3-Level CLI Menus (Pure Python print() + input())
# =============================================================================


def _prompt_choices() -> list[dict]:
    choices = []
    print(f"Enter 1-{MAX_CHOICES} choices (leave label empty to finish):")
    for idx in range(1, MAX_CHOICES + 1):
        label = input(f"  Choice c{idx} label: ").strip()
        if not label:
            break
        img = input(f"  Choice c{idx} image_path (optional): ").strip() or None
        choices.append({"id": f"c{idx}", "order_index": idx, "label": label, "image_path": img})
    return choices


def _print_questions(questions: list[dict]) -> None:
    if not questions:
        print("  (No questions in this set)")
        return
    for q in questions:
        img_info = f" [img: {q['image_path']}]" if q["image_path"] else ""
        follow = f" [follow-up of {q['parent_question_id']} if {', '.join(q['show_if'])}]" if q["parent_question_id"] else ""
        print(f"  #{q['order_index']} [{q['id']}] ({q['type']}){img_info}{follow}: {q['text']}")
        for c in q["choices"]:
            c_img = f" [img: {c['image_path']}]" if c["image_path"] else ""
            print(f"      - {c['id']}: {c['label']}{c_img}")


def _run_edit_menu(conn: sqlite3.Connection, question_id: str) -> None:
    while True:
        print(f"\n--- Edit Question: {question_id} ---")
        print("  0. Back to Set Menu")
        print("  1. Edit Type")
        print("  2. Edit Question Text")
        print("  3. Edit Image Path")
        print("  4. Edit Choices")
        cmd = input("Select option: ").strip()

        if cmd == "0":
            return
        try:
            if cmd == "1":
                new_type = input(f"New type {VALID_QUESTION_TYPES}: ").strip()
                if new_type == "free_text":
                    confirm = input("Switching to free_text will clear existing choices. Confirm? (y/n): ").strip().lower()
                    if confirm != "y":
                        continue
                update_question_type(conn, question_id, new_type)
                print("Type updated.")
            elif cmd == "2":
                new_text = input("New question text: ").strip()
                update_question_text(conn, question_id, new_text)
                print("Text updated.")
            elif cmd == "3":
                new_img = input("New image_path (leave blank to clear): ").strip() or None
                update_question_image(conn, question_id, new_img)
                print("Image path updated.")
            elif cmd == "4":
                new_choices = _prompt_choices()
                update_question_choices(conn, question_id, new_choices)
                print("Choices updated.")
            else:
                print("Invalid option.")
        except (ValueError, sqlite3.Error) as exc:
            print(f"Error: {exc}")


def _run_set_menu(conn: sqlite3.Connection, qset: dict) -> None:
    set_id = qset["id"]
    while True:
        print(f"\n=== Question Set: {qset['name']} ({set_id}) ===")
        print("  0. Back to Main Menu")
        print("  1. View Questions")
        print("  2. Insert Question")
        print("  3. Edit Question")
        print("  4. Remove Question")
        print("  5. Switch Questions (<idA>-<idB>)")
        cmd = input("Select option: ").strip()

        if cmd == "0":
            return
        try:
            if cmd == "1":
                _print_questions(list_questions(conn, set_id))
            elif cmd == "2":
                q_id = input("Question ID: ").strip()
                order_idx = int(input("Order index (e.g. 1): ").strip())
                q_type = input(f"Type {VALID_QUESTION_TYPES}: ").strip()
                text = input("Scene title: " if q_type == "scene" else "Question text: ").strip()
                url = input("Scene url (use {group} for lf/krt/agency): ").strip() if q_type == "scene" else None
                img = None if q_type == "scene" else input("Image path (optional): ").strip() or None
                choices = _prompt_choices() if q_type in ("single_choice", "multi_select") else []
                add_question(conn, set_id, q_id, order_idx, q_type, text, image_path=img, choices=choices, scene_url=url)
                print(f"Added question '{q_id}'.")
            elif cmd == "3":
                q_id = input("Question ID to edit: ").strip()
                exists = conn.execute(
                    "SELECT 1 FROM questions WHERE id = ? AND question_set_id = ?;", (q_id, set_id)
                ).fetchone()
                if not exists:
                    print(f"Question '{q_id}' not found in set '{set_id}'.")
                else:
                    _run_edit_menu(conn, q_id)
            elif cmd == "4":
                q_id = input("Question ID to remove: ").strip()
                remove_question(conn, q_id)
                print(f"Removed question '{q_id}'.")
            elif cmd == "5":
                spec = input("Enter swap spec (<idA>-<idB>): ").strip()
                switch_questions(conn, set_id, spec)
                print("Swapped questions.")
            else:
                print("Invalid option.")
        except (ValueError, sqlite3.Error) as exc:
            print(f"Error: {exc}")


def import_question_set_from_json(conn: sqlite3.Connection, json_path: Path | str) -> str:
    """Atomically import a question set, questions, and choices from a JSON file."""
    raw = json.loads(Path(json_path).read_text(encoding="utf-8"))
    set_id = str(raw.get("id", "")).strip()
    name = str(raw.get("name", "")).strip()
    questions = raw.get("questions", [])

    if not set_id or not name:
        raise ValueError("JSON must include non-empty 'id' and 'name'")
    if not isinstance(questions, list) or not questions:
        raise ValueError("JSON must include a non-empty 'questions' list")

    # Follow-ups nest under their main question: "follow_ups": [{..., "show_if": ["<parent choice id>"]}].
    # They get order_index values after every main question unless the file sets them.
    # A level question can name the earlier main question it is compared with ("compare_with"); its follow-ups
    # can then set "only_if_changed": true to be asked only of people whose answer differs from that one,
    # or "only_if_same": true to be asked only of people whose answer is the same.
    main_orders = [int(q.get("order_index", i)) for i, q in enumerate(questions, start=1)]
    seen_main_ids: set[str] = set()
    next_follow_up_order = max(main_orders, default=0) + 1
    rows = []
    for default_order, q in enumerate(questions, start=1):
        rows.append((q, default_order, None, []))
        compare_with = str(q.get("compare_with") or "").strip()
        if compare_with and compare_with not in seen_main_ids:
            raise ValueError(f"Question '{q.get('id')}' compare_with must name an earlier main question, got '{compare_with}'")
        if q.get("only_if_changed") or q.get("only_if_same"):
            raise ValueError(f"Question '{q.get('id')}': only_if_changed and only_if_same apply to follow-ups only")
        seen_main_ids.add(str(q.get("id", "")).strip())
        follow_ups = q.get("follow_ups") or []
        if follow_ups and str(q.get("type", "")).strip() in ("free_text", "scene"):
            raise ValueError(f"Question '{q.get('id')}' is {q.get('type')} and cannot have follow_ups")
        parent_choice_ids = {str(c.get("id", "")).strip() for c in q.get("choices") or []}
        for f in follow_ups:
            show_if = [str(cid).strip() for cid in f.get("show_if") or []]
            if not show_if:
                raise ValueError(f"Follow-up '{f.get('id')}' needs a non-empty 'show_if' list of parent choice ids")
            unknown = [cid for cid in show_if if cid not in parent_choice_ids]
            if unknown:
                raise ValueError(f"Follow-up '{f.get('id')}' show_if has unknown choice id(s): {', '.join(unknown)}")
            if f.get("follow_ups"):
                raise ValueError(f"Follow-up '{f.get('id')}' cannot have its own follow_ups (one level only)")
            for flag in ("only_if_changed", "only_if_same"):
                if f.get(flag) and not compare_with:
                    raise ValueError(f"Follow-up '{f.get('id')}' has {flag} but its question has no compare_with")
            if f.get("only_if_changed") and f.get("only_if_same"):
                raise ValueError(f"Follow-up '{f.get('id')}' cannot be both only_if_changed and only_if_same")
            if f.get("compare_with"):
                raise ValueError(f"Follow-up '{f.get('id')}': compare_with applies to main questions only")
            rows.append((f, next_follow_up_order, str(q.get("id", "")).strip(), show_if))
            next_follow_up_order += 1

    with conn:
        conn.execute(
            "INSERT INTO question_sets (id, name, created_at) VALUES (?, ?, ?);",
            (set_id, name, _utc_now()),
        )
        for q, default_order, parent_id, show_if in rows:
            q_id = str(q.get("id", "")).strip()
            q_type = str(q.get("type", "")).strip()
            text = str(q.get("text", "")).strip()
            order_index = int(q.get("order_index", default_order))
            image_path = q.get("image_path") or None
            scene_url = str(q.get("url") or "").strip() or None
            compare_with_id = str(q.get("compare_with") or "").strip() or None
            only_if_changed = 1 if q.get("only_if_changed") else 0
            only_if_same = 1 if q.get("only_if_same") else 0
            raw_choices = q.get("choices") or []
            choices = [
                {
                    "id": str(c.get("id", "")).strip(),
                    "label": str(c.get("label", "")).strip(),
                    "order_index": int(c.get("order_index", idx)),
                    "image_path": c.get("image_path") or None,
                }
                for idx, c in enumerate(raw_choices, start=1)
            ]

            if not q_id or not text:
                raise ValueError("Each question must have non-empty 'id' and 'text'")
            if q_type not in VALID_QUESTION_TYPES:
                raise ValueError(f"Invalid question type '{q_type}'. Must be one of {VALID_QUESTION_TYPES}")
            if q_type == "scene" and parent_id is not None:
                raise ValueError(f"Follow-up '{q_id}' cannot be a scene step")
            _validate_choices_payload(q_type, choices)
            try:
                _validate_scene_url(q_type, scene_url)
            except ValueError as exc:
                raise ValueError(f"'{q_id}': {exc}") from exc

            conn.execute(
                """
                INSERT INTO questions (id, question_set_id, order_index, type, text, image_path, parent_question_id,
                                       scene_url, compare_with_question_id, only_if_changed, only_if_same)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (q_id, set_id, order_index, q_type, text, image_path, parent_id, scene_url, compare_with_id, only_if_changed,
                 only_if_same),
            )
            for choice in choices:
                conn.execute(
                    """
                    INSERT INTO choices (question_id, id, order_index, label, image_path)
                    VALUES (?, ?, ?, ?, ?);
                    """,
                    (q_id, choice["id"], choice["order_index"], choice["label"], choice["image_path"]),
                )
            for choice_id in show_if:
                conn.execute(
                    "INSERT INTO follow_up_triggers (question_id, parent_question_id, choice_id) VALUES (?, ?, ?);",
                    (q_id, parent_id, choice_id),
                )

    return set_id


def run_cli(db_path: Path | str) -> None:
    """Run the 3-level interactive CLI menu."""
    conn = init_db(db_path)
    try:
        while True:
            sets = list_question_sets(conn)
            print("\n========== UCR Workshop DB Manager ==========")
            print("  0. Exit")
            for idx, qset in enumerate(sets, start=1):
                print(f"  {idx}. {qset['name']} ({qset['id']})")
            print("  a. Create new Question Set")
            print("  i. Import Question Set from JSON")
            print("  e. Export Session JSON")
            cmd = input("Select option: ").strip()

            if cmd == "0":
                print("Bye!")
                return
            try:
                if cmd.lower() == "a":
                    set_id = input("New Set ID (e.g. dec19_v1): ").strip()
                    name = input("Set Name: ").strip()
                    create_question_set(conn, set_id, name)
                    print(f"Created question set '{name}' ({set_id}).")
                elif cmd.lower() == "i":
                    json_path = input("JSON file path (e.g. samples/smoke_test_set.json): ").strip()
                    imported_id = import_question_set_from_json(conn, json_path)
                    print(f"Imported question set '{imported_id}' from {json_path}.")
                elif cmd.lower() == "e":
                    sess_id = input("Session ID to export: ").strip()
                    out_path = input("Output JSON path: ").strip()
                    export_session_json(conn, sess_id, out_path)
                    print(f"Exported session '{sess_id}' to {out_path}.")
                elif cmd.isdigit() and 1 <= int(cmd) <= len(sets):
                    _run_set_menu(conn, sets[int(cmd) - 1])
                else:
                    print("Invalid option.")
            except (ValueError, sqlite3.Error, OSError, json.JSONDecodeError) as exc:
                print(f"Error: {exc}")
    finally:
        conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Manage UCR Workshop SQLite question sets and exports.")
    parser.add_argument("--db", default=os.getenv("DB_PATH", str(DEFAULT_DB_PATH)), help="Path to SQLite DB file")
    parser.add_argument("--import", dest="import_path", help="Import a question set from a JSON file and exit")
    parser.add_argument("--export-model", dest="export_sessions", metavar="SID,SID",
                        help="Write the model's CSV files for these sessions (combined) into --out and exit")
    parser.add_argument("--out", default="export", help="Folder for --export-model (default: ./export)")
    args = parser.parse_args()

    if args.export_sessions:
        from app.services.export_service import build_export  # the app package is only needed for this command

        conn = init_db(args.db)
        conn.row_factory = sqlite3.Row  # the app's repositories read rows by column name
        try:
            files = build_export(conn, [s.strip() for s in args.export_sessions.split(",") if s.strip()])
        finally:
            conn.close()
        out = Path(args.out)
        out.mkdir(parents=True, exist_ok=True)
        for name, content in files.items():
            (out / name).write_bytes(content)
        print(f"Wrote {', '.join(files)} to {out}/")
        return

    if args.import_path:
        conn = init_db(args.db)
        try:
            set_id = import_question_set_from_json(conn, args.import_path)
            print(f"Imported question set '{set_id}' into {args.db}.")
        finally:
            conn.close()
        return

    run_cli(args.db)


if __name__ == "__main__":
    main()
