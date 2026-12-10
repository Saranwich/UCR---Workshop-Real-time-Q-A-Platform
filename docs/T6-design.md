# T6 Design: Docker, Concurrency Check & AWS EC2 Deploy

## 1. เป้าหมายและขอบเขต (Goal & Scope)

แพ็กระบบทั้งหมด (FastAPI + SQLite + WebSocket + Frontend 3 Views) ลงใน **Docker Container เดียว** ที่ย้ายขึ้น AWS EC2 ได้ทันที พร้อมสคริปต์จำลองโหลด **30–40 concurrent users** เพื่อยืนยันว่าไม่มีปัญหา `database is locked` และข้อมูลยังคงอยู่ครบหลัง restart container

หลักการออกแบบสำคัญของ T6:
- **Single Process (`--workers 1`):** บังคับรัน Uvicorn ด้วย `--workers 1` เสมอ เพื่อให้ `ConnectionManager` ใน RAM แชร์ WebSocket connections ร่วมกันทั้งระบบ และลด write contention บน SQLite
- **External SQLite Volume (`./data:/app/data`):** เก็บไฟล์ `workshop.db` (รวมถึง `-wal` และ `-shm`) ไว้นอก container บน disk ของ host เพื่อไม่ให้ข้อมูลหายเมื่อสั่ง `docker compose restart` หรือ rebuild image ใหม่
- **Zero Secrets in Image:** ไม่ใส่ `.env` หรือไฟล์ `.db` ลงใน Docker image (กันไว้ด้วย `.dockerignore`) แต่ส่ง `HOST_PIN` เข้ามาตอน runtime ผ่าน `env_file: .env`
- **Healthcheck (`GET /health`):** มี endpoint `/health` สำหรับให้ Docker และผู้ดูแลตรวจสอบว่าเซิร์ฟเวอร์พร้อมรับงาน

---

## 2. Deployment Architecture Diagram (Mermaid)

```mermaid
flowchart LR
    subgraph Workshop["Workshop Room (Wi-Fi / Mobile Network)"]
        P["Participants Mobile x30-40\n/s/{session_id}"]
        H["Host Laptop\n/host"]
        S["Big Screen Projector\n/screen/{session_id}"]
    end

    subgraph EC2["AWS EC2 Instance (Ubuntu)"]
        SG["Security Group\nInbound TCP 22, 8000 (or 80)"]
        subgraph Container["Docker Container (uvicorn --workers 1)"]
            APP["FastAPI App\nREST + WebSocket + Frontend + QR SVG"]
            WS["In-Memory ConnectionManager"]
        end
        VOL_DB[("Host Volume ./data\nworkshop.db + WAL")]
        VOL_IMG[("Host Volume ./static\nQuestion Images")]
        ENV[".env\nHOST_PIN=..."]
    end

    P -- "HTTP / WS" --> SG
    H -- "HTTP / WS" --> SG
    S -- "WS" --> SG
    SG --> APP
    APP <--> WS
    APP <--> VOL_DB
    APP --> VOL_IMG
    ENV -. "runtime env" .-> Container
```

---

## 3. Environment Variables & Volumes

| ตัวแปร / Path | ค่าเริ่มต้น | หน้าที่ |
| :--- | :--- | :--- |
| `HOST_PIN` | *(ต้องตั้งค่าเองใน `.env`)* | รหัสผ่านสำหรับ Host Control API และ Host WebSocket (fail-closed ถ้าว่าง) |
| `DB_PATH` | `/app/data/workshop.db` | ตำแหน่งไฟล์ SQLite ภายใน container (ผูกกับ `./data` บน host) |
| `STATIC_DIR` | `/app/static` | โฟลเดอร์รูปภาพคำถาม (ผูกกับ `./static` บน host) |
| `APP_PORT` | `8000` | พอร์ตบนเครื่อง Host ที่แมปเข้าพอร์ต `8000` ของ container (ตั้งเป็น `80` บน EC2 ได้ถ้าต้องการ URL ไม่มีพอร์ต) |

---

## 4. ขั้นตอน Deploy ขึ้น AWS EC2 (Runbook)

1. **เปิดพอร์ตใน EC2 Security Group:**
   - `SSH (22)` เฉพาะ IP ของตัวเอง
   - `Custom TCP (8000)` หรือ `HTTP (80)` สำหรับ `0.0.0.0/0` (เพื่อให้มือถือผู้เข้าร่วมสแกน QR เข้าได้)
2. **ติดตั้ง Docker & Docker Compose บน Ubuntu EC2:**
   ```bash
   sudo apt-get update && sudo apt-get install -y docker.io docker-compose-v2
   sudo usermod -aG docker $USER
   # logout แล้ว login ใหม่ 1 ครั้ง
   ```
3. **Clone repo และสร้างไฟล์ `.env`:**
   ```bash
   git clone https://github.com/Saranwich/UCR---Workshop-Real-time-Q-A-Platform.git
   cd UCR---Workshop-Real-time-Q-A-Platform
   cp .env.example .env
   nano .env   # แก้ HOST_PIN เป็นรหัสจริงของงาน
   mkdir -p data static/images
   ```
4. **สร้างชุดคำถามลง SQLite (ก่อนเริ่มงาน):**
   ```bash
   docker compose run --rm app uv run --no-sync python manage_db.py
   ```
5. **Build & Run Container:**
   ```bash
   docker compose up -d --build
   docker compose ps
   curl http://localhost:8000/health
   ```
6. **ทดสอบรับโหลด 40 คนพร้อมกัน (optional บน EC2 หรือเครื่อง local):**
   ```bash
   uv run python scripts/load_test.py --base-url http://<EC2-PUBLIC-IP>:8000 --pin <HOST_PIN> --users 40 --question-set <SET_ID>
   ```
7. **Export ข้อมูลหลังจบงาน:**
   ```bash
   docker compose exec app uv run --no-sync python manage_db.py
   # เลือกเมนู Export session JSON หรือ backup ไฟล์ ./data/workshop.db โดยตรง
   ```

---

## 5. Edge Cases & Concurrency Safeguards

| สถานการณ์ (Edge Case) | การป้องกันและการตรวจสอบ |
| :--- | :--- |
| **40 คนกดส่งคำตอบวินาทีเดียวกัน** | SQLite เปิด `PRAGMA journal_mode = WAL` + `PRAGMA busy_timeout = 5000` ทำให้ writer รอคิวได้สูงสุด 5 วินาทีโดยไม่โยน `database is locked` และทดสอบจริงด้วย `tests/test_t6.py` + `scripts/load_test.py` |
| **Container restart กลางงาน** | `./data:/app/data` เป็น bind mount บนเครื่อง host ทำให้สถานะห้อง (`sessions`), ข้อที่ล็อก (`session_locked_questions`), และคำตอบทั้งหมดยังอยู่ครบ 100% และหน้าเว็บทั้ง 3 จอจะ auto-reconnect WebSocket ภายใน 2 วินาที |
| **ลืมตั้ง `HOST_PIN` ใน `.env`** | Backend ออกแบบแบบ fail-closed (`500` บน HTTP / `4001` บน WS) ไม่มี default PIN ที่เดาได้หลุดขึ้น production |
| **เผลอส่ง `.env` หรือ `.db` เข้า Docker image** | `.dockerignore` บล็อก `.env`, `*.db*`, `local/`, และ `.venv/` ออกจาก build context |
