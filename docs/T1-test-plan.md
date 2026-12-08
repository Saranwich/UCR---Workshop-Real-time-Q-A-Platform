# T1 Test Plan: Relational SQLite Schema & CLI DB Management

เอกสารนี้สรุปแผนการทดสอบสำหรับ **T1** อ้างอิงจากสเปกใน [T1-design.md](./T1-design.md) เพื่อใช้เป็นพิมพ์เขียวในการเขียนชุดทดสอบแบบ Test-First ใน `tests/test_t1.py` ก่อนลงมือเขียน `schema.sql` และ `manage_db.py`

---

## 1. แนวทางการทดสอบและเครื่องมือ

- **Framework:** `pytest` (ไม่ใช้ bash script ภายนอก)
- **ไฟล์ทดสอบ:** `tests/test_t1.py` (ต้องขึ้นต้นด้วย `test_` เพื่อให้ `pytest` ค้นหาอัตโนมัติ)
- **Test Isolation:** ทุก test case ใช้ไฟล์ SQLite แยกกันผ่าน `tmp_path` fixture เพื่อไม่ให้ข้อมูลค้างจาก test ก่อนหน้า

### วัตถุดิบ `pytest` ที่ใช้ในชุดนี้

| วัตถุดิบ | บทบาทใน T1 |
| :--- | :--- |
| `test_*` + `assert` | ตรวจผลลัพธ์ปกติ (Happy Path) |
| `pytest.raises(ErrorType)` | ตรวจว่าโค้ดหรือ SQLite โยน Exception ที่ตั้งใจไว้จริง |
| `@pytest.fixture` + `tmp_path` | สร้างไฟล์ `.db` ชั่วคราวและโหลด `schema.sql` ใหม่ทุก test แล้วปิด connection ตอนจบ |
| `@pytest.mark.parametrize` | รัน test เดิมซ้ำด้วยค่าขอบเขตหลายชุด (เช่น `age`, format ของ `<idA>-<idB>`) |
| `monkeypatch`, `capsys`, `caplog` | จำลอง `input()`, ดักข้อความ `print()` ของเมนู CLI, และตรวจ `WARNING` log กรณีไฟล์รูปหาย |

---

## 2. รายการ Test Cases ทั้งหมด (19 Tests)

### กลุ่ม 1: Schema และ Connection (3 tests)

| # | ชื่อ Test | สิ่งที่ตรวจ | ผลที่คาดหวัง | อ้างอิง |
| :--- | :--- | :--- | :--- | :--- |
| 1 | `test_init_db_creates_all_tables_and_pragmas` | รัน `init_db` บนไฟล์ DB ใหม่ | มีครบ 8 ตาราง, `PRAGMA journal_mode` เป็น `wal`, `PRAGMA foreign_keys` เป็น `1` | Edge Case #9 |
| 2 | `test_init_db_is_idempotent` | รัน `init_db` ซ้ำบนไฟล์ DB ที่มีข้อมูลอยู่แล้ว | ไม่เกิด Error และข้อมูลเดิมยังอยู่ครบ | Happy Path |
| 3 | `test_foreign_keys_enforced` | พยายามแทรก `choices` หรือ `responses` ด้วย `question_id` ที่ไม่มีอยู่จริง | SQLite โยน `sqlite3.IntegrityError` | Edge Case #1 |

### กลุ่ม 2: Question Sets, Questions และ Choices (6 tests)

| # | ชื่อ Test | สิ่งที่ตรวจ | ผลที่คาดหวัง | อ้างอิง |
| :--- | :--- | :--- | :--- | :--- |
| 4 | `test_create_and_list_question_sets` | สร้าง `question_set` ใหม่ (`id` แบบ `TEXT`, `name`) แล้วดึงรายการทั้งหมด รวมถึงลองสร้าง `id` ซ้ำ | ดึงรายการได้ตรง และสร้าง `id` ซ้ำต้องโยน Error | Happy Path |
| 5 | `test_insert_question_with_choices_and_view` | เพิ่มคำถาม `single_choice` / `multi_select` พร้อมตัวเลือก 1–4 ข้อ แล้วดึงข้อมูลมาแสดง | ได้ข้อมูลคำถามและตัวเลือกครบ เรียงตาม `order_index` | Happy Path |
| 6 | `test_invalid_question_type_rejected` | เพิ่มคำถามด้วย `type` ที่ไม่อยู่ใน 3 ค่าที่กำหนด (เช่น `"rating"`) | ถูกปฏิเสธ (`ValueError` หรือ `sqlite3.IntegrityError`) | Edge Case #2 |
| 7 | `test_free_text_choices_rules` | เพิ่มคำถาม `free_text` แล้วดึงข้อมูลออก และลองเพิ่ม `choice` เข้าไปในข้อนี้ | ตอนดึงออกต้องได้ `choices == []` และห้ามเพิ่ม `choice` เข้าไป | Edge Case #3 |
| 8 | `test_choices_limit_max_four` | พยายามเพิ่มตัวเลือกข้อที่ 5 เข้าไปในคำถามเดียว | ถูกปฏิเสธ ไม่ให้เกิน 4 ข้อ | Edge Case #4 |
| 9 | `test_order_index_unique_per_set` | ใส่ `order_index` ซ้ำใน `question_set_id` เดียวกัน เทียบกับใส่ `order_index` เดียวกันคนละ `question_set_id` | ชุดเดียวกันต้องโยน `IntegrityError`, คนละชุดต้องผ่าน | Edge Case #5 |

### กลุ่ม 3: Edit, Remove และ Switch คำถาม (5 tests)

| # | ชื่อ Test | สิ่งที่ตรวจ | ผลที่คาดหวัง | อ้างอิง |
| :--- | :--- | :--- | :--- | :--- |
| 10 | `test_edit_question_fields` | แก้ข้อความคำถาม, แก้/ล้าง `image_path` เป็น `None`, แก้ `choices`, และเปลี่ยน `type` เป็น `free_text` | ค่าทุกฟิลด์อัปเดตตรง และเมื่อเปลี่ยนเป็น `free_text` ต้องล้าง `choices` เดิมออกหมด | CLI Spec |
| 11 | `test_remove_question_without_responses` | ลบคำถามที่ยังไม่มีแถวใน `responses` | ลบคำถามและ `choices` ที่ผูกกับข้อนั้นออกสำเร็จ | CLI Spec |
| 12 | `test_remove_question_blocked_when_responses_exist` | พยายามลบคำถามที่มี `responses` ผูกอยู่แล้ว | โดนบล็อกด้วย Error และข้อมูลคำถามกับคำตอบยังอยู่ครบ | CLI Spec |
| 13 | `test_switch_questions_swaps_order_index` | สลับ `order_index` ของ 2 ข้อในชุดเดียวกันด้วยรูปแบบ `<idA>-<idB>` | ลำดับสลับกันเรียบร้อยโดยไม่ติด `UNIQUE constraint failed` | Edge Case #10 |
| 14 | `test_switch_questions_invalid_input_rejected` | ทดสอบ input ที่ผิดรูปแบบ (ไม่มี `-`, `id` ไม่มีจริง, ซ้ำข้อเดิม, หรือ 2 ข้ออยู่คนละชุด) | ถูกปฏิเสธทั้งหมดและลำดับเดิมไม่เปลี่ยน | Edge Case #10 |

### กลุ่ม 4: ตารางหน้างานและรูปภาพ (3 tests)

| # | ชื่อ Test | สิ่งที่ตรวจ | ผลที่คาดหวัง | อ้างอิง |
| :--- | :--- | :--- | :--- | :--- |
| 15 | `test_participant_age_bounds` | ทดสอบสร้าง `participant` ด้วยค่าผ่าน (`1`, `25`, `119`) และไม่ผ่าน (`-1`, `0`, `120`, `200`) | ค่าผ่านบันทึกได้, ค่านอกช่วงโยน `sqlite3.IntegrityError` | Edge Case #8 |
| 16 | `test_response_upsert_updates_existing_row` | ผู้เข้าร่วมคนเดิมส่งคำตอบข้อเดิมซ้ำ 2 รอบ | อัปเดตแถวเดิม (`COUNT(*) == 1`) และเก็บคำตอบล่าสุด | Edge Case #7 |
| 17 | `test_image_graceful_fallback_logs_warning` | ตรวจฟังก์ชัน resolve รูปภาพทั้งกรณีมีไฟล์จริงบน disk และกรณีไฟล์หาย | มีไฟล์คืน `/static/<path>`, ไฟล์หายคืน `None` พร้อม log ระดับ `WARNING` | Edge Case #6 |

### กลุ่ม 5: Export และ CLI Menu (2 tests)

| # | ชื่อ Test | สิ่งที่ตรวจ | ผลที่คาดหวัง | อ้างอิง |
| :--- | :--- | :--- | :--- | :--- |
| 18 | `test_export_session_json` | Export ข้อมูล session ที่มีทั้งข้อที่ตอบและข้อที่ไม่ได้ตอบเป็นไฟล์ JSON | ไฟล์ JSON มีโครงสร้างและข้อมูลครบ ข้อที่ไม่ได้ตอบไม่มีการเติมค่า default (Anti-Bias) | CLI Spec |
| 19 | `test_cli_menu_flow_smoke` | จำลองการพิมพ์คำสั่งผ่าน `monkeypatch` เข้า Main Menu -> สร้าง Set -> เข้า Set Submenu -> ออกด้วย `0` | โปรแกรมทำงานจบปกติไม่แครช และข้อความเมนูตรงตามที่ออกแบบ | CLI Spec |

---

## 3. เกณฑ์ผ่าน Stage 2 (Test)

- สร้างไฟล์ `tests/test_t1.py` ครบทั้ง 19 tests ตามตารางข้างต้น
- รัน `pytest` แล้วทุก test ขึ้น **FAIL** ด้วยเหตุผลที่คาดไว้ (ยังไม่มี `schema.sql` และ `manage_db.py`) ก่อนเริ่ม Stage 3 (Code)
