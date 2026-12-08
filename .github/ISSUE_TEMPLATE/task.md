---
name: MVP Task
about: Task template with 5-stage Definition of Done
title: "[T#] "
labels: []
assignees: []
---

## Goal
<!-- อธิบายสั้นๆ ว่า task นี้ทำอะไรและแก้ปัญหาอะไร -->

## Scope
- [ ] <!-- ขอบเขตงานหลักที่ต้องทำให้เสร็จ -->

---

## Definition of Done (DoD)

### 1. Design
- [ ] สรุปขอบเขต, schema หรือ API contract ของ task นี้ไว้ใน `docs/`
- [ ] มี Mermaid diagram แสดงโครงสร้างหรือ flow หลักของ task (เช่น ER, State, Sequence หรือ Deployment diagram)
- [ ] ระบุ edge cases สำคัญที่ต้องรับมือให้ครบก่อนเริ่มเขียนโค้ด

### 2. Test
- [ ] แตก test cases จาก Design (ทั้งเคสปกติและ edge cases)
- [ ] เขียน automated test ใน `tests/` และรันผ่านทั้งหมด

### 3. Code
- [ ] เขียนโค้ดให้ครบตาม Design แยกหน้าที่ชัดเจน ไม่ hardcode secret หรือ magic value
- [ ] อธิบายการทำงานของโค้ดและเครื่องมือที่ใช้ใน task นี้ได้เองทุกส่วน

### 4. Integration
- [ ] เชื่อมต่อกับส่วนอื่นของระบบที่มีอยู่แล้วทำงานร่วมกันได้จริง
- [ ] รัน test suite ทั้งหมดแล้วไม่ทำให้ฟีเจอร์เดิมพัง

### 5. Presentation
- [ ] ทดสอบรันให้เห็นผลจริง (เดโมผ่านหน้าเว็บ, API หรือ log)
- [ ] อัปเดตสถานะในเอกสารหรือบอร์ดให้พร้อมเล่าต่อได้ว่า task นี้ทำอะไรเสร็จไปบ้าง
