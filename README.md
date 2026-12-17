# Workshop Q&A Platform

## Background
We are running a workshop to gather opinions and decision-making data from a group of 30 to 40 participants.

During a live session, we want everyone to stay focused on the room and the facilitator instead of looking down at their phones and rushing through all the questions on their own. To make this work, we are building a simple web platform where the facilitator controls the pace—opening one question at a time so the whole room moves forward together.

## Project Overview
- **MVP1:** The main platform for running live, facilitator-led Q&A sessions and collecting anonymous answers.
- **EXP1:** A visual showcase built on top of the main platform, turning live answers into a simple interactive scene that shows how the whole group decides together.

## Tech Stack (MVP1)
- **Backend:** FastAPI + Uvicorn (`--workers 1`), Native WebSocket broadcast (`ConnectionManager`)
- **Database:** SQLite (raw SQL, WAL mode, Foreign Keys, `busy_timeout = 5000`, external Docker volume)
- **Frontend:** Vanilla HTML / CSS / JavaScript (3 views: `/host`, `/s/{session_id}`, `/screen/{session_id}`) + Offline SVG QR Code (`segno`)

## Quick Start (Local Development)

1. **Install dependencies:**
   ```bash
   uv sync
   ```
2. **Create a question set in SQLite (`data/workshop.db`):**
   ```bash
   uv run python manage_db.py
   ```
3. **Start the server:**
   ```bash
   HOST_PIN=1234 uv run uvicorn app.main:create_app --factory --reload --workers 1
   ```
4. **Open the 3 views:**
   - **Host Control Panel:** `http://127.0.0.1:8000/host`
   - **Big Screen (Pure Listener):** `http://127.0.0.1:8000/screen/<session_id>`
   - **Participant Mobile:** `http://127.0.0.1:8000/s/<session_id>`

## Follow-up Questions

A question can have follow-ups that only participants who picked certain choices see, inside the same step:

- The host still steps through main questions only. **Next** skips follow-ups.
- After answering, a participant whose choice reveals follow-ups answers them right away. Everyone else sees "ตอบครบแล้ว" and waits.
- The host panel shows **ตอบครบทั้งข้อ** (participants who answered the question and every follow-up it revealed). Its badge turns green, "ครบแล้ว กด Next ได้", once everyone who joined is done. A phone that left still counts as not done, so the badge shows how many are missing.
- Changing the main answer away from a trigger choice deletes that participant's follow-up answers. Locking the main question also locks its follow-ups.
- One level only: a follow-up cannot have its own follow-ups. A `free_text` question cannot have follow-ups.

### Showing results

- **While people answer:** the big screen shows only "ตอบแล้ว X / N คน", so nobody follows the crowd. The host panel always shows live results.
- **After lock:** the host presses **Lock & Reveal** and the big screen shows the bars. The most chosen choice is tagged "มากที่สุด". Each follow-up appears right under the choice that revealed it, as a share of the people who were asked, not the whole room.
- **Small follow-ups:** a follow-up answered by fewer than 3 people shows no numbers on the big screen, so nobody can tell who answered. `MIN_GROUP_TO_SHOW` in `app/services/stats_service.py` sets the limit.
- **Why this is enforced on the server:** `/screen/<id>` needs no PIN, so the server sends the screen nothing before lock.
- **When the session ends:** the big screen shows a summary of every locked question (`GET /api/sessions/<id>/summary`, same rules).

In the import JSON, nest them under the main question with `show_if` listing the parent choice ids (see `samples/follow_up_set.json`):

```json
{ "id": "q_go", "type": "single_choice", "text": "จะไปพื้นที่ส่วนกลางไหม?",
  "choices": [{ "id": "go", "label": "ไป" }, { "id": "stay", "label": "ไม่ไป" }],
  "follow_ups": [
    { "id": "q_go_when", "show_if": ["go"], "type": "single_choice", "text": "จะไปช่วงไหน?",
      "choices": [{ "id": "am", "label": "เช้า" }, { "id": "pm", "label": "บ่าย" }] }
  ] }
```

Existing databases get the new `questions.parent_question_id` column automatically on startup.

## Scene Steps, Groups and Jumping

A lineup can mix question steps with **scene steps**: pages from the scenario team shown full screen on the big screen. One **Next** walks through both.

- **Scene step:** the big screen shows the page at the step's `url` in a full-screen frame. Phones show "ดูที่จอใหญ่" and the scene title. A scene takes no answers and cannot be locked.
- **Groups:** when creating a session the host picks its group: `lf` (หลังแฟลตร่วมพัฒนา), `krt` (คนรักถิ่น), `agency` (หน่วยงาน), or none for a practice session. `{group}` in a scene `url` is replaced with it, so the same lineup opens `?room=lf` in one room and `?room=krt` in the other. A practice session leaves it empty.
- **Jumping:** the host's step list jumps to any step, for example back to a scene to explain again. The first jump remembers where the host was; **กลับไปขั้นที่ค้างไว้** goes back there. This lives in the host's browser tab (`sessionStorage`), not on the server.
- **Jumping back to a revealed question:** it stays locked. Phones show their own answer, read-only.
- **Scenario pages:** put them in `static/scenes/` (served at `/static/scenes/...`; Docker mounts `./static`). The page is chosen entirely by its link, so a scenario page should read `room` and `scene` from its URL. `static/scenes/example.html` is a stand-in page that shows both.

In the import JSON a scene step has `type: "scene"`, a title in `text`, and a `url` (see `samples/scene_lineup.json`):

```json
{ "id": "s_intro", "type": "scene", "text": "นี่คือชุมชนของเรา", "url": "/static/scenes/example.html?room={group}&scene=intro" }
```

Main questions and scene steps are numbered together ("ขั้นที่ 3 / 16"); the summary numbers question steps only. Existing databases get `questions.scene_url` and `sessions.group_code` on startup.

## Combined Summary

When the groups meet at the end, open `/combined?sessions=<id>,<id>,<id>` (the host panel's **สรุปรวมทุกกลุ่ม** form builds it and remembers each group's latest session on that machine). Only the sessions in the link appear, so practice sessions never leak in.

- The two resident groups (`lf`, `krt`) share a lineup: each revealed question appears once with both groups' results side by side. A question one group has not revealed shows "ยังไม่เปิดผลข้อนี้" in its column.
- The agency session, and any other session in the link, follows in its own section.
- It is built from each session's `/summary`, so the big-screen rules apply: locked questions only, small follow-ups without numbers.

## Running Tests & 40-User Concurrency Check

- **Automated test suite (T1–T6):**
  ```bash
  uv run pytest -v
  ```
- **Live 40-user WebSocket + HTTP burst load test:**
  ```bash
  uv run python scripts/load_test.py --base-url http://127.0.0.1:8000 --pin 1234 --users 40 --question-set demo1
  ```

## Docker & AWS EC2 Deployment

1. Copy `.env.example` to `.env` and set a strong `HOST_PIN`:
   ```bash
   cp .env.example .env
   mkdir -p data static/images
   ```
2. Seed your workshop question set into the mounted SQLite volume:
   ```bash
   docker compose run --rm app uv run --no-sync python manage_db.py
   ```
3. Build and start the container:
   ```bash
   docker compose up -d --build
   curl http://localhost:8000/health
   ```

For full AWS EC2 setup, Security Group ports, and backup/export steps, see [`docs/T6-design.md`](./docs/T6-design.md).

## Documentation
- [T1 Design](./docs/T1-design.md) — SQLite Schema & `manage_db.py`
- [T2 Design](./docs/T2-design.md) — Session Engine & Host Control API
- [T3 Design](./docs/T3-design.md) — Participant Flow & Response API
- [T4 Design](./docs/T4-design.md) — Real-time WebSocket Broadcast
- [T5 Design](./docs/T5-design.md) — Frontend 3 Views
- [T6 Design](./docs/T6-design.md) — Docker, Concurrency Check & AWS EC2 Deploy
