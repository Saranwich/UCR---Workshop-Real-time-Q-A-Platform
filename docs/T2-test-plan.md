# T2 Test Plan: Session Engine & Host Control API

## 1. Test Strategy
- ใช้ `fastapi.testclient.TestClient` ยิง HTTP request จริงเข้า `create_app(Settings(...))` โดยชี้ `db_path` ไปที่ `tmp_path / "test.db"` เพื่อให้ทุก test ทำงานบน SQLite schema จริงจาก T1 (`schema.sql`) และแยกอิสระต่อกัน 100%
- แบ่งชุดทดสอบออกเป็น 5 กลุ่มหลักตาม `docs/T2-design.md`: Host Auth, Session Creation & State Retrieval, Happy Path Lifecycle, State & Boundary Edge Cases, และ Persistence & Image Fallback

---

## 2. Test Case Matrix

| ID | กลุ่ม | Test Case | Expected Result |
| :---: | :--- | :--- | :--- |
| TC-01 | Auth | ยิง mutating endpoint ทุกตัวโดยไม่ส่ง `X-Host-Pin` | คืน `401 Unauthorized` ทั้งหมด |
| TC-02 | Auth | ส่ง `X-Host-Pin` ผิด | คืน `401 Unauthorized` |
| TC-03 | Auth | `HOST_PIN` ใน config เป็นค่าว่าง (ไม่ได้ตั้งค่า) | Fail-closed คืน `500 Internal Server Error` |
| TC-04 | Auth | ยิง `GET /api/sessions/{id}` โดยไม่ส่ง `X-Host-Pin` | คืน `200 OK` (Public read สำหรับ Participant / Big Screen) |
| TC-05 | Creation | `POST /api/sessions` ด้วย `question_set_id` ที่มีอยู่จริง | คืน `201 Created`, `status = "LOBBY"`, `current_question_id = None`, `total_questions` ถูกต้อง |
| TC-06 | Creation | `POST /api/sessions` ด้วย `question_set_id` ที่ไม่มีอยู่จริง | คืน `404 Not Found` |
| TC-07 | Creation | `POST /api/sessions` ด้วย `title` ว่างหรือมีแต่ช่องว่าง | คืน `422 Unprocessable Entity` |
| TC-08 | Not Found | เรียก `GET` และ control endpoint ทุกตัวด้วย `session_id` ที่ไม่มีอยู่ | คืน `404 Not Found` |
| TC-09 | Lifecycle | Full flow: `LOBBY` -> `/start` (Q1) -> `/next` (Q2) -> `/lock` (Q2) -> `/next` (Q3) -> `/prev` (Q2) -> `/end` | ทุก step คืน `200 OK`, สถานะและ `locked_question_ids` อัปเดตถูกต้องตลอดทาง |
| TC-10 | Lifecycle | `/prev` ย้อนกลับไปข้อที่ล็อกไปแล้ว (Q2) | คืน `200 OK`, `current_question_id == "set1_q2"` และ `is_current_question_locked is True` |
| TC-11 | Idempotency | ยิง `/lock` ซ้ำ 2 ครั้งบนข้อเดียวกัน | คืน `200 OK` ทั้ง 2 ครั้ง และมี row ใน `session_locked_questions` เพียง 1 แถว |
| TC-12 | Boundary | ยิง `/start` บนชุดคำถามที่มี 0 ข้อ | คืน `400 Bad Request` และสถานะใน DB ยังเป็น `LOBBY` |
| TC-13 | Strict State | ยิง `/start` ซ้ำเมื่ออยู่ `IN_PROGRESS` หรือ `ENDED` | คืน `409 Conflict` |
| TC-14 | Strict State | ยิง `/next`, `/prev`, `/lock` ตอนอยู่ `LOBBY` | คืน `409 Conflict` |
| TC-15 | Boundary | ยิง `/next` ตอนอยู่ข้อสุดท้าย | คืน `409 Conflict` (ไม่ auto-end) และยังอยู่ข้อสุดท้าย |
| TC-16 | Boundary | ยิง `/prev` ตอนอยู่ข้อแรก | คืน `409 Conflict` และยังอยู่ข้อแรก |
| TC-17 | Terminal State | ยิง `/end` จาก `LOBBY` ได้ (`200 OK`) และเมื่ออยู่ `ENDED` แล้วยิง `/start`, `/next`, `/prev`, `/lock`, `/end` ซ้ำ | คืน `409 Conflict` ทั้งหมด |
| TC-18 | Persistence | สร้าง app instance ใหม่ที่ชี้ไปไฟล์ SQLite เดิมแล้วยิง `GET /api/sessions/{id}` | คืน `status`, `current_question_id`, `locked_question_ids` ตรงกับใน DB ทุกประการ |
| TC-19 | Image Fallback | ข้อคำถามมีรูปจริงบน `static/` และตัวเลือกมี path รูปที่ไฟล์หายไป | รูปที่มีจริงคืน `/static/...`, รูปที่หายคืน `null` พร้อม log `WARNING` และ API ยังคืน `200 OK` |
