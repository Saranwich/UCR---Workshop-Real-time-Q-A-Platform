# T2 Design: Session Engine & Host Control API

## 1. เป้าหมายและขอบเขต (Goal & Scope)

สร้างแกนกลางควบคุมจังหวะของห้องแบบ **Host-Paced** (`Session Engine`) และ HTTP API ฝั่งผู้จัดงานผ่าน FastAPI โดยเชื่อมตรงกับ SQLite schema จาก T1 (`sessions`, `session_locked_questions`, `questions`, `choices`)

หลักการออกแบบสำคัญของ T2:
- **SQLite เป็น Single Source of Truth:** สถานะห้อง (`LOBBY`, `IN_PROGRESS`, `ENDED`), ข้อคำถามปัจจุบัน (`current_question_id`), และรายชื่อข้อที่ถูกล็อกถาวร (`session_locked_questions`) ถูกบันทึกลง SQLite ทุกครั้งที่เปลี่ยนสถานะ ทำให้รีเฟรชหน้าจอหรือรีสตาร์ตเซิร์ฟเวอร์แล้วสถานะไม่หลุด
- **แยก Navigation ออกจาก Answerability:** การล็อกข้อเป็นแบบ **ถาวร (Permanent Lock — ไม่มีปุ่มปลดล็อก)** แต่ Host สามารถกด `/prev` ย้อนกลับไปดูข้อที่ล็อกแล้วเพื่อเปิดผลบน Big Screen ได้ โดยข้อนั้นจะยังคงสถานะล็อกอยู่ (T3 จะใช้สถานะนี้บล็อกไม่ให้ผู้เข้าร่วมส่งหรือแก้คำตอบ)
- **Layered Architecture ชัดเจน:** แยก `apis/` (HTTP + Auth) ออกจาก `services/` (Business Logic & State Machine) และ `database/` (SQL Repository + Connection) ไม่เขียน raw SQL ใน Router และไม่เรียก `sqlite3.connect()` ใน Service

---

## 2. State Machine Diagrams (Mermaid)

### 2.1 Session Lifecycle State Machine

```mermaid
stateDiagram-v2
    [*] --> LOBBY : POST /api/sessions

    LOBBY --> IN_PROGRESS : POST /start (set first question)
    LOBBY --> ENDED : POST /end (cancel before start)

    state IN_PROGRESS {
        [*] --> ViewingQuestion
        ViewingQuestion --> ViewingQuestion : POST /next (not last question)
        ViewingQuestion --> ViewingQuestion : POST /prev (not first question)
        ViewingQuestion --> ViewingQuestion : POST /lock (idempotent permanent lock)
    }

    IN_PROGRESS --> ENDED : POST /end

    ENDED --> [*] : Terminal state (all mutations return 409)
```

### 2.2 Per-Question Lock Lifecycle (Permanent)

```mermaid
stateDiagram-v2
    [*] --> UNLOCKED : Question exists in question_set
    UNLOCKED --> LOCKED : POST /lock (INSERT INTO session_locked_questions)
    LOCKED --> LOCKED : POST /lock again (Idempotent 200 OK)
    note right of LOCKED
        Permanent lock (no unlock API).
        Host can still /prev to view results,
        but participants cannot submit/edit in T3.
    end note
```

---

## 3. API Contract

### 3.1 Endpoints Summary

| Method | Endpoint | Host Auth | Success Status | หน้าที่ |
| :--- | :--- | :---: | :---: | :--- |
| `POST` | `/api/sessions` | Required | `201 Created` | สร้างห้องใหม่ในสถานะ `LOBBY` จาก `question_set_id` |
| `GET` | `/api/sessions/{session_id}` | Public | `200 OK` | อ่านสถานะห้องปัจจุบัน (ใช้ตอนรีเฟรชหน้าจอทั้ง Host, Participant, Big Screen) |
| `POST` | `/api/sessions/{session_id}/start` | Required | `200 OK` | เปลี่ยน `LOBBY` เป็น `IN_PROGRESS` และชี้ไปข้อแรก (`MIN(order_index)`) |
| `POST` | `/api/sessions/{session_id}/next` | Required | `200 OK` | ขยับไปข้อถัดไปตาม `order_index` (เฉพาะตอน `IN_PROGRESS`) |
| `POST` | `/api/sessions/{session_id}/prev` | Required | `200 OK` | ย้อนไปข้อก่อนหน้าตาม `order_index` (ย้อนดูข้อที่ล็อกแล้วได้) |
| `POST` | `/api/sessions/{session_id}/lock` | Required | `200 OK` | ล็อกข้อปัจจุบันถาวรใน `session_locked_questions` (Idempotent) |
| `POST` | `/api/sessions/{session_id}/end` | Required | `200 OK` | จบห้อง (`LOBBY` หรือ `IN_PROGRESS` เป็น `ENDED`) |

> **หมายเหตุเรื่อง Public Read (`GET /api/sessions/{session_id}`):** เปิดให้อ่านได้โดยไม่ต้องใช้ `X-Host-Pin` เพราะใน T3–T5 ทั้งมือถือผู้เข้าร่วมและ Big Screen ต้องยิง endpoint นี้ตอนโหลดหน้าหรือรีเฟรชเพื่อดึงสถานะห้องล่าสุด

### 3.2 Request & Response Payloads

#### `POST /api/sessions` Request Body
```json
{
  "question_set_id": "dec19_v1",
  "title": "UCR Workshop 19 Dec"
}
```
- `question_set_id`: ต้องมีอยู่จริงในตาราง `question_sets` (ถ้าไม่เจอคืน `404 Not Found`)
- `title`: non-empty string (trim whitespace, ถ้าว่างคืน `422 Unprocessable Entity`)
- `session.id`: ระบบสร้างอัตโนมัติ (short URL-safe UUID เช่น `uuid4().hex[:8]`)

#### Standard Response (`SessionStateResponse`)
ทุก endpoint ด้านบนคืนโครงสร้าง `SessionStateResponse` แบบเดียวกัน เพื่อให้ฝั่ง Frontend นำไปอัปเดตหน้าจอได้ทันทีโดยไม่ต้องยิง `GET` ซ้ำ:

```json
{
  "id": "a1b2c3d4",
  "question_set_id": "dec19_v1",
  "title": "UCR Workshop 19 Dec",
  "status": "IN_PROGRESS",
  "current_question_id": "q1",
  "current_question_index": 1,
  "total_questions": 5,
  "is_current_question_locked": false,
  "locked_question_ids": [],
  "current_question": {
    "id": "q1",
    "order_index": 1,
    "type": "single_choice",
    "text": "คุณสนใจหัวข้อไหนมากที่สุด?",
    "image_url": "/static/images/q1.png",
    "choices": [
      {
        "id": "c1",
        "order_index": 1,
        "label": "System Design",
        "image_url": null
      }
    ]
  },
  "updated_at": "2026-12-19T09:00:00+00:00"
}
```
- เมื่ออยู่ในสถานะ `LOBBY`: `current_question_id = null`, `current_question_index = null`, `current_question = null`, `is_current_question_locked = false`
- `image_url` ทุกจุดผ่าน `resolve_image_url()` จาก T1 เสมอ (ถ้าไฟล์รูปหายบน disk จะคืน `null` พร้อม log `WARNING` โดยไม่ทำให้ API พัง)

---

## 4. Host Authentication Design

- **Config (`app/config.py`):** อ่าน `HOST_PIN` จาก environment variable (รองรับ `.env` สำหรับรันในเครื่อง) ห้าม hardcode secret ลงใน source code
- **Header:** Client ส่ง `X-Host-Pin: <pin>` มาในทุก mutating endpoint ของ Host
- **Verification (`app/apis/sessions.py`):**
  1. ถ้า `HOST_PIN` ไม่ได้ถูกตั้งค่า (ว่าง) ให้ fail-closed คืน `500 Internal Server Error` (กันกรณี deploy แล้วลืมตั้ง env จนใครก็เข้าได้)
  2. ถ้าไม่มี Header `X-Host-Pin` หรือค่าไม่ตรง ให้คืน `401 Unauthorized`
  3. เปรียบเทียบค่าด้วย `hmac.compare_digest(provided_pin, expected_pin)` เพื่อป้องกัน timing attack

---

## 5. Request Flow Sequence (Mermaid)

```mermaid
sequenceDiagram
    actor Host
    participant Router as app/apis/sessions.py
    participant Service as app/services/session_service.py
    participant Repo as app/database/session_repo.py
    participant DB as SQLite (.db)

    Host->>Router: POST /api/sessions/{id}/next (Header: X-Host-Pin)
    Router->>Router: require_host_pin(x_host_pin, settings)
    alt Missing or wrong PIN
        Router-->>Host: 401 Unauthorized
    else Valid PIN
        Router->>Service: next_question(conn, session_id, static_dir)
        Service->>Repo: get_session(conn, session_id)
        Repo->>DB: SELECT * FROM sessions WHERE id = ?
        DB-->>Repo: session row
        Service->>Repo: list_questions_by_set(conn, question_set_id)
        Repo->>DB: SELECT * FROM questions ORDER BY order_index ASC
        DB-->>Repo: ordered questions
        alt status != IN_PROGRESS or already at last question
            Service-->>Router: raise InvalidStateTransitionError
            Router-->>Host: 409 Conflict
        else Valid transition
            Service->>Repo: update_session_state(conn, session_id, next_q_id, updated_at)
            Repo->>DB: UPDATE sessions SET current_question_id = ?, updated_at = ?
            DB-->>Repo: committed
            Service-->>Router: SessionStateResponse
            Router-->>Host: 200 OK (SessionStateResponse)
        end
    end
```

---

## 6. Module & Function Contracts (Mermaid)

```mermaid
classDiagram
    class AppMain {
        <<app/main.py>>
        +create_app(settings: Settings | None) FastAPI
    }

    class Config {
        <<app/config.py>>
        +Settings
        +db_path: Path
        +static_dir: Path
        +host_pin: str
        +load_settings() Settings
    }

    class DatabaseCore {
        <<app/database/db.py>>
        +init_db(db_path: Path | str) sqlite3.Connection
        +open_connection(db_path: Path | str) sqlite3.Connection
        +get_db(request: Request) Iterator~sqlite3.Connection~
        +resolve_image_url(image_path: str | None, static_dir: Path, context_id: str) str | None
    }

    class SessionRepo {
        <<app/database/session_repo.py>>
        +question_set_exists(conn, question_set_id: str) bool
        +create_session(conn, session_id: str, question_set_id: str, title: str, updated_at: str) dict
        +get_session(conn, session_id: str) dict | None
        +list_questions_for_set(conn, question_set_id: str) list~dict~
        +list_choices_for_question(conn, question_id: str) list~dict~
        +list_locked_question_ids(conn, session_id: str) list~str~
        +update_session_state(conn, session_id: str, status: str, current_question_id: str | None, updated_at: str) None
        +lock_question(conn, session_id: str, question_id: str, locked_at: str) None
    }

    class SessionSchemas {
        <<app/schemas/session.py>>
        +CreateSessionRequest
        +ChoiceResponse
        +QuestionResponse
        +SessionStateResponse
    }

    class SessionService {
        <<app/services/session_service.py>>
        +SessionNotFoundError
        +QuestionSetNotFoundError
        +EmptyQuestionSetError
        +InvalidStateTransitionError
        +create_session(conn, question_set_id: str, title: str, static_dir: Path) SessionStateResponse
        +get_session_state(conn, session_id: str, static_dir: Path) SessionStateResponse
        +start_session(conn, session_id: str, static_dir: Path) SessionStateResponse
        +next_question(conn, session_id: str, static_dir: Path) SessionStateResponse
        +prev_question(conn, session_id: str, static_dir: Path) SessionStateResponse
        +lock_current_question(conn, session_id: str, static_dir: Path) SessionStateResponse
        +end_session(conn, session_id: str, static_dir: Path) SessionStateResponse
    }

    class SessionsRouter {
        <<app/apis/sessions.py>>
        +router: APIRouter
        +get_settings(request: Request) Settings
        +require_host_pin(x_host_pin: str | None, settings: Settings) None
        +create_session_endpoint()
        +get_session_endpoint()
        +start_session_endpoint()
        +next_question_endpoint()
        +prev_question_endpoint()
        +lock_question_endpoint()
        +end_session_endpoint()
    }

    AppMain --> Config
    AppMain --> DatabaseCore
    AppMain --> SessionsRouter
    SessionsRouter --> Config
    SessionsRouter --> DatabaseCore
    SessionsRouter --> SessionService
    SessionsRouter --> SessionSchemas
    SessionService --> SessionRepo
    SessionService --> DatabaseCore
    SessionService --> SessionSchemas
```

**ข้อสังเกตทางสถาปัตยกรรม:**
- `app/main.py` ใช้รูปแบบ **App Factory (`create_app(settings)`)** เพื่อให้งานทดสอบ (`pytest`) ส่ง `Settings(db_path=tmp_path / "test.db", host_pin="test-pin", ...)` เข้าไปได้โดยตรงโดยไม่ต้องพึ่ง global state
- **No Connection Pool + Single Worker (`--workers 1`):** SQLite เป็นไฟล์บน disk จึงเปิด-ปิดใหม่ต่อ request ผ่าน `get_db()` (ใช้ `yield` + `finally: conn.close()`) และรัน Uvicorn แค่ 1 worker เพื่อให้ WebSocket (T4) แชร์สถานะใน RAM เดียวกันและไม่แย่ง file lock ของ SQLite

---

## 7. Edge Cases & Error Handling Matrix

| # | สถานการณ์ (Edge Case) | HTTP Status | พฤติกรรมที่คาดหวัง |
| :---: | :--- | :---: | :--- |
| 1 | ไม่มี Header `X-Host-Pin` หรือ PIN ผิด | `401 Unauthorized` | บล็อกตั้งแต่ Dependency ไม่แตะ DB |
| 2 | `HOST_PIN` ไม่ได้ตั้งค่าใน env | `500 Internal Server Error` | Fail-closed ไม่ยอมให้ผ่าน |
| 3 | สร้างห้องด้วย `question_set_id` ที่ไม่มีอยู่ | `404 Not Found` | คืน error message ชัดเจน ไม่สร้าง row ใน `sessions` |
| 4 | เรียก API ด้วย `session_id` ที่ไม่มีอยู่ | `404 Not Found` | คืน `404` ทุก endpoint |
| 5 | กด `/start` กับชุดคำถามที่ยังไม่มีคำถามเลย (0 ข้อ) | `400 Bad Request` | สถานะยังเป็น `LOBBY` เหมือนเดิม |
| 6 | กด `/start` ซ้ำตอนอยู่ `IN_PROGRESS` หรือ `ENDED` | `409 Conflict` | Strict transition ไม่อนุญาตให้ start ซ้ำ |
| 7 | กด `/next`, `/prev`, `/lock` ตอนอยู่ `LOBBY` หรือ `ENDED` | `409 Conflict` | ทำได้เฉพาะตอน `IN_PROGRESS` เท่านั้น |
| 8 | กด `/next` ตอนอยู่ข้อสุดท้ายแล้ว | `409 Conflict` | ไม่ข้ามไป `ENDED` อัตโนมัติ (กันกดเบิ้ลจบงาน) Host ต้องกด `/end` เอง |
| 9 | กด `/prev` ตอนอยู่ข้อแรกแล้ว | `409 Conflict` | `current_question_id` ยังอยู่ที่ข้อแรก |
| 10 | กด `/prev` ย้อนกลับไปข้อที่ล็อกไปแล้ว | `200 OK` | `current_question_id` ขยับกลับไปข้อนั้นได้ แต่ `is_current_question_locked` เป็น `true` และข้อมูลใน `session_locked_questions` ยังอยู่ครบ |
| 11 | กด `/lock` ซ้ำบนข้อที่ล็อกไปแล้ว | `200 OK` | Idempotent (`INSERT OR IGNORE`) ไม่เกิด duplicate error |
| 12 | กด `/end` ซ้ำตอนอยู่ `ENDED` แล้ว | `409 Conflict` | `ENDED` เป็น terminal state |
| 13 | รีเฟรชหน้าจอหรือรีสตาร์ตแอปแล้วยิง `GET /api/sessions/{id}` | `200 OK` | คืน `status`, `current_question`, และ `locked_question_ids` ตรงกับใน SQLite 100% |
| 14 | ไฟล์รูปของคำถามหรือตัวเลือกหายไปจาก `static/` | `200 OK` | `image_url` เป็น `null` และ log `WARNING` (ตาม contract จาก T1) |
