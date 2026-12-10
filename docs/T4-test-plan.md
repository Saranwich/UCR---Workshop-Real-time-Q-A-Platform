# T4 Test Plan: Real-time WebSocket Broadcast

แผนการทดสอบอัตโนมัติใน [tests/test_t4.py](../tests/test_t4.py) ครอบคลุมทุก event, role, guard, และ edge case จาก [docs/T4-design.md](T4-design.md) โดยใช้ FastAPI `TestClient` (ทั้ง HTTP และ WebSocket) บน SQLite ชั่วคราว (`tmp_path`)

## Group A: Connection & Auth Guards (`WS /ws/sessions/{session_id}`)

| ID | Test Case | Expected Result |
| :--- | :--- | :--- |
| TC-01 | ต่อสายด้วย `role` ผิดหรือไม่ส่ง `role` | ปิดสายทันทีด้วย close code `4000` |
| TC-02 | ต่อสายด้วย `role=host` แต่ไม่มี `pin`, `pin` ผิด, หรือ `HOST_PIN` ไม่ถูกตั้งค่า | ปิดสายทันทีด้วย close code `4001` |
| TC-03 | ต่อสายเข้า `session_id` ที่ไม่มีอยู่จริง | ปิดสายทันทีด้วย close code `4004` |
| TC-04 | Initial Push: `participant` ต่อสายใน `LOBBY` ได้รับ `session_updated` ทันที (ไม่ได้รับ `stats_updated`) | รับ 1 event `session_updated` พร้อม `status == "LOBBY"` |
| TC-05 | Initial Push: `host` (PIN ถูก) และ `screen` ต่อสายได้รับทั้ง `session_updated` และ `stats_updated` ทันที | รับ `session_updated` ตามด้วย `stats_updated` (`total_participants=0, results=null`) |

## Group B: T2 Host Control Broadcasts (`session_updated` + `stats_updated`)

| ID | Test Case | Expected Result |
| :--- | :--- | :--- |
| TC-06 | Host กด `/start`, `/next`, `/prev`, `/lock`, `/end` ขณะทั้ง 3 role ต่อสายอยู่ | ทุก role ได้รับ `session_updated` ตรงตาม state ล่าสุด และ `host`/`screen` ได้รับ `stats_updated` เพิ่มด้วย |

## Group C: T3 Participant Flow Broadcasts & Results Aggregation (`stats_updated`)

| ID | Test Case | Expected Result |
| :--- | :--- | :--- |
| TC-07 | ผู้เข้าร่วม `/join` -> `host` และ `screen` ได้รับ `stats_updated` (`total_participants` เพิ่มขึ้น), `participant` ไม่ได้รับ | Anti-Bias isolation ทำงานถูกต้อง |
| TC-08 | ผู้เข้าร่วมส่ง/แก้ไข/ล้างคำตอบ `single_choice`, `multi_select`, และ `free_text` | `host` และ `screen` ได้รับ `stats_updated` ที่ `answered_count`, `choice_counts` (ครบทุกช้อยส์เรียงตาม `order_index`), และ `free_text_answers` ถูกต้องทันที |

## Group D: Edge Cases, Session Isolation & Memory Safety

| ID | Test Case | Expected Result |
| :--- | :--- | :--- |
| TC-09 | Latecomer & Screen เปิดกลางห้อง (ตอน `IN_PROGRESS` ที่มีคนตอบแล้ว) | ได้รับ Initial Push เป็นข้อปัจจุบันพร้อมยอดตอบล่าสุดทันที |
| TC-10 | Session Isolation: มี 2 ห้องพร้อมกัน เหตุการณ์ในห้อง 1 ไม่รั่วไปห้อง 2 | Client ในห้อง 2 ไม่ได้รับข้อความจากห้อง 1 |
| TC-11 | Disconnect Cleanup & Reconnect: เมื่อ client ปิดสายแล้ว `ConnectionManager` ลบออกไม่เหลือค้างใน memory และต่อสายซ้ำใหม่ได้ปกติ | `active_connection_count` กลับมาเป็น `0` และต่อสายใหม่รับ event ได้ |
| TC-12 | Dead Socket Mid-Broadcast: จำลอง socket ตัวหนึ่งโยน exception ระหว่าง `send_json` | `ConnectionManager` ลบ socket ที่ตายออกโดยไม่พัง, socket อื่นยังได้รับข้อความครบ, และ HTTP endpoint คืน `200` ปกติ |
