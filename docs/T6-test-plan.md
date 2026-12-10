# T6 Test Plan: Docker, Concurrency Check & EC2 Deploy

## 1. Automated Tests (`tests/test_t6.py`)

| ID | Test Case | Expected Result |
| :--- | :--- | :--- |
| TC-01 | `GET /health` คืนสถานะพร้อมทำงาน | `200 OK`, `{"status": "ok"}` |
| TC-02 | จำลอง **40 concurrent participants** เข้าห้องและส่งคำตอบพร้อมกันใน burst เดียว | ทุก request คืน `201` / `200` (0 errors, 0 `database is locked`) และ DB มีครบ 40 participants + 40 responses |
| TC-03 | จำลอง **Container Restart Persistence** (ปิด `create_app()` ตัวที่ 1 แล้วเปิด `create_app()` ตัวที่ 2 บน `db_path` เดิม) | สถานะห้อง (`IN_PROGRESS`), ข้อที่ล็อก, และคำตอบทั้ง 40 แถวยังอยู่ครบ 100% |
| TC-04 | ตรวจสอบความสะอาดของไฟล์ Docker (`Dockerfile`, `.dockerignore`, `docker-compose.yml`, `.env.example`) | มี `--workers 1`, `.dockerignore` กัน `.env` และ `*.db`, และ `docker-compose.yml` mount `/app/data` |

## 2. Live Concurrency Load Test (`scripts/load_test.py`)

รันยิงใส่เซิร์ฟเวอร์จริง (Local หรือ EC2) ด้วยผู้เข้าร่วมจำลอง 40 คนที่เปิด WebSocket ค้างไว้พร้อมกันและยิง `PUT /responses` ในวินาทีเดียวกัน:
- ตรวจสอบ `failed_requests == 0`
- ตรวจสอบ `stats.total_participants == 40` และ `stats.answered_count == 40`
- ตรวจสอบ latency (p50 / p95 / max) อยู่ในเกณฑ์ลื่นไหล (< 500ms)
