# T1 Design: Relational SQLite Schema & CLI DB Management

## 1. เป้าหมายและเหตุผลทางสถาปัตยกรรม
เก็บทั้ง **ชุดคำถาม (Questions & Choices)** และ **ข้อมูลหน้างาน (Sessions, Participants, Responses)** ไว้ในฐานข้อมูล SQLite เดียวกันทั้งหมด เพื่อให้เป็น **Single Source of Truth**:
- มี Foreign Key คุมความถูกต้องของข้อมูลตั้งแต่ระดับฐานข้อมูล (เช่น ห้ามเก็บคำตอบของ `question_id` ที่ไม่มีอยู่จริง)
- ตอนส่งออกข้อมูล (Export) หรือส่งต่อให้ระบบอื่นในอนาคต สามารถ `JOIN` จากไฟล์ `.db` ไฟล์เดียวได้เลย ไม่เสี่ยงปัญหาไฟล์ JSON กับข้อมูลใน DB คนละเวอร์ชัน
- จัดการคำถามและฐานข้อมูลผ่าน Python CLI Tool แบบ Standalone (`manage_db.py`, ใช้ Pure Python `print()` + `input()` ใน stdlib)

---

## 2. Entity-Relationship Diagram (Mermaid)

```mermaid
erDiagram
    QUESTION_SETS ||--o{ QUESTIONS : "contains"
    QUESTION_SETS ||--o{ SESSIONS : "used by"
    QUESTIONS ||--o{ CHOICES : "has (0..4)"
    QUESTIONS ||--o{ RESPONSES : "answered by"
    QUESTIONS ||--o{ SESSIONS : "current question"
    QUESTIONS ||--o{ SESSION_LOCKED_QUESTIONS : "locked in"
    CHOICES ||--o{ RESPONSE_CHOICES : "selected in"
    SESSIONS ||--o{ SESSION_LOCKED_QUESTIONS : "locks"
    SESSIONS ||--o{ PARTICIPANTS : "contains"
    SESSIONS ||--o{ RESPONSES : "collects"
    PARTICIPANTS ||--o{ RESPONSES : "submits"
    RESPONSES ||--o{ RESPONSE_CHOICES : "picks (0..4)"

    QUESTION_SETS {
        TEXT id PK "e.g. dec19_v1"
        TEXT name "set display name"
        TEXT created_at "ISO-8601 UTC"
    }

    QUESTIONS {
        TEXT id PK "e.g. dec19_v1_q1 or q1"
        TEXT question_set_id FK
        INTEGER order_index "unique per set (1, 2, 3...)"
        TEXT type "single_choice | multi_select | free_text"
        TEXT text "question text"
        TEXT image_path "nullable relative path"
    }

    CHOICES {
        TEXT question_id PK,FK
        TEXT id PK "e.g. c1..c4"
        INTEGER order_index "1..4"
        TEXT label "choice display text"
        TEXT image_path "nullable relative path"
    }

    SESSIONS {
        TEXT id PK "e.g. default"
        TEXT question_set_id FK
        TEXT title "workshop title"
        TEXT status "LOBBY | IN_PROGRESS | ENDED"
        TEXT current_question_id FK "nullable"
        TEXT updated_at "ISO-8601 UTC"
    }

    SESSION_LOCKED_QUESTIONS {
        TEXT session_id PK,FK
        TEXT question_id PK,FK
        TEXT locked_at "ISO-8601 UTC"
    }

    PARTICIPANTS {
        TEXT id PK "anonymous UUID"
        TEXT session_id FK
        INTEGER age "1..119"
        TEXT created_at "ISO-8601 UTC"
    }

    RESPONSES {
        INTEGER id PK "AUTOINCREMENT"
        TEXT session_id FK
        TEXT participant_id FK
        TEXT question_id FK
        TEXT answer_text "nullable (used for free_text)"
        TEXT updated_at "ISO-8601 UTC"
    }

    RESPONSE_CHOICES {
        INTEGER response_id PK,FK
        TEXT question_id FK
        TEXT choice_id PK,FK
    }
```

---

## 3. รายละเอียดตารางและกติกาฐานข้อมูล

### การตั้งค่า Connection (บังคับทุกครั้งที่เปิด SQLite)
- `PRAGMA journal_mode = WAL;` เพื่อรองรับการอ่านและเขียนพร้อมกัน ~30–40 คนโดยไม่เกิด `database is locked` ง่ายๆ
- `PRAGMA foreign_keys = ON;` เพราะ SQLite ปิด Foreign Key เป็นค่าเริ่มต้นทุกครั้งที่เปิด connection ใหม่
- `PRAGMA busy_timeout = 5000;` รอสูงสุด 5 วินาทีถ้ามีคิวเขียนชนกัน

### กติกาสำคัญของแต่ละตาราง
1. **`question_sets`**
   - ทำหน้าที่จัดกลุ่มชุดคำถามตามเวอร์ชันหรือรอบงาน (เช่น `test_set`, `dec19_v1`) เพื่อแยกชุดซ้อมกับชุดวันจริงออกจากกันได้สะอาด
2. **`questions`**
   - ผูกกับ `question_set_id` (FK ไปที่ `question_sets.id`)
   - `type` รับได้แค่ 3 ค่า: `single_choice`, `multi_select`, `free_text`
   - ตั้ง `UNIQUE(question_set_id, order_index)` เพื่อให้แต่ละชุดคำถามมีข้อ 1, 2, 3 ของตัวเองได้โดยไม่ชนกัน
3. **`choices`**
   - ใช้ Composite Primary Key `(question_id, id)` ทำให้แต่ละข้อตั้งรหัสตัวเลือกเป็น `c1` ถึง `c4` ของตัวเองได้โดยไม่ชนกัน
   - ข้อที่เป็น `free_text` จะไม่มีแถวในตาราง `choices` (ตอนส่ง API ออกไปให้ส่งเป็น `choices: []` เสมอ)
   - ข้อที่เป็น `single_choice` หรือ `multi_select` มีตัวเลือกได้สูงสุด 4 ข้อ (และฝั่งหน้าบ้านยังคงรองรับกรณี `choices` เป็น `[]` ได้โดยไม่พัง)
4. **`sessions`**
   - ผูกกับ `question_set_id` (FK) เพื่อระบุชัดว่าห้องนี้กำลังรันชุดคำถามชุดไหนอยู่
   - เก็บ `current_question_id` เป็น `NULL` ขณะอยู่ในสถานะ `LOBBY`
5. **`session_locked_questions`** (Normalized จาก `locked_question_ids` เพื่อไม่เก็บ JSON ใน DB)
   - ใช้ Composite Primary Key `(session_id, question_id)` พร้อม FK ไปยังทั้ง `sessions` (`ON DELETE CASCADE`) และ `questions` ทำให้ล็อกคำถามที่ไม่มีอยู่จริงไม่ได้ และเช็คสถานะล็อกได้ด้วย query ตรงๆ
6. **`participants`**
   - เก็บเฉพาะ `id` (UUID แบบไม่ระบุตัวตน) และ `age` (`CHECK(age > 0 AND age < 120)`)
7. **`responses`**
   - ตั้ง `UNIQUE(session_id, participant_id, question_id)` เพื่อให้ 1 คนมีได้ 1 คำตอบล่าสุดต่อ 1 ข้อ (ใช้ `INSERT ... ON CONFLICT DO UPDATE` ตอนแก้คำตอบก่อนล็อก)
   - เก็บ `answer_text` (nullable) สำหรับคำถามประเภท `free_text` โดยเฉพาะ ส่วนข้อที่เป็นตัวเลือกจะเก็บ `NULL` แล้วเก็บตัวเลือกที่เลือกไว้ในตาราง `response_choices`
   - **Anti-Bias:** ถ้าผู้เข้าร่วมไม่ตอบข้อไหน จะไม่มีแถวในตารางนี้เลย (ไม่ใส่ค่า default แทน)
8. **`response_choices`** (Normalized จาก `answer_json` เพื่อไม่เก็บ JSON ใน DB)
   - เก็บตัวเลือกที่ผู้เข้าร่วมเลือกสำหรับคำถาม `single_choice` (1 แถว) และ `multi_select` (1–4 แถว)
   - ใช้ Composite FK `(response_id, question_id)` อ้างอิง `responses(id, question_id)` (`ON DELETE CASCADE`) และ `(question_id, choice_id)` อ้างอิง `choices(question_id, id)` เพื่อป้องกันการส่งตัวเลือกข้ามข้อตั้งแต่ระดับฐานข้อมูล และทำ `GROUP BY choice_id` สรุปผลกราฟแท่งด้วย SQL ได้ทันที

---

## 4. กติกาการจัดการรูปภาพ (Graceful Fallback)
- ในฐานข้อมูลเก็บเป็น path สัมพัทธ์ภายใต้โฟลเดอร์ static เช่น `images/q1.jpg` (หรือ `NULL` ถ้าไม่มีรูป)
- **ตอนสร้าง payload ส่งออกผ่าน API:** Backend จะตรวจว่าไฟล์นั้นมีอยู่จริงบน disk หรือไม่
  - ถ้ามีไฟล์: ส่ง URL ออกไป เช่น `/static/images/q1.jpg`
  - ถ้าหาไฟล์ไม่เจอ: ส่ง `null` แทน (ไม่ให้หน้าจอมือถือแสดงรูปแตกหรือ error) พร้อมเขียน log ระดับ `WARNING` ระบุ `question_id` / `choice_id` และ path ที่หายไป

---

## 5. CLI DB Management Specification (`python3 manage_db.py`)
ใช้ Pure Python (`print()` + `input()`) เป็นไฟล์เดี่ยวชื่อ `manage_db.py` วางที่ root ของโปรเจกต์ รันได้ด้วยตัวเอง 100% โดยไม่ depend on `app/` (ใช้แค่ Python stdlib และอ่านโครงสร้างตารางจากไฟล์ `schema.sql` กลางไฟล์เดียวร่วมกับ `app/`)

ภายในไฟล์แยกฟังก์ชันจัดการฐานข้อมูล (เช่น `init_db`, `add_question`, `switch_questions`) ออกจากฟังก์ชันหน้าจอเมนู เพื่อให้ `pytest` เรียกเทสต์ได้ตรงๆ โดยไม่ต้องใช้ bash script

### Menu Flow (3 ระดับ)

```mermaid
flowchart TD
    Start["รัน python3 manage_db.py"] --> Init["init DB จาก schema.sql อัตโนมัติถ้ายังไม่มี"]
    Init --> Main["Main Menu: 0 Exit / 1..N เลือก Question Set / a สร้าง Set ใหม่ / e Export"]

    Main -- "เลือก Set (1..N)" --> SetMenu["Set Submenu"]
    SetMenu -- "0" --> Main
    SetMenu -- "1 View" --> ViewQ["แสดงรายการคำถามทั้งหมดใน Set"] --> SetMenu
    SetMenu -- "2 Insert" --> AddQ["เพิ่มคำถามใหม่ (+ ตัวเลือก 1-4 ข้อ)"] --> SetMenu
    SetMenu -- "3 Edit" --> AskEdit["รับ question_id (ตรวจว่ามีจริง)"] --> EditMenu["Edit Question Submenu"]
    SetMenu -- "4 Remove" --> DelQ["ลบคำถาม (กันลบถ้ามี responses)"] --> SetMenu
    SetMenu -- "5 Switch" --> SwapQ["รับรูปแบบ idA-idB แล้วสลับ order_index"] --> SetMenu

    EditMenu -- "0" --> SetMenu
    EditMenu -- "1" --> EType["แก้ Type"] --> EditMenu
    EditMenu -- "2" --> EText["แก้คำถามหลัก"] --> EditMenu
    EditMenu -- "3" --> EImg["แก้ Image Path"] --> EditMenu
    EditMenu -- "4" --> EChoice["แก้ Choices (1-4 ข้อ)"] --> EditMenu
```

### รายละเอียดแต่ละเมนู
1. **Main Menu:**
   - `0` Exit
   - `1..N` แสดงรายการ `question_sets` ที่มีอยู่ด้วย `enumerate` เพื่อกดเข้าไปจัดการ
   - `a` สร้าง Question Set ใหม่ (`id`, `name`)
   - `e` Export ข้อมูล Session เป็นไฟล์ JSON
2. **Set Submenu (หลังเลือก Question Set):**
   - `0` Back to Main Menu
   - `1` View Questions (แสดง `id`, `order_index`, `type`, `text`, `image_path` และ `choices` ของทุกข้อ)
   - `2` Insert Question (เพิ่มคำถามใหม่ และถ้าเป็น `single_choice`/`multi_select` ให้กรอกตัวเลือก 1–4 ข้อ)
   - `3` Edit Question (ถาม `question_id` ก่อน ถ้าเจอจึงแสดงข้อมูลข้อนั้นแล้วเข้า Edit Question Submenu)
   - `4` Remove Question (ถาม `question_id` แล้วลบ โดยป้องกันการลบถ้ามี `responses` ผูกอยู่แล้ว)
   - `5` Switch Questions (รับรูปแบบ `<idA>-<idB>` เพื่อสลับ `order_index` ของสองข้อในชุดเดียวกัน)
3. **Edit Question Submenu (หลังใส่ `question_id` ที่ถูกต้อง):**
   - `0` Leave (กลับไป Set Submenu)
   - `1` Edit Type (ถ้าเปลี่ยนเป็น `free_text` ให้ยืนยันและล้าง `choices` เดิม)
   - `2` Edit Question Text (คำถามหลัก)
   - `3` Edit Image Path (เว้นว่างเพื่อตั้งเป็น `null`)
   - `4` Edit Choices (เพิ่ม/แก้/ลบตัวเลือก ใช้ได้เฉพาะ `single_choice` และ `multi_select`)

---

## 6. Module & Function Contract Diagram (Mermaid)

แผนภาพแสดงขอบเขตของแต่ละไฟล์ ชื่อฟังก์ชัน พารามิเตอร์ และค่าที่คืนกลับ (โดย `app/database/db.py` และ `manage_db.py` ต่างอ่าน `schema.sql` ร่วมกัน แต่ **ไม่มีการ import ข้ามกัน**)

```mermaid
classDiagram
    class schema_sql["schema.sql"] {
        <<DDL>>
        question_sets
        questions
        choices
        sessions
        session_locked_questions
        participants
        responses
        response_choices
    }

    class app_database_db["app/database/db.py"] {
        <<module>>
        +init_db(db_path: Path or str) Connection
        +resolve_image_url(image_path: str or None, static_dir: Path, context_id: str) str or None
    }

    class manage_db["manage_db.py"] {
        <<standalone module>>
        +init_db(db_path: Path or str) Connection
        +create_question_set(conn: Connection, set_id: str, name: str) None
        +list_question_sets(conn: Connection) list~dict~
        +add_question(conn: Connection, question_set_id: str, question_id: str, order_index: int, q_type: str, text: str, image_path: str or None, choices: list~dict~ or None) None
        +add_choice(conn: Connection, question_id: str, choice_id: str, order_index: int, label: str, image_path: str or None) None
        +list_questions(conn: Connection, question_set_id: str) list~dict~
        +update_question_text(conn: Connection, question_id: str, text: str) None
        +update_question_image(conn: Connection, question_id: str, image_path: str or None) None
        +update_question_choices(conn: Connection, question_id: str, choices: list~dict~) None
        +update_question_type(conn: Connection, question_id: str, new_type: str) None
        +remove_question(conn: Connection, question_id: str) None
        +switch_questions(conn: Connection, question_set_id: str, swap_spec: str) None
        +export_session_json(conn: Connection, session_id: str, output_path: Path or str) dict
        +run_cli(db_path: Path or str) None
    }

    app_database_db ..> schema_sql : reads DDL
    manage_db ..> schema_sql : reads DDL
```

---

## 7. Edge Cases ที่ต้องรับมือ (และนำไปแตก Test Cases)
1. **เปิด Foreign Key จริง:** พยายามเพิ่ม `choice` หรือ `response` ด้วย `question_id` ที่ไม่มีอยู่จริงต้องถูก SQLite ปฏิเสธ (`IntegrityError`)
2. **ประเภทคำถามไม่ถูกต้อง:** พยายามใส่ `type` อื่นนอกจาก `single_choice`, `multi_select`, `free_text` ต้องถูกปฏิเสธ
3. **ข้อ `free_text` กับตัวเลือก:** ห้ามเพิ่ม `choice` เข้าไปในคำถามที่เป็น `free_text` และตอนดึงคำถามออกต้องได้ `choices: []` เสมอ
4. **จำนวนตัวเลือกเกินขอบเขต:** ห้ามเพิ่ม `choice` เกิน 4 ข้อต่อ 1 คำถาม (`single_choice` / `multi_select`)
5. **ลำดับข้อซ้ำภายในชุดเดียวกัน:** พยายามเพิ่มคำถามที่มี `order_index` ซ้ำใน `question_set_id` เดียวกันต้องถูกปฏิเสธ (แต่คนละ `question_set_id` ใช้ `order_index` เดียวกันได้)
6. **ไฟล์รูปหายบน disk:** คำถามหรือตัวเลือกที่มี `image_path` แต่ไม่มีไฟล์จริง ต้องคืน `image: null` พร้อมออก `WARNING` log
7. **แก้คำตอบทับของเดิม (Upsert):** ผู้เข้าร่วมคนเดิมส่งคำตอบข้อเดิมซ้ำ ต้องอัปเดตแถวเดิม ไม่สร้างแถวซ้ำ
8. **อายุอยู่นอกช่วง:** พยายามสร้าง participant ด้วยอายุ `<= 0` หรือ `>= 120` ต้องถูกปฏิเสธ
9. **WAL mode ทำงานจริง:** ตรวจสอบหลัง `init` ว่า `PRAGMA journal_mode` คืนค่า `wal`
10. **Switch Questions (`<idA>-<idB>`):** สลับ `order_index` ของ 2 ข้อใน `question_set_id` เดียวกันได้โดยไม่ติด `UNIQUE constraint failed` (ใช้ค่าชั่วคราวใน transaction เดียวกัน) และปฏิเสธถ้า format ผิดหรือ `id` ไม่อยู่ในชุดเดียวกัน
