# Hướng dẫn Vận hành & Triển khai Kiến trúc 2 Website Độc lập (HR Portal + Face Attendance Kiosk)

## 1. Kiến trúc tổng thể: TWO INDEPENDENT FRONTENDS – ONE BACKEND – ONE DATABASE

```text
┌────────────────────────────────────┐       ┌────────────────────────────────────────┐
│ Website 1: HR Attendance Copilot   │       │ Website 2: FaceFlow Attendance Kiosk   │
│ frontend/ (Port 5173)              │       │ kiosk-frontend/ (Port 5174)            │
│ Prod: https://hr.example.com       │       │ Prod: https://kiosk.example.com        │
│ Auth: Bearer JWT (5 vai trò RBAC)  │       │ Auth: HttpOnly Device Cookie (Pairing) │
│ Quản lý nhân sự, Face Enrollment,  │       │ UI FaceFlow + bbox canvas thời gian    │
│ Kiosk Devices, Face Logs, Reports  │       │ thực, KHÔNG có menu quản trị / SQLite  │
└─────────────────┬──────────────────┘       └───────────────────┬────────────────────┘
                  │ /api/auth, /api/attendance,                  │ /api/kiosk/activate, /status,
                  │ /api/face/*, /api/kiosk/devices*             │ /preview, /recent, /scan
                  └──────────────────────┬───────────────────────┘
                                         ▼
              ┌──────────────────────────────────────────────────────┐
              │ Single FastAPI Backend (backend/, Port 8000)         │
              │ Prod: https://api.example.com                        │
              │ - InsightFace buffalo_l (512-d ArcFace, CPU ONNX)    │
              │ - Fernet versioned embedding encryption              │
              │ - Atomic Auto Check-in / Check-out Policy Engine     │
              │ - Device Pairing & HttpOnly Cookie Session Auth      │
              └──────────────────────────┬───────────────────────────┘
                                         ▼
              ┌──────────────────────────────────────────────────────┐
              │ Single Shared Database (SQLite / Supabase PostgreSQL)│
              │ employees, attendance, leave_requests, holidays,     │
              │ attendance_policies, face_profiles,                  │
              │ face_consent_records, face_scan_logs,                │
              │ kiosk_devices, kiosk_device_sessions, activity_logs  │
              └──────────────────────────────────────────────────────┘
```

---

## 2. Chạy 3 thành phần trên môi trường Local Development

### Thành phần 1 – Backend FastAPI (Port `8000`)

> **Lưu ý InsightFace:** Bộ trọng số `buffalo_l` đã có sẵn tại `experiments/face_webcam_demo/models/models/buffalo_l/` (và `experiments/insightface_test/.cache/insightface/models/buffalo_l/`). Để chạy nhận diện webcam thật, chạy backend bằng môi trường Python đã cài `insightface` + `opencv-python-headless` + `onnxruntime` (hoặc cài `-e third_party/insightface/python-package` và `opencv-python-headless` vào Python backend).

```bash
cd backend
# Chạy migration cộng thêm (idempotent, bảo toàn 100% dữ liệu hiện có)
python -c "from app.db.migrations import migrate_face_kiosk_schema; print(migrate_face_kiosk_schema())"

# Khởi động FastAPI (bật FACE_AUTO_LOAD_ON_STARTUP=true nếu muốn load model ngay khi khởi động)
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

### Thành phần 2 – Website 1: HR Attendance Copilot Portal (Port `5173`)

```bash
cd frontend
npm install
npm run dev
```
Truy cập: `http://localhost:5173`

### Thành phần 3 – Website 2: Face Attendance Kiosk Độc lập (Port `5174`)

```bash
cd kiosk-frontend
npm install
npm run dev -- --port 5174
```
Truy cập: `http://localhost:5174`

---

## 3. Quy trình kích hoạt thiết bị Kiosk (không cần tài khoản HR tại máy chấm công)

1. Mở **HR Portal** (`http://localhost:5173`), đăng nhập tài khoản có quyền `kiosk.manage` (mặc định: `admin@company.vn`).
2. Vào **Face Kiosk → Thiết bị** (`/admin/kiosk`).
3. Nhấn **Thêm thiết bị** (nhập `KIOSK-HQ-03`, tên thiết bị, vị trí) hoặc nhấn **Mã kích hoạt** trên thiết bị đã có (VD: `KIOSK-HQ-01`).
4. Ghi lại **Mã thiết bị** và **Mã kích hoạt một lần** (`XXXX-XXXX-XXXX`, hiệu lực 15 phút, tự hủy sau 1 lần dùng).
5. Mở **Website Kiosk** (`http://localhost:5174`) trên máy đặt tại cửa ra vào, nhập **Mã thiết bị** + **Mã kích hoạt** → Nhấn **Kích hoạt máy chấm công**.
6. Trình duyệt Kiosk nhận **HttpOnly Cookie phiên thiết bị** (không lưu secret/JWT HR trên JavaScript) và tự động mở webcam để quét chấm công.
7. Khi cần khóa máy từ xa, vào `/admin/kiosk` nhấn **Thu hồi phiên** hoặc **Vô hiệu hóa** — mọi API `/api/kiosk/scan` từ máy đó sẽ bị từ chối ngay lập tức (`401/403`).

---

## 4. Quy trình HR đăng ký & quản lý khuôn mặt nhân viên

1. Mở **HR Portal** (`http://localhost:5173`), đăng nhập tài khoản HR (`hr@company.vn`, có quyền `face.manage`).
2. Vào **Face Kiosk → Quản lý khuôn mặt** (`/admin/face`).
3. Chọn nhân viên ở trạng thái **Chưa đăng ký** (hoặc **Cần đăng ký lại**) → nhấn **Đăng ký**.
4. Đọc thông báo mục đích sử dụng dữ liệu sinh trắc học và tích chọn **Xác nhận đồng ý (Consent v1.0)** của nhân viên.
5. Cho phép webcam tại máy HR, chụp **3–6 ảnh mẫu** (mỗi mẫu được kiểm tra chất lượng qua `POST /api/face/preview`).
6. Nhấn **Hoàn tất đăng ký khuôn mặt** → Backend kiểm tra các mẫu cùng một người, chống trùng hồ sơ khác, mã hóa vector 512 chiều bằng Fernet (`FACE_ENCRYPTION_KEY`) và lưu vào `face_profiles` + `face_consent_records` (tuyệt đối **không** lưu ảnh gốc).
7. Theo dõi toàn bộ lượt quét tại tab **Lịch sử nhận diện** (`/admin/face`) và xem bản ghi đồng bộ `Face Kiosk` tại **Chấm công** (`/attendance` → lọc nguồn `Face Kiosk`).

---

## 5. Build & Triển khai Production 2 Website Độc lập (HTTPS + Domain riêng)

### 5.1. Build 2 static bundle độc lập

```bash
# Build Website 1 (HR Portal) -> frontend/dist/
cd frontend
VITE_API_BASE_URL=https://api.example.com/api npm run build

# Build Website 2 (Face Kiosk) -> kiosk-frontend/dist/
cd ../kiosk-frontend
VITE_API_BASE_URL=https://api.example.com/api npm run build
```

### 5.2. Cấu hình Backend Production (`backend/.env`)

```env
APP_ENV=production
DATABASE_URL=postgresql://...
JWT_SECRET_KEY=<chuoi-bi-mat-toi-thieu-32-ky-tu>
FACE_ENCRYPTION_KEY=<fernet-key-chuan-hoac-bi-mat-32-ky-tu>
FACE_MODEL_NAME=buffalo_l
FACE_MODEL_VERSION=v1
FACE_ONNX_PROVIDER=CPUExecutionProvider
FACE_AUTO_LOAD_ON_STARTUP=true

# Bắt buộc liệt kê rõ domain của CẢ HAI website, TUYỆT ĐỐI KHÔNG dùng '*'
CORS_ORIGINS=https://hr.example.com,https://kiosk.example.com

# Bắt buộc HTTPS cho HttpOnly Cookie khi Kiosk và API khác subdomain
KIOSK_COOKIE_SECURE=true
KIOSK_COOKIE_SAMESITE=none
# Nếu cùng root domain (kiosk.example.com & api.example.com), có thể đặt:
# KIOSK_COOKIE_DOMAIN=.example.com

# Liveness Detection đa khung hình (InsightFace 2d106det.onnx + Passive Cues + Pluggable PAD ONNX)
FACE_LIVENESS_MIN_FRAMES=3
FACE_LIVENESS_MAX_FRAMES=6
FACE_LIVENESS_MIN_SCORE=0.55
# Tùy chọn: trỏ tới file model CNN PAD ONNX cục bộ (VD: MiniFASNet) để tăng cường chống giả mạo video replay độ phân giải cao
FACE_PAD_MODEL_PATH=
FACE_PAD_THRESHOLD=0.60

# Ngưỡng nhận diện & khung giờ (giữ đồng bộ chính sách HR; hiệu chuẩn trước khi triển khai rộng)
FACE_MATCH_THRESHOLD=0.45
FACE_SECOND_BEST_MARGIN=0.06
KIOSK_AUTO_PUNCH_ENABLED=true
KIOSK_CHECKIN_WINDOW_START=06:00
KIOSK_CHECKIN_WINDOW_END=13:00
KIOSK_CHECKOUT_EARLIEST_TIME=12:00
KIOSK_MIN_CHECKOUT_AFTER_CHECKIN_MINUTES=15
```

### 5.3. Yêu cầu HTTPS, Liveness Detection & Quyền riêng tư trước khi đưa vào sử dụng thật
1. **Bắt buộc HTTPS** cho cả `https://hr.example.com`, `https://kiosk.example.com` và `https://api.example.com` để trình duyệt cho phép `getUserMedia()` và gửi `Secure HttpOnly Cookie`.
2. **Hiệu chuẩn ngưỡng (Calibration):** Ngưỡng mặc định `0.45` / margin `0.06` (hoặc `0.62` trên Supabase nếu đã cấu hình trong `system_settings`) cần được đo FAR/FRR trên tập nhân viên có đồng ý trước khi áp dụng rộng rãi. Quản trị viên có thể điều chỉnh tại HR Portal `/admin/kiosk/config`.
3. **Bản demo tham chiếu FaceFlow:** Thư mục `experiments/face_webcam_demo/` vẫn được giữ nguyên vẹn để đối chiếu khi kiểm thử webcam vật lý thực tế. Không dùng `demo.db` hay `face.key` của bản demo trong môi trường HR.
4. **Liveness Detection (Đã tích hợp & giới hạn minh bạch):**
   - Kiosk gửi chuỗi 4 khung hình liên tiếp (`liveness_frames` trong RAM, không lưu đĩa) cùng `image` tới `POST /api/kiosk/scan`.
   - Backend chạy `MultiFrameLivenessChecker` (`backend/app/services/liveness_service.py`) **trước** bước đối chiếu khuôn mặt: kiểm tra chống trùng lặp frame (SHA-256 + pixel MAD), tính nhất quán cùng một người trên cả chuỗi (chống face-swap), `2d106det.onnx` EAR chớp mắt + biến thiên góc đầu 2D (`yaw_proj`/`pitch_ratio`), chống lắc ảnh phẳng (`rigid_plane_motion`), và tín hiệu thụ động (độ nét Laplacian, lóa màn hình HSV, sắc độ YCrCb, moiré FFT).
   - **Tương thích tuyệt đối 512 chiều:** Nạp thêm `landmark_2d_106` hoàn toàn không làm thay đổi vector embedding `w600k_r50.onnx` (cosine similarity = `1.000000`), không yêu cầu nhân viên đã đăng ký (như `NV081`) phải đăng ký lại.
   - **Giới hạn minh bạch:** Khi chưa cấu hình file trọng số CNN PAD chuyên dụng (`FACE_PAD_MODEL_PATH`), hệ thống báo `pad_model_loaded = false` và **không tuyên bố** chống giả mạo video replay độ phân giải cao. Khi triển khai ở khu vực an ninh cao, cấu hình thêm `FACE_PAD_MODEL_PATH` trỏ tới model MiniFASNet/CDCN định dạng `.onnx`.
5. **Giấy phép mô hình InsightFace:** Kiểm tra điều khoản thương mại của bộ trọng số `buffalo_l` trước khi triển khai thương mại đại trà.
