# T5 Design: Frontend 3 Views (Vanilla HTML / CSS / JS)

## 1. เป้าหมายและขอบเขต (Goal & Scope)

สร้างหน้าจอ Frontend ทั้ง 3 หน้าด้วย **Vanilla HTML, CSS, และ JavaScript** (ไม่ใช้ frontend framework หรือ build step) เสิร์ฟตรงจาก FastAPI เพื่อให้ใช้งานหน้างานได้จริงทั้งบนมือถือผู้เข้าร่วม โน้ตบุ๊กผู้จัด และจอโปรเจกเตอร์กลางห้อง

หลักการออกแบบสำคัญของ T5:
- **Minimal & Reliable:** หน้าตาเรียบง่าย ปุ่มชัดเจน แยก CSS ขนาดเล็กเฉพาะแต่ละหน้าจอ และเขียน JS เท่าที่จำเป็นเพื่อเน้นความเสถียรหน้างาน
- **Zero Collision with Question Images:** เก็บไฟล์ Frontend ไว้ในโฟลเดอร์ `frontend/` แยกออกจาก `static/` (ที่เก็บภาพคำถามและถูก override ใน automated tests) โดย mount CSS/JS ไว้ที่ `/assets`
- **EXP1-Ready Big Screen:** แยกไฟล์ `screen.html`, `screen.css`, `screen.js` ออกจากอีก 2 หน้าจออย่างเด็ดขาด และทำงานเป็น pure listener (อ่านจาก WebSocket อย่างเดียว) เพื่อให้สามารถถอดเปลี่ยนหน้าจอกลางเป็นเวอร์ชัน EXP1 ได้ในอนาคตโดยไม่กระทบ Host หรือ Participant
- **100% Offline QR Code:** สร้าง endpoint `GET /api/sessions/{session_id}/qr.svg` ด้วย `segno` (pure Python, zero dependency) เพื่อสร้าง QR Code ชี้ไปที่ URL ผู้เข้าร่วม `/s/{session_id}` โดยไม่ต้องพึ่ง CDN หรืออินเทอร์เน็ตภายนอก

---

## 2. Frontend Flowchart (Mermaid)

```mermaid
flowchart TD
    Start["Participant opens /s/{session_id}"] --> CheckLS{"localStorage has\nucr_pid_{session_id}?"}
    CheckLS -- No --> ShowJoin["Show Age Form\nPOST /api/sessions/{sid}/join"]
    ShowJoin --> SaveLS["Save participant_id to localStorage"]
    SaveLS --> SyncState
    CheckLS -- Yes --> SyncState["Fetch GET /api/sessions/{sid}/participants/{pid}"]
    SyncState --> ValidCheck{"HTTP 200?"}
    ValidCheck -- "404 (stale ID)" --> ClearLS["Clear localStorage"] --> ShowJoin
    ValidCheck -- "200 OK" --> RenderState["Render LOBBY / IN_PROGRESS / ENDED\n+ restore my_response"]
    RenderState --> OpenWS["Open WS /ws/sessions/{sid}?role=participant"]
    OpenWS --> OnMsg["On session_updated:\nupdate question / lock inputs"]
    OpenWS --> OnClose["On WS close / Wi-Fi drop:\nwait 2s -> auto-reconnect + re-sync GET"]
    OnClose --> SyncState
```

---

## 3. Routes & File Layout

### 3.1 FastAPI Page & Asset Routes

| Method | Route | ไฟล์ / ผลลัพธ์ | หน้าที่ |
| :--- | :--- | :--- | :--- |
| `GET` | `/host` | `frontend/host.html` | หน้าจอควบคุมของผู้จัดงาน (Host Control Panel) |
| `GET` | `/s/{session_id}` | `frontend/participant.html` | หน้าจอมือถือผู้เข้าร่วม (URL สั้นสำหรับ QR Code) |
| `GET` | `/screen/{session_id}` | `frontend/screen.html` | หน้าจอโปรเจกเตอร์กลางห้อง (Pure Listener) |
| `GET` | `/assets/{path}` | `StaticFiles(directory="frontend")` | เสิร์ฟไฟล์ `.css` และ `.js` ของทั้ง 3 หน้าจอ |
| `GET` | `/api/sessions/{session_id}/qr.svg` | `image/svg+xml` | สร้าง QR Code ชี้ไปที่ `{origin}/s/{session_id}` แบบ offline (คืน `404` ถ้าไม่เจอห้อง) |

### 3.2 Directory Layout (`frontend/`)

| ไฟล์ | หน้าที่ |
| :--- | :--- |
| `frontend/host.html`, `host.css`, `host.js` | กรอก Host PIN (จำไว้ใน `sessionStorage`), สร้างห้องใหม่หรือเชื่อมห้องเดิม, แสดงลิงก์เปิด Big Screen และ Participant, ปุ่มควบคุม `Start / Prev / Lock / Next / End`, และแสดงยอดคนเข้า/คนตอบ/ผลสรุปสดจาก `stats_updated` |
| `frontend/participant.html`, `participant.css`, `participant.js` | กรอกอายุ (`1–119`), จำ `participant_id` ใน `localStorage` แยกตาม `session_id`, กู้สถานะ + คำตอบเดิมตอนรีเฟรช, แสดงโจทย์ตามประเภท (`single_choice`, `multi_select`, `free_text`), ส่ง/แก้/ล้างคำตอบผ่าน `PUT /responses`, และ auto-reconnect WebSocket |
| `frontend/screen.html`, `screen.css`, `screen.js` | Pure listener ต่อ `WS /ws/sessions/{sid}?role=screen` พร้อม auto-reconnect; ช่วง `LOBBY` แสดง QR Code + URL + ยอดคนเข้า; ช่วง `IN_PROGRESS` แสดงโจทย์ + รูป (ถ้ามี) + ยอดตอบ + สรุปผลสด + ป้าย `LOCKED`; ช่วง `ENDED` แสดงหน้าจบกิจกรรม |

---

## 4. Browser State & Edge Cases

| สถานการณ์ (Edge Case) | การจัดการฝั่ง Frontend |
| :--- | :--- |
| ผู้เข้าร่วมรีเฟรชหน้าจอมือถือ | อ่าน `ucr_pid_{session_id}` จาก `localStorage` -> ยิง `GET /participants/{pid}` กู้ทั้งข้อปัจจุบันและคำตอบเดิม (`my_response`) โดยไม่ต้องกรอกอายุซ้ำ |
| `localStorage` มี `participant_id` ค้างเก่า (เช่น DB ถูกรีเซ็ต) | เมื่อ `GET /participants/{pid}` คืน `404` ให้ลบ key เก่าออกจาก `localStorage` แล้วสลับกลับไปหน้ากรอกอายุอัตโนมัติ |
| Wi-Fi หลุดแล้วต่อใหม่ (ทั้ง 3 หน้าจอ) | เมื่อ WebSocket `onclose` ทำงาน ให้ขึ้นสถานะ `Reconnecting...` และตั้ง timer ต่อใหม่ทุก 2 วินาที เมื่อต่อติดฝั่ง Server จะส่ง Initial Push (`session_updated` / `stats_updated`) ให้ทันที และฝั่ง Participant จะยิง `GET` กู้คำตอบเดิมซ้ำด้วย |
| ผู้เข้าร่วมกดส่งคำตอบจังหวะเดียวกับที่ Host กด `/lock` | Backend คืน `409 Conflict` -> หน้าจอ Participant แสดงข้อความแจ้งเตือนว่าข้อถูกล็อกแล้ว และคงคำตอบเดิมที่บันทึกไว้ |
| `single_choice` / `multi_select` / `free_text` เมื่อข้อถูกล็อก | ปิดการใช้งาน input และปุ่มส่ง (`disabled = true`) ทันทีเมื่อได้รับ `is_current_question_locked: true` |
| หลีกเลี่ยง XSS จากคำตอบ `free_text` หรือชื่อห้อง | Render ข้อความทุกจุดด้วย `textContent` (ห้ามใช้ `innerHTML` กับข้อมูลจากผู้ใช้) |
