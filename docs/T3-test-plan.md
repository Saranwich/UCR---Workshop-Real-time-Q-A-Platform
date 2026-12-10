# T3 Test Plan: Participant Flow & Response API

แผนการทดสอบอัตโนมัติใน [tests/test_t3.py](../tests/test_t3.py) แตกมาจากทุกกติกาและ Edge Cases ใน [docs/T3-design.md](T3-design.md) โดยรันผ่าน FastAPI `TestClient` บน SQLite ชั่วคราว (`tmp_path`) แยกอิสระทุกเคส

## Group A: Anonymous Join (`POST /api/sessions/{session_id}/join`)

| ID | Test Case | Expected Result |
| :--- | :--- | :--- |
| TC-01 | Join ห้องที่อยู่ในสถานะ `LOBBY` ด้วยอายุถูกต้อง (`age=20`) | `201 Created`, คืน `participant_id`, `session_id`, `age`, `created_at` และบันทึกลงตาราง `participants` |
| TC-02 | คนมาสาย Join ห้องที่อยู่ในสถานะ `IN_PROGRESS` | `201 Created` เข้าห้องได้ปกติ |
| TC-03 | Join ห้องที่จบไปแล้ว (`ENDED`) | `409 Conflict` |
| TC-04 | Join ห้องที่ `session_id` ไม่มีอยู่จริง | `404 Not Found` |
| TC-05 | ส่ง `age` ผิดขอบเขต (`0`, `-5`, `120`, `"abc"`) | `422 Unprocessable Entity` |

## Group B: Reconnect & Anti-Bias State (`GET /api/sessions/{session_id}/participants/{participant_id}`)

| ID | Test Case | Expected Result |
| :--- | :--- | :--- |
| TC-06 | ดึงสถานะตอนห้องเป็น `LOBBY` | `200 OK`, `session.status == "LOBBY"`, `my_response == null` |
| TC-07 | ดึงสถานะตอน `IN_PROGRESS` หลังเคยส่งคำตอบไว้แล้ว (จำลองรีเฟรช/เน็ตหลุด) | `200 OK`, ได้ `current_question` ล่าสุดพร้อม `my_response` เดิมของตัวเองครบถ้วน |
| TC-08 | Anti-Bias Isolation: ผู้เข้าร่วม A ตอบแล้ว แต่ผู้เข้าร่วม B ดึงสถานะของตัวเอง | ผู้เข้าร่วม B ได้ `my_response == null` และไม่มีข้อมูลคำตอบหรือยอดรวมของ A ปนมา |
| TC-09 | ดึงสถานะด้วย `participant_id` ที่ไม่มีอยู่ หรือข้ามห้อง (`session_id` อื่น) | `404 Not Found` |

## Group C: Submit, Overwrite & Clear Responses (`PUT /api/sessions/{session_id}/responses`)

| ID | Test Case | Expected Result |
| :--- | :--- | :--- |
| TC-10 | ส่งและแก้ไขคำตอบข้อ `single_choice` ก่อนข้อถูกล็อก | `200 OK`, เขียนทับคำตอบเดิมใน `responses` + `response_choices` โดยมีเพียง 1 แถวไม่ซ้ำ |
| TC-11 | ส่งและแก้ไขคำตอบข้อ `multi_select` ก่อนข้อถูกล็อก | `200 OK`, บันทึกหลายช้อยส์และแทนที่ชุดเดิมทั้งหมดแบบ atomic |
| TC-12 | ส่งและแก้ไขคำตอบข้อ `free_text` (รวมตัด whitespace หัวท้าย) | `200 OK`, เก็บ `answer_text` ที่ trim แล้ว และ `choice_ids == []` |
| TC-13 | ล้างคำตอบให้เป็น "ไม่ตอบ" (`choice_ids: []` / `answer_text: null` หรือ `""`) | `200 OK`, `my_response == null` และแถวใน `responses` + `response_choices` ถูกลบสะอาด |
| TC-14 | ยิง `PUT` คำตอบเดิมซ้ำหลายรอบ (Idempotency) | `200 OK` ทุกรอบ และใน DB มีแถวคำตอบเพียง 1 แถวเท่าเดิม |

## Group D: Guards & Validation Edge Cases

| ID | Test Case | Expected Result |
| :--- | :--- | :--- |
| TC-15 | ส่งคำตอบตอนห้องยังเป็น `LOBBY` หรือจบไปแล้ว (`ENDED`) | `409 Conflict` |
| TC-16 | ส่งคำตอบข้ามข้อ (`question_id != current_question_id`) | `409 Conflict` |
| TC-17 | ส่งหรือแก้คำตอบในข้อที่ Host กด `/lock` ไปแล้ว (รวมตอน Host `/prev` กลับมาดูข้อที่ล็อก) | `409 Conflict` และคำตอบเดิมก่อนล็อกใน DB ไม่ถูกแก้ไข |
| TC-18 | ส่งคำตอบด้วย `participant_id` ที่ไม่มีอยู่ หรืออยู่คนละห้อง | `404 Not Found` |
| TC-19 | ส่งคำตอบไม่ตรงประเภทคำถาม (`single_choice` > 1 ช้อยส์หรือมี text, `multi_select` ช้อยส์ซ้ำหรือมี text, `free_text` มีช้อยส์) | `422 Unprocessable Entity` |
| TC-20 | ส่ง `choice_id` ที่ไม่อยู่ในข้อปัจจุบัน (เช่น ช้อยส์ปลอมหรือช้อยส์ของข้ออื่น) | `422 Unprocessable Entity` และไม่กระทบคำตอบเดิมที่เคยบันทึกไว้ |
