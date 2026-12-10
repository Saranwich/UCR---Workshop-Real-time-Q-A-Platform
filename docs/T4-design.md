# T4 Design: Real-time WebSocket Broadcast

## 1. เป้าหมายและขอบเขต (Goal & Scope)

สร้างระบบ **WebSocket Broadcast** แบบ real-time ใน FastAPI เพื่อกระจายสถานะห้องและสถิติการตอบไปยังหน้าจอทั้ง 3 กลุ่ม (`participant`, `host`, `screen`) ทันทีที่ข้อมูลใน SQLite เปลี่ยนแปลงจาก HTTP API ของ T2 และ T3

หลักการออกแบบสำคัญของ T4:
- **Hybrid Architecture (HTTP เขียน, WebSocket กระจาย):** Client ยังคงส่งคำสั่งเปลี่ยนสถานะและส่งคำตอบผ่าน HTTP REST (T2/T3) เพื่อคงความง่ายในการ validate และจัดการ transaction ส่วน WebSocket ทำหน้าที่ **server-push broadcast อย่างเดียว** (หน้าจอกลาง `screen` เป็น pure listener)
- **Role-Based Fan-out:** `ConnectionManager` แยกเก็บ WebSocket connections ตาม `(session_id, role)` ได้แก่ `participant`, `host`, และ `screen` เพื่อกระจาย event ให้ถูกกลุ่ม
- **Anti-Bias on Mobile:** มือถือผู้เข้าร่วม (`participant`) จะได้รับเฉพาะ `session_updated` เท่านั้น **ไม่ได้รับ** `stats_updated` ส่วน `host` และ `screen` จะได้รับทั้ง `session_updated` และ `stats_updated` (พร้อมผลรวม `results` ทันทีตามการตัดสินใจออกแบบเพื่อความเรียบง่ายหน้างาน)
- **Single-Worker In-Memory Manager:** เก็บ `ConnectionManager` ไว้ใน `app.state.ws_manager` (รัน Uvicorn ด้วย `--workers 1`) ทำให้ทุก HTTP endpoint และ WebSocket connection ใช้งาน manager ตัวเดียวกันใน process เดียว และแยกอิสระต่อ `create_app()` ในการทดสอบ

---

## 2. Sequence Diagram (Mermaid)

```mermaid
sequenceDiagram
    actor H as Host (HTTP + WS)
    actor S as Big Screen (WS pure listener)
    actor P as Participant (HTTP + WS)
    participant API as FastAPI (T2/T3 + WS)
    participant CM as ConnectionManager
    participant DB as SQLite

    Note over P,S: 1. Initial Connect (Latecomer / Screen Open)
    S->>API: WS /ws/sessions/{sid}?role=screen
    API->>DB: Verify session exists + load state & stats
    API->>CM: connect(sid, "screen", ws)
    API-->>S: push session_updated + stats_updated

    Note over H,DB: 2. Host Changes Question (T2 HTTP -> Broadcast)
    H->>API: POST /api/sessions/{sid}/next (X-Host-Pin)
    API->>DB: Commit next question
    API->>CM: broadcast session_updated (all roles)
    CM-->>P: {event: "session_updated", data: SessionState}
    CM-->>H: {event: "session_updated", data: SessionState}
    CM-->>S: {event: "session_updated", data: SessionState}
    API->>CM: broadcast stats_updated (host + screen)
    CM-->>H: {event: "stats_updated", data: SessionStats}
    CM-->>S: {event: "stats_updated", data: SessionStats}

    Note over P,S: 3. Participant Answers (T3 HTTP -> Stats Broadcast)
    P->>API: PUT /api/sessions/{sid}/responses
    API->>DB: Atomic upsert response
    API->>CM: broadcast stats_updated (host + screen only)
    CM-->>H: {event: "stats_updated", data: SessionStats}
    CM-->>S: {event: "stats_updated", data: SessionStats}

    Note over CM: 4. Dead Socket Cleanup
    Note right of CM: If any ws.send_json() raises error,<br/>CM disconnects that socket safely<br/>without failing other clients or HTTP response.
```

---

## 3. WebSocket Endpoint & Connection Contract

### 3.1 Endpoint
`WS /ws/sessions/{session_id}?role={participant|host|screen}[&pin={HOST_PIN}]`

| เงื่อนไข | พฤติกรรมของ Server | WebSocket Close Code |
| :--- | :--- | :---: |
| `role` ไม่อยู่ใน `{"participant", "host", "screen"}` | ปิดสายทันที | `4000` |
| `role == "host"` แต่ `HOST_PIN` ไม่ถูกตั้งค่า หรือ `pin` ไม่ตรง | ปิดสายทันที (constant-time compare) | `4001` |
| `session_id` ไม่มีอยู่จริงใน SQLite | ปิดสายทันที | `4004` |
| เงื่อนไขผ่านทั้งหมด | `accept()`, ลงทะเบียนใน `ConnectionManager`, และส่ง Initial Push ทันที | เปิดสายค้างไว้ |

> **หมายเหตุเรื่อง `?pin=...` (Intentional Trade-off):** Browser native `WebSocket` API ไม่รองรับการแนบ custom HTTP header อย่าง `X-Host-Pin` จึงจงใจส่ง `pin` ผ่าน query param สำหรับ `role=host` เนื่องจากระบบนี้ใช้เฉพาะหน้างานเวิร์กชอป (ephemeral, ไม่ได้เปิดบริการสาธารณะ 24/7) และไม่ได้เก็บข้อมูลส่วนบุคคลที่อ่อนไหว

### 3.2 Initial Push (ตอนต่อสายสำเร็จ)
- ทุก role ได้รับ `session_updated` ทันที 1 ครั้ง
- `host` และ `screen` ได้รับ `stats_updated` ตามทันทีอีก 1 ครั้ง (รองรับคนมาสายและหน้าจอกลางที่เปิดทีหลัง)

---

## 4. Event JSON Payloads

ทุกข้อความที่ส่งผ่าน WebSocket ใช้รูปแบบ envelope เดียวกันคือ `{"event": "<name>", "data": { ... }}`

### 4.1 `session_updated`
```json
{
  "event": "session_updated",
  "data": {
    "id": "a1b2c3d4",
    "question_set_id": "dec19_v1",
    "title": "UCR Workshop 19 Dec",
    "status": "IN_PROGRESS",
    "current_question_id": "q1",
    "current_question_index": 1,
    "total_questions": 3,
    "is_current_question_locked": false,
    "locked_question_ids": [],
    "current_question": { "...": "same SessionStateResponse as T2" },
    "updated_at": "2026-12-19T09:00:00+00:00"
  }
}
```

### 4.2 `stats_updated`
```json
{
  "event": "stats_updated",
  "data": {
    "session_id": "a1b2c3d4",
    "current_question_id": "q1",
    "total_participants": 32,
    "answered_count": 24,
    "results": {
      "question_id": "q1",
      "question_type": "single_choice",
      "choice_counts": [
        { "choice_id": "c1", "label": "Option A", "count": 15 },
        { "choice_id": "c2", "label": "Option B", "count": 9 }
      ],
      "free_text_answers": []
    }
  }
}
```
- เมื่อห้องอยู่ `LOBBY` (`current_question_id == null`): `answered_count = 0` และ `results = null`
- สำหรับข้อ `single_choice` และ `multi_select`: `choice_counts` เรียงตาม `choices.order_index ASC` และแสดงครบทุกช้อยส์ (แม้ `count == 0`)
- สำหรับข้อ `free_text`: `choice_counts = []` และ `free_text_answers` เก็บรายการคำตอบที่ไม่ว่างเรียงตาม `responses.updated_at ASC`

---

## 5. Trigger Matrix (HTTP Endpoints -> Broadcast)

| HTTP Endpoint | `session_updated` (ทุก role) | `stats_updated` (`host`, `screen`) |
| :--- | :---: | :---: |
| `POST /api/sessions/{sid}/start` | ส่ง | ส่ง |
| `POST /api/sessions/{sid}/next` | ส่ง | ส่ง |
| `POST /api/sessions/{sid}/prev` | ส่ง | ส่ง |
| `POST /api/sessions/{sid}/lock` | ส่ง | ส่ง |
| `POST /api/sessions/{sid}/end` | ส่ง | ส่ง |
| `POST /api/sessions/{sid}/join` | ไม่ส่ง | ส่ง |
| `PUT /api/sessions/{sid}/responses` | ไม่ส่ง | ส่ง |

> **Sync-to-Async Integration:** เปลี่ยน route handlers ที่มีการ broadcast ใน `app/apis/sessions.py` และ `app/apis/participants.py` เป็น `async def` เพื่อให้สามารถ `await ws_manager.broadcast(...)` บน event loop เดียวกันกับ WebSocket ได้อย่างสะอาดโดยไม่ต้องสร้าง background thread ข้าม loop

---

## 6. Edge Cases & Memory Safety

| สถานการณ์ (Edge Case) | การจัดการของระบบ |
| :--- | :--- |
| Client หลุดกลางคันระหว่างกำลัง broadcast (`send_json` โยน exception) | ดัก error แยกราย socket แล้วลบ socket ที่ตายออกจาก `ConnectionManager` ทันที Client อื่นที่ยังต่ออยู่ต้องได้รับข้อความครบ และ HTTP endpoint ต้องคืน `200`/`201` ตามปกติ |
| Client ปิดเบราว์เซอร์หรือเน็ตหลุดปกติ (`WebSocketDisconnect`) | `try / finally` ใน WS endpoint เรียก `ws_manager.disconnect(...)` เสมอ และลบ key ที่ว่างออกจาก dict เพื่อไม่ให้เกิด memory leak |
| Client ต่อสายซ้ำหลายแท็บ (Reconnect / Duplicate Tabs) | เก็บเป็น `set[WebSocket]` แยกต่อ `(session_id, role)` แท็บเก่าที่ปิดไปจะถูกล้างออก แท็บใหม่ยังรับ event ต่อได้ปกติ |
| คนมาสายหรือหน้าจอกลางเปิดกลางห้อง | ได้รับ Initial Push (`session_updated` และ `stats_updated` สำหรับ host/screen) ทันทีที่ต่อสายสำเร็จ |
| มีหลายห้อง (`session_id`) พร้อมกัน | Broadcast ถูกจำกัดขอบเขตเฉพาะ `session_id` ที่เกิดเหตุการณ์ ไม่รั่วข้ามห้อง |

---

## 7. โครงสร้างไฟล์ (Lean Architecture)

| ไฟล์ | หน้าที่รับผิดชอบ |
| :--- | :--- |
| `app/realtime/manager.py` | คลาส `ConnectionManager` จัดการ `connect`, `disconnect`, `broadcast_to_roles`, และ cleanup dead sockets |
| `app/database/stats_repo.py` | Raw SQL aggregation สำหรับ `total_participants`, `answered_count`, `choice_counts`, และ `free_text_answers` |
| `app/schemas/realtime.py` | Pydantic models สำหรับ `ChoiceCount`, `QuestionResults`, `SessionStatsResponse`, และ `WebSocketEvent` |
| `app/services/stats_service.py` | ประกอบ `SessionStatsResponse` จาก SQLite สำหรับ `stats_updated` |
| `app/apis/ws.py` | Endpoint `WS /ws/sessions/{session_id}` + `get_ws_manager` dependency |
| `app/apis/sessions.py`, `app/apis/participants.py`, `app/main.py` | ลงทะเบียน `ws_manager` ใน `app.state`, เพิ่ม `ws_router`, และสั่ง broadcast หลัง commit ลง SQLite |
