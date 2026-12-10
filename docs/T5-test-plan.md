# T5 Test Plan: Frontend 3 Views

## 1. Automated Tests (`tests/test_t5.py`)

ทดสอบการเสิร์ฟหน้าเว็บ, static assets, และ offline QR Code endpoint ผ่าน FastAPI `TestClient`:

| ID | Test Case | Expected Result |
| :--- | :--- | :--- |
| TC-01 | `GET /host` คืนหน้า HTML ของ Host Control Panel | `200 OK`, `text/html`, โหลด `host.css` และ `host.js` |
| TC-02 | `GET /s/{session_id}` คืนหน้า HTML ของ Participant Mobile | `200 OK`, `text/html`, โหลด `participant.css` และ `participant.js` |
| TC-03 | `GET /screen/{session_id}` คืนหน้า HTML ของ Big Screen | `200 OK`, `text/html`, โหลด `screen.css` และ `screen.js` |
| TC-04 | `GET /assets/{file}` เสิร์ฟ CSS/JS ทั้ง 6 ไฟล์ได้ครบ (`host`, `participant`, `screen`) | `200 OK` ทุกไฟล์ |
| TC-05 | `GET /api/sessions/{session_id}/qr.svg` สำหรับห้องที่มีอยู่จริง | `200 OK`, `image/svg+xml`, มี `<svg` ใน response body |
| TC-06 | `GET /api/sessions/no-such-room/qr.svg` สำหรับห้องที่ไม่มีอยู่จริง | `404 Not Found` |

## 2. Manual / E2E Presentation Checklist

ทดสอบเปิดจริงพร้อมกัน 3 หน้าต่าง (`HOST_PIN=1234 uv run uvicorn app.main:create_app --factory --reload`):

- [ ] **Host (`/host`):** กรอก PIN + `demo1` + Title -> กด Create -> เห็นสถานะ `LOBBY` และลิงก์เปิด Big Screen / Participant
- [ ] **Big Screen (`/screen/{sid}`):** เปิดในอีกแท็บ -> เห็น QR Code ช่วง `LOBBY` และยอดคนเข้า `0`
- [ ] **Participant (`/s/{sid}`):** เปิดในอีกแท็บ (หรือ Incognito 2 แท็บ) -> กรอกอายุ -> กด Join -> เห็นหน้าจอรอ `LOBBY` และยอดคนเข้าบน Host + Big Screen ขยับสดทันที
- [ ] **Start & Answer:** Host กด `Start` -> ทุกหน้าจอเปลี่ยนเป็นข้อ 1 พร้อมกัน -> ผู้เข้าร่วมเลือกคำตอบ -> เปลี่ยนคำตอบ -> ยอดบน Host + Big Screen อัปเดตสด
- [ ] **Refresh / Reconnect:** กดรีเฟรชหน้า Participant -> ไม่ต้องกรอกอายุใหม่ และคำตอบเดิมที่เลือกไว้ยังอยู่ครบ
- [ ] **Lock & Prev:** Host กด `Lock` -> ปุ่มฝั่ง Participant ถูกปิด (`disabled`) -> กด `Next` ไปข้อ `multi_select` และ `free_text` -> กด `Prev` ย้อนดูข้อที่ล็อกแล้วยังล็อกอยู่
- [ ] **End:** Host กด `End` -> ทุกหน้าจอแสดงสถานะจบกิจกรรม
