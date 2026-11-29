# FaceFlow Kiosk (`kiosk-frontend`) – HR Attendance Copilot

Website **Face Attendance Kiosk độc lập**, xây dựng trực tiếp trên giao diện webcam, khung nhận diện bounding box (`<canvas>`) và quy trình nhận diện đã kiểm chứng của **FaceFlow** (`experiments/face_webcam_demo/`), kết nối thẳng tới **HR Attendance Copilot FastAPI Backend** (`/api/kiosk/*`) và dùng chung **Database** với HR Portal (Supabase PostgreSQL / SQLite).

- **Giữ nguyên từ FaceFlow:** Giao diện dark-pine (`#0b2632` / `#66e4c0` / `#f2f6f7` / `#126b60`), webcam lifecycle (`getUserMedia`, timeout 15s, chọn camera, `Bật camera` / `Tắt camera`, `LIVE` / `OFFLINE`), khung bounding box thời gian thực (`POST /api/kiosk/preview`, `1–3 fps`), thẻ kết quả nhận diện kèm ảnh chụp tạm trong RAM, và bảng thống kê hôm nay (`GET /api/kiosk/recent`).
- **Tách sạch khỏi Kiosk (đã chuyển về HR Portal):** Không có màn hình quản lý nhân viên, không có đăng ký/xóa khuôn mặt, không dùng SQLite cục bộ (`demo.db`), không dùng tài khoản đăng nhập HR.
- **Liveness Detection đa khung hình:** Khi `kiosk.liveness_required = true`, Kiosk tự động chụp chuỗi 4 khung hình liên tiếp trong RAM (giãn cách ~260ms, tự hủy ngay sau khi gửi) gửi cùng `POST /api/kiosk/scan` để Backend xác minh người thật bằng `2d106det.onnx` + tín hiệu thụ động (và model PAD ONNX tùy chọn qua `FACE_PAD_MODEL_PATH`) trước khi đối chiếu danh tính và ghi nhận chấm công.
- **Bảo mật thiết bị:** Xác thực bằng **phiên thiết bị HttpOnly Cookie** cấp từ mã ghép nối một lần (`Pairing Code`) tạo tại HR Portal (`/admin/kiosk`).

## 1. Chạy môi trường Local Development

```bash
cd kiosk-frontend
npm install
npm run dev
```

Mặc định chạy tại: `http://localhost:5174` (proxy `/api` sang HR Backend `http://127.0.0.1:8000`).

## 2. Cấu hình biến môi trường

Sao chép `.env.example` thành `.env`:

```env
VITE_API_BASE_URL=/api
VITE_SCAN_INTERVAL_MS=1800
```

Khi triển khai tách domain thật (ví dụ `https://kiosk.example.com` gọi `https://api.example.com`):

```env
VITE_API_BASE_URL=https://api.example.com/api
```

> **Lưu ý HTTPS & Webcam:** Trình duyệt chỉ cho phép `navigator.mediaDevices.getUserMedia()` trên `https://` hoặc `http://localhost` / `http://127.0.0.1`. Khi triển khai domain thật bắt buộc bật SSL/HTTPS và khai báo domain Kiosk trong `CORS_ORIGINS` của Backend (tuyệt đối không dùng `*`).

## 3. Kích hoạt thiết bị lần đầu (dành riêng HR/Admin) & Vận hành hằng ngày

- **Luồng sử dụng hằng ngày (`/`):** Nhân viên mở máy chấm công **không bao giờ thấy form nhập Device ID / Pairing Code**.
  - Nếu thiết bị đã kích hoạt: trình duyệt tự gửi **HttpOnly Cookie bền vững** (tự làm mới khi khởi động lại trình duyệt), xác thực với HR Backend và mở thẳng màn hình webcam **FaceFlow**.
  - Nếu thiết bị chưa kích hoạt hoặc đã bị thu hồi: hiển thị thông báo liên hệ HR/Admin (không hiển thị form nhập mã, không ghi công giả).
- **Kích hoạt một lần đầu tiên (HR/Admin):**
  1. Trên **HR Portal** (`http://127.0.0.1:5173`), Quản trị viên mở **Face Kiosk → Thiết bị** (`/admin/kiosk`).
  2. Nhấn **Mã kích hoạt** trên thiết bị (VD: `KIOSK-HQ-01`) để nhận **Liên kết kích hoạt tự động 1 chạm** (`/admin-setup#device_id=...&code=...`, hiệu lực 15 phút, dùng 1 lần).
  3. Mở liên kết đó (hoặc truy cập `/admin-setup`) trên trình duyệt máy Kiosk → hệ thống tự xác thực, xóa mã khỏi thanh địa chỉ, lưu phiên trong **HttpOnly Cookie** (tồn tại qua refresh và khởi động lại trình duyệt) và chuyển thẳng sang màn hình webcam `/`.
  4. Khi cần thu hồi máy chấm công, Quản trị viên nhấn **Thu hồi phiên** hoặc **Vô hiệu hóa** trên HR Portal — Kiosk lập tức dừng camera và bị chặn chấm công.

## 4. Build & Kiểm thử độc lập

```bash
npm test
npm run build
```

Output build tĩnh nằm tại `kiosk-frontend/dist/`, có thể deploy độc lập lên Vercel / Netlify / Nginx mà không phụ thuộc vào build của `frontend/`.
