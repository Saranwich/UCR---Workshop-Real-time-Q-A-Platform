# T3 Design: Participant Flow & Response API

## 1. เป้าหมายและขอบเขต (Goal & Scope)

สร้าง HTTP API ฝั่งผู้เข้าร่วม (Participant) บน FastAPI สำหรับการเข้าห้องแบบไม่ระบุตัวตน (Anonymous), การดึงสถานะห้องล่าสุดพร้อมคำตอบเดิมของตัวเอง (รองรับคนมาสายและคนที่เน็ตหลุดแล้วกลับเข้ามา), และการส่ง/แก้ไข/ล้างคำตอบตามหลัก **Anti-Bias**

หลักการออกแบบสำคัญของ T3:
- **Anonymous Identity:** ไม่เก็บชื่อ อีเมล หรือข้อมูลระบุตัวตน รับเพียง `age` (`1 <= age <= 119`) แล้วออก `participant_id` แบบสุ่ม (`uuid4().hex[:12]`) ให้ฝั่ง Frontend เก็บไว้ใน `localStorage` เพื่อใช้ยืนยันตัวตนในห้องนั้น
- **Single Source of Truth & Reconnect-Safe:** ทุกคำตอบและสถานะการล็อกอยู่ใน SQLite (`participants`, `responses`, `response_choices`) เมื่อผู้เข้าร่วมรีเฟรชหน้าจอหรือมาสาย สามารถยิง `GET` เดียวเพื่อรับทั้งสถานะห้องล่าสุด (`SessionStateResponse`) และคำตอบเดิมของตัวเอง (`my_response`)
- **Anti-Bias by Design:** API ฝั่งผู้เข้าร่วมจะคืนเฉพาะคำตอบของตัวเองเท่านั้น **ไม่คืน** คำตอบของคนอื่นหรือผลรวมคะแนนใดๆ เพื่อป้องกันการเห็นผลแล้วเปลี่ยนใจก่อนข้อถูกล็อก
- **No Answer = `null`:** ถ้าผู้เข้าร่วมไม่กดตอบเลย หรือส่งคำตอบว่างเพื่อล้างคำตอบเดิมก่อนข้อถูกล็อก ระบบจะไม่เก็บแถวคำตอบไว้ในตาราง `responses` (ลบแถวเดิมออกพร้อม cascade ไปยัง `response_choices`) และคืน `my_response: null`

---

## 2. Sequence Diagram (Mermaid)

```mermaid
sequenceDiagram
    actor P as Participant (Mobile)
    participant API as FastAPI (T3 API)
    participant DB as SQLite (T1/T2)
    actor H as Host (T2 API)

    Note over P,DB: 1. Join Room (LOBBY or IN_PROGRESS)
    P->>API: POST /api/sessions/{sid}/join {age: 20}
    API->>DB: Check session exists & status != ENDED
    API->>DB: INSERT INTO participants
    API-->>P: 201 Created {participant_id, session_id, age}

    Note over P,DB: 2. Submit & Overwrite Response (Before Lock)
    P->>API: PUT /api/sessions/{sid}/responses {participant_id, question_id: "q1", choice_ids: ["c1"]}
    API->>DB: Validate IN_PROGRESS, participant in session, q1 == current_question_id, not locked, valid choice
    API->>DB: Atomic Upsert (responses + response_choices)
    API-->>P: 200 OK {question_id: "q1", my_response: {choice_ids: ["c1"], answer_text: null, updated_at}}

    P->>API: PUT /api/sessions/{sid}/responses {participant_id, question_id: "q1", choice_ids: ["c2"]}
    API->>DB: Atomic Overwrite (replace c1 with c2)
    API-->>P: 200 OK {question_id: "q1", my_response: {choice_ids: ["c2"], ...}}

    Note over P,DB: 3. Reconnect / Refresh Page
    P->>API: GET /api/sessions/{sid}/participants/{pid}
    API->>DB: Verify participant in session + load SessionStateResponse + own response for current_question
    API-->>P: 200 OK {participant, session, my_response}

    Note over H,DB: 4. Host Locks Question (T2)
    H->>DB: POST /api/sessions/{sid}/lock (INSERT INTO session_locked_questions)

    Note over P,DB: 5. Late Edit Rejected
    P->>API: PUT /api/sessions/{sid}/responses {participant_id, question_id: "q1", choice_ids: ["c1"]}
    API->>DB: Detect q1 in session_locked_questions
    API-->>P: 409 Conflict (Question is locked)
```

---

## 3. API Contract

### 3.1 Endpoints Summary

| Method | Endpoint | Auth | Success Status | หน้าที่ |
| :--- | :--- | :---: | :---: | :--- |
| `POST` | `/api/sessions/{session_id}/join` | Public | `201 Created` | ลงทะเบียนผู้เข้าร่วมแบบ anonymous ด้วย `age` |
| `GET` | `/api/sessions/{session_id}/participants/{participant_id}` | Public | `200 OK` | ดึงข้อมูลผู้เข้าร่วม + สถานะห้องล่าสุด (`SessionStateResponse`) + คำตอบเดิมของตัวเองในข้อปัจจุบัน |
| `PUT` | `/api/sessions/{session_id}/responses` | Public | `200 OK` | ส่ง แก้ไข (overwrite) หรือล้างคำตอบ (`null`) ของข้อปัจจุบัน |

### 3.2 Request & Response Payloads

#### 1) `POST /api/sessions/{session_id}/join`
- **Request:**
```json
{
  "age": 20
}
```
- **Response (`201 Created`):**
```json
{
  "participant_id": "p_a1b2c3d4e5f6",
  "session_id": "s1234567",
  "age": 20,
  "created_at": "2026-12-19T09:05:00+00:00"
}
```
- **กติกา:**
  - `age` ต้องเป็นจำนวนเต็มในช่วง `1 <= age <= 119` (ตรงกับ `CHECK (age > 0 AND age < 120)` ใน `schema.sql`)
  - เข้าได้เมื่อห้องมีสถานะ `LOBBY` หรือ `IN_PROGRESS` (รองรับคนมาสาย)
  - ถ้าห้องไม่พบคืน `404 Not Found`; ถ้าห้องเป็น `ENDED` คืน `409 Conflict`

#### 2) `GET /api/sessions/{session_id}/participants/{participant_id}`
- **Response (`200 OK`):**
```json
{
  "participant": {
    "participant_id": "p_a1b2c3d4e5f6",
    "session_id": "s1234567",
    "age": 20,
    "created_at": "2026-12-19T09:05:00+00:00"
  },
  "session": {
    "id": "s1234567",
    "question_set_id": "dec19_v1",
    "title": "UCR Workshop 19 Dec",
    "status": "IN_PROGRESS",
    "current_question_id": "q1",
    "current_question_index": 1,
    "total_questions": 3,
    "is_current_question_locked": false,
    "locked_question_ids": [],
    "current_question": { "...": "same as T2 QuestionResponse" },
    "updated_at": "2026-12-19T09:05:00+00:00"
  },
  "my_response": {
    "question_id": "q1",
    "choice_ids": ["c1"],
    "answer_text": null,
    "updated_at": "2026-12-19T09:06:00+00:00"
  }
}
```
- **กติกา:**
  - ถ้า `session_id` ไม่มีอยู่จริง หรือ `participant_id` ไม่มีอยู่จริง หรือ `participant_id` ไม่ได้อยู่ใน `session_id` นี้ คืน `404 Not Found`
  - ถ้าห้องอยู่ `LOBBY` หรือผู้เข้าร่วมยังไม่เคยตอบข้อปัจจุบัน (หรือเคยล้างคำตอบไปแล้ว) จะคืน `my_response: null`
  - คืนเฉพาะคำตอบของ `participant_id` คนนี้เท่านั้น (Anti-Bias)

#### 3) `PUT /api/sessions/{session_id}/responses`
- **Request:**
```json
{
  "participant_id": "p_a1b2c3d4e5f6",
  "question_id": "q1",
  "choice_ids": ["c1"],
  "answer_text": null
}
```
- **Response (`200 OK`):**
```json
{
  "question_id": "q1",
  "my_response": {
    "question_id": "q1",
    "choice_ids": ["c1"],
    "answer_text": null,
    "updated_at": "2026-12-19T09:06:00+00:00"
  }
}
```
- เมื่อล้างคำตอบ (ไม่ตอบ): คืน `200 OK` พร้อม `"my_response": null`

---

## 4. กติกาการตรวจคำตอบและการบันทึก (Validation & Atomic Upsert)

### 4.1 Guard Conditions (ตรวจก่อนบันทึกตามลำดับ)
1. **Session exists:** ไม่เจอ `session_id` คืน `404 Not Found`
2. **Participant belongs to session:** ไม่เจอ `participant_id` ใน `session_id` นี้ คืน `404 Not Found`
3. **Session is active:** ถ้า `session.status != 'IN_PROGRESS'` (`LOBBY` หรือ `ENDED`) คืน `409 Conflict`
4. **Current question only:** ถ้า `question_id != session.current_question_id` คืน `409 Conflict` (กันการยิง API ตอบข้ามข้อหรือย้อนแก้ข้อเก่า)
5. **Question not locked:** ถ้า `(session_id, question_id)` อยู่ใน `session_locked_questions` คืน `409 Conflict`

### 4.2 Question-Type Validation Rules

| ประเภทคำถาม (`question.type`) | คำตอบที่ถูกต้อง | กรณี "ไม่ตอบ / ล้างคำตอบ (`null`)" | กรณีผิดประเภท (`422 Unprocessable Entity`) |
| :--- | :--- | :--- | :--- |
| `single_choice` | `choice_ids` มี 1 ตัวที่อยู่ใน `choices` ของข้อนั้น และ `answer_text` เป็น `null`/ว่าง | `choice_ids` เป็น `null` หรือ `[]` (และไม่มี `answer_text`) | ส่ง `choice_ids` มากกว่า 1 ตัว, ส่ง `choice_id` ที่ไม่อยู่ในข้อนั้น, หรือส่ง `answer_text` ที่ไม่ว่าง |
| `multi_select` | `choice_ids` มี 1 ตัวขึ้นไป (ไม่ซ้ำ) ที่อยู่ใน `choices` ของข้อนั้น และ `answer_text` เป็น `null`/ว่าง | `choice_ids` เป็น `null` หรือ `[]` (และไม่มี `answer_text`) | ส่ง `choice_id` ซ้ำ, ส่ง `choice_id` ที่ไม่อยู่ในข้อนั้น, หรือส่ง `answer_text` ที่ไม่ว่าง |
| `free_text` | `answer_text` ที่ตัด whitespace แล้วไม่ว่าง และ `choice_ids` เป็น `null` หรือ `[]` | `answer_text` เป็น `null` หรือว่างหลัง trim (และไม่มี `choice_ids`) | ส่ง `choice_ids` ที่ไม่ว่าง |

### 4.3 Atomic Write Transaction
การบันทึกหรือแก้ไขคำตอบทำใน **1 SQLite transaction** (`with conn:`):
- **กรณีล้างคำตอบ (Empty / Clear):** `DELETE FROM responses WHERE session_id = ? AND participant_id = ? AND question_id = ?` (FK `ON DELETE CASCADE` จะลบแถวใน `response_choices` ให้อัตโนมัติ)
- **กรณีบันทึก/เขียนทับ (Upsert):**
  1. `INSERT INTO responses (...) VALUES (...) ON CONFLICT(session_id, participant_id, question_id) DO UPDATE SET answer_text = excluded.answer_text, updated_at = excluded.updated_at`
  2. ดึง `response_id` ของแถวนั้น
  3. `DELETE FROM response_choices WHERE response_id = ?` แล้ว `INSERT INTO response_choices (...)` ตาม `choice_ids` ชุดใหม่ทั้งหมด
  - หากเกิด error กลางทาง SQLite จะ rollback ทั้ง transaction ทำให้ไม่มีคำตอบค้างครึ่งๆ กลางๆ

---

## 5. Edge Cases & Error Matrix

| สถานการณ์ (Edge Case) | HTTP Status | พฤติกรรมของระบบ |
| :--- | :---: | :--- |
| ส่ง `age` เป็น `0`, `-5`, `120`, หรือไม่ใช่ตัวเลขตอน `/join` | `422` | ปฏิเสธตั้งแต่ Pydantic validation ก่อนแตะ DB |
| `/join` ห้องที่ไม่มีอยู่จริง | `404` | คืน `Session not found` |
| `/join` ห้องที่จบไปแล้ว (`ENDED`) | `409` | ปฏิเสธการเข้าห้อง |
| `/join` ห้องที่กำลังดำเนินอยู่ (`IN_PROGRESS` — คนมาสาย) | `201` | เข้าห้องได้ปกติ แล้วดึงข้อปัจจุบันผ่าน `GET` |
| `GET` สถานะด้วย `participant_id` ที่ไม่มีอยู่ หรือข้ามห้อง (`session_id` ผิด) | `404` | ป้องกันการแอบดูหรือสวมรอยข้ามห้อง |
| ส่งคำตอบตอนห้องยังเป็น `LOBBY` หรือ `ENDED` | `409` | ไม่อนุญาตให้ส่งคำตอบนอกช่วง `IN_PROGRESS` |
| ส่งคำตอบข้ามข้อ (`question_id != current_question_id`) | `409` | ปฏิเสธ (ต้องตอบเฉพาะข้อที่ Host เปิดอยู่) |
| ส่งหรือแก้คำตอบในข้อที่ Host กด `/lock` ไปแล้ว (รวมถึงตอน Host `/prev` กลับมาดูข้อที่ล็อก) | `409` | ปฏิเสธเพราะล็อกถาวร |
| ส่งคำตอบไม่ตรงประเภทคำถาม (เช่น ส่ง 2 ช้อยส์ให้ `single_choice`, ส่ง text ให้ `single_choice`, ส่ง `choice_id` ของข้ออื่น) | `422` | ปฏิเสธและไม่แก้ข้อมูลเดิมใน DB |
| ส่งคำตอบซ้ำหลายครั้งก่อนข้อถูกล็อก | `200` | เขียนทับคำตอบเดิมแบบ atomic โดยไม่มีแถวซ้ำใน `responses` |

---

## 6. โครงสร้างไฟล์ (Lean Architecture)

ต่อยอดจากโครงสร้างของ T2 โดยเพิ่มเฉพาะ 4 ไฟล์ใหม่และลงทะเบียน router ใน `app/main.py`:

| ไฟล์ | หน้าที่รับผิดชอบ |
| :--- | :--- |
| `app/database/participant_repo.py` | Raw SQL สำหรับ `participants`, `responses`, `response_choices` (insert, get, atomic upsert, delete) |
| `app/schemas/participant.py` | Pydantic models สำหรับ Join, ParticipantState, SubmitResponse, และ MyResponse |
| `app/services/participant_service.py` | Business rules (join guard, reconnect state assembly, answer validation ตามประเภทคำถาม, atomic upsert/clear) |
| `app/apis/participants.py` | FastAPI router 3 endpoints + map domain exceptions เป็น HTTP 404 / 409 / 422 |
| `app/main.py` | เพิ่ม `app.include_router(participants.router)` (1 บรรทัด) |
