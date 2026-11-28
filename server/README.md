# Server + web quản trị (Đồ án 2 – M3)

FastAPI + SQLite, web React build sẵn và phục vụ cùng cổng 8000. Chạy bằng Docker Compose trên laptop; Raspberry Pi
(thư mục `edge/`) gửi sự kiện và nhận dữ liệu nhân viên qua Sync Agent.

```
Pi (edge/)                                   Laptop (Docker)
 Process B: YuNet → MiniFASNet → SFace        server: FastAPI ─ SQLite (server_data/server.db)
   → bỏ phiếu → SQLite + outbox                 ├─ /api/...      API cho Pi (X-Device-Token)
 Process A: camera, kiosk, watchdog            ├─ /api/..., /auth  API cho web (cookie đăng nhập)
   └─ Sync Agent ── HTTP/JSON ───────────────► └─ /              web React (9 chức năng)
```

## 1. Chạy server trên laptop (Windows)

Cần: **Docker Desktop** (bật WSL2), Git.

```powershell
git clone https://github.com/Duytrg7/Face-Recognition-Attendance-System.git
cd Face-Recognition-Attendance-System
git checkout m3-dev
copy server\.env.example server\.env      # rồi sửa ADMIN_PASSWORD, DEVICE_TOKEN
docker compose up -d --build              # lần đầu 3–6 phút
docker compose logs -f server             # thấy "Embedder: {'ready': True ...}" là ổn
```

Mở `http://localhost:8000`, đăng nhập bằng `ADMIN_USERNAME` / `ADMIN_PASSWORD` trong `.env`, rồi đổi mật khẩu ở
mục tài khoản (góc dưới bên trái).

- Pi truy cập server qua **IP LAN của laptop** (`ipconfig` → IPv4 của card Wi-Fi), ví dụ `http://192.168.1.100:8000`.
  Lần đầu Windows hỏi tường lửa thì chọn **Allow**; nếu Pi không vào được, mở cổng 8000 (Private network).
- Dữ liệu nằm trong `server_data/` (CSDL, ảnh mẫu, snapshot giả mạo) – **không đưa lên Git**.
- Nếu lúc build không tải được mô hình (log có `[!] không tải được`): chép 2 file
  `face_detection_yunet_2023mar.onnx`, `face_recognition_sface_2021dec.onnx` từ `edge/models/` trên Pi vào
  `server_data/models/` rồi `docker compose restart`.

Lệnh hay dùng: `docker compose ps` · `docker compose restart` · `docker compose down` (dữ liệu vẫn giữ) ·
`docker compose up -d --build` (sau khi `git pull`).

## 2. Cấu hình Pi

```bash
cd ~/face_attendance && git fetch origin && git checkout m3-dev
cd edge                                 # kích hoạt venv bạn vẫn dùng ở M2
pip install requests
nano config.yaml        # server.url = http://<IP laptop>:8000 ; server.device_token = DEVICE_TOKEN trong .env
python -m attendance.app                 # kiosk; thanh trạng thái hiện "Server: ● đã kết nối"
```

Chuyển 2 người đã đăng ký ở M2 lên server (một lần): `python tools/migrate_to_server.py --user admin`.

## 3. Chức năng web (danh mục M0)

| # | Chức năng | Trang |
|---|---|---|
| 1 | Đăng nhập, phân quyền admin / nhân viên | Đăng nhập, Tài khoản |
| 2 | Thêm / sửa / xoá nhân viên | Nhân viên |
| 3 | Đăng ký khuôn mặt: chụp tại Pi hoặc tải ảnh | Nhân viên → Khuôn mặt |
| 4 | Lịch sử chấm công, lọc theo ngày / người / thiết bị | Chấm công |
| 5 | Xuất Excel (tổng hợp theo ngày + chi tiết) | Chấm công → Xuất Excel |
| 6 | Nhật ký giả mạo kèm ảnh | Giả mạo |
| 7 | Cảnh báo giả mạo, thiết bị mất kết nối (hỏi mỗi 10s) | Thông báo góc phải + số đỏ ở menu |
| 8 | Trạng thái thiết bị (FPS, nhiệt độ, lệch giờ, outbox) | Thiết bị |
| 9 | Sửa / bổ sung / huỷ bản ghi, có lưu vết | Chấm công → Sửa; Nhật ký thao tác |

Nhân viên đăng nhập chỉ thấy trang "Chấm công của tôi".

## 4. API cho Pi

| Endpoint | Mục đích |
|---|---|
| `POST /api/events` | 1–50 sự kiện chấm công / giả mạo; trả `created` / `duplicate` / `rejected` từng sự kiện. Snapshot giả mạo gửi kèm (base64) |
| `GET /api/employees/sync?since=v&model=` | Nhân viên + embedding thay đổi sau phiên bản `v` (kể cả tombstone) |
| `POST /api/devices/heartbeat` | Trạng thái thiết bị; server trả giờ server, độ lệch |
| `GET /api/enroll-requests/pending` | Yêu cầu đăng ký đang chờ của thiết bị |
| `POST /api/enroll-requests/{id}/status` | `capturing` / `failed` |
| `POST /api/enroll-requests/{id}/samples` | Ảnh crop + landmark → server tính SFace |

Tài liệu API tự sinh: `http://localhost:8000/docs`.

## 5. Kiểm thử tự động

```bash
cd server
pip install -r requirements.txt pytest httpx requests pyyaml
python -m pytest -q tests/test_server.py      # 13 test API (Pi giả lập, không cần mô hình)
python -m pytest -q tests/test_edge_sync.py   # Sync Agent thật ↔ server thật qua HTTP, gồm rút mạng
```

Hai file test chạy **riêng từng lệnh** (mỗi file dùng một CSDL tạm riêng).

## 6. Phát triển web

```bash
cd web && npm install && npm run dev      # http://localhost:5173, /api chuyển sang server cổng 8000
npm run build                              # web/dist – Docker tự build, không cần chạy tay
```
