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
