# SPRINT 3 – NOTIFICATION CENTER REPORT

- **Dự án:** HR Attendance Copilot
- **Ngày hoàn tất:** 2026-11-28
- **Phạm vi:** Triển khai hệ thống Thông báo tập trung (Notification Center) trên cả Database (Supabase PostgreSQL & SQLite), Backend API + Event Triggers (Ma trận A–F), Frontend `AppShell.tsx` + `NotificationBell.tsx`, kiểm thử tự động, kiểm thử Live Supabase API và Browser E2E đa thiết bị.
- **Bảo toàn hệ thống:** Không sửa `EmployeesPage.tsx`, không sửa nghiệp vụ nghỉ phép, không sửa RBAC lõi, không sửa Hybrid AI, không sửa Webcam/InsightFace, không xóa dữ liệu Supabase, không tạo bảng trùng, không tự ý push GitHub.
- **Kết luận nghiệm thu Sprint 3:** **PASS (100% tiêu chí đã kiểm chứng thực tế trên cả Automated Tests, Live Supabase API và Live Browser E2E)** — Dừng lại và chờ phê duyệt triển khai Sprint 4.

---

## 1. Schema Database (Đối chiếu Supabase & Migration không phá hủy)

### 1.1. Kết quả kiểm tra trước migration trên Supabase PostgreSQL
Trước khi viết migration, hệ thống đã kiểm tra trực tiếp bảng `public.notifications` trên Supabase (`database: "postgresql (supabase)"`):
- **Tình trạng trước Sprint 3:** Bảng `public.notifications` **đã tồn tại** với `0` bản ghi, có sẵn 13 cột (`notification_id`, `user_id`, `notification_type`, `title`, `message`, `link_path`, `related_entity_type`, `related_entity_id`, `priority`, `is_read`, `read_at`, `created_at`, `expires_at`), khóa ngoại `notifications_user_id_fkey -> public.users(user_id)`, ràng buộc `CHECK (NOT is_read OR read_at IS NOT NULL)`, trigger `trg_notifications_read_at`, và 1 partial index `idx_notifications_user_unread`.
- **Những gì còn thiếu so với yêu cầu Sprint 3:**
  1. Cột `dedup_key TEXT` + unique partial index chống gửi trùng khi nghiệp vụ retry.
  2. Index tổng hợp `(user_id, created_at DESC)` hỗ trợ phân trang danh sách đầy đủ mới nhất trước.
  3. Chính sách RLS sở hữu riêng (`notifications_select_own`, `notifications_update_own`) đảm bảo người dùng chỉ đọc/cập nhật thông báo của chính mình và Admin không mặc nhiên đọc thông báo cá nhân của nhân viên khác.
  4. Bảng `notifications` chưa có trong `backend/app/db/schema.sql` cho môi trường kiểm thử SQLite.

### 1.2. Ánh xạ cột DB ↔ Hợp đồng API & các bổ sung idempotent
Không xóa hay tạo lại `public.notifications`; hàm `ensure_notifications_schema(conn)` trong [migrations.py](file:///c:/Users/DEll/OneDrive/Dokumen/code/AI%20buildathon/backend/app/db/migrations.py#L417-L566) chỉ bổ sung không phá hủy:

| Trường hợp đồng Sprint 3 | Cột thực tế trong `notifications` | Kiểu dữ liệu (PG / SQLite) | Ghi chú |
| :--- | :--- | :--- | :--- |
| `id` | `notification_id` | `BIGINT IDENTITY PK` / `INTEGER PRIMARY KEY AUTOINCREMENT` | Khóa chính hiện hữu trên Supabase |
| `recipient_user_id` | `user_id` | `TEXT NOT NULL` | FK `REFERENCES users(user_id) ON UPDATE CASCADE ON DELETE CASCADE` |
| `event_type` | `notification_type` | `TEXT NOT NULL` | Ví dụ: `leave_created`, `leave_approved`, `leave_rejected`, `leave_cancelled`, `anomaly_detected`, `account_created`, `attendance_updated` |
| `title` | `title` | `TEXT NOT NULL` | Tiêu đề tiếng Việt ngắn gọn |
| `message` | `message` | `TEXT NOT NULL` | Nội dung chi tiết sự kiện |
| `link_path` | `link_path` | `TEXT NULL` | Đường dẫn điều hướng nội bộ an toàn (`/leaves?request_id=...`, `/anomalies/{id}`, `/attendance`, `/admin/accounts`, `/profile`) |
| `entity_type` | `related_entity_type` | `TEXT NULL` | `leave_request`, `anomaly`, `attendance`, `user`, `import` |
| `entity_id` | `related_entity_id` | `TEXT NULL` | Mã định danh đối tượng nghiệp vụ |
| `is_read` | `is_read` | `BOOLEAN DEFAULT FALSE` / `INTEGER DEFAULT 0` | Ràng buộc nhất quán với `read_at` (`CHECK (NOT is_read OR read_at IS NOT NULL)`) |
| `created_at` | `created_at` | `TIMESTAMPTZ DEFAULT NOW()` / `TEXT` | Trả chuẩn ISO-8601 UTC (`...Z`) trên PostgreSQL để trình duyệt hiển thị đúng giờ Việt Nam |
| *(bổ sung chống trùng)* | `dedup_key` | `TEXT NULL` | Bổ sung qua `ALTER TABLE ... ADD COLUMN IF NOT EXISTS dedup_key TEXT` |

### 1.3. Indexes & RLS đã xác minh trên Supabase PostgreSQL
- **Indexes (4):**
  1. `notifications_pkey` — `UNIQUE (notification_id)`
  2. `idx_notifications_user_created` — `(user_id, created_at DESC)` *(bổ sung mới cho phân trang mới nhất trước)*
  3. `idx_notifications_user_unread` — `(user_id, created_at DESC) WHERE is_read = FALSE` *(truy vấn unread nhanh)*
  4. `idx_notifications_dedup_key` — `UNIQUE (dedup_key) WHERE dedup_key IS NOT NULL` *(bổ sung mới chống trùng cấp DB)*
- **Row Level Security (`relrowsecurity = true`):**
  - `REVOKE ALL ON TABLE public.notifications FROM anon, authenticated;` và `GRANT ALL ... TO service_role;`.
  - Policy `notifications_select_own` (`FOR SELECT`): chỉ cho phép khi `user_id = COALESCE(NULLIF(current_setting('app.current_user_id', true), ''), NULLIF(current_setting('request.jwt.claim.sub', true), ''))`.
  - Policy `notifications_update_own` (`FOR UPDATE`, cả `USING` và `WITH CHECK`): cùng điều kiện sở hữu riêng.
  - **Không có nhánh ngoại lệ cho Admin** trong policy RLS lẫn tầng SQL Backend; mỗi truy vấn trên PostgreSQL còn gọi `set_config('app.current_user_id', current_user.user_id, true)` song song với mệnh đề `WHERE user_id = ?`.

---

## 2. Danh sách API Notification Center

Router mới tại [backend/app/api/notifications.py](file:///c:/Users/DEll/OneDrive/Dokumen/code/AI%20buildathon/backend/app/api/notifications.py) đã đăng ký vào [main.py](file:///c:/Users/DEll/OneDrive/Dokumen/code/AI%20buildathon/backend/app/main.py#L12) (tổng `60` đường dẫn OpenAPI):

| Method & Path | Mô tả | Phân quyền & Bảo mật |
| :--- | :--- | :--- |
| `GET /api/notifications` | Lấy danh sách thông báo của tài khoản đang đăng nhập, sắp xếp mới nhất trước (`created_at DESC, notification_id DESC`), hỗ trợ phân trang `page`, `page_size` (`1..100`) và lọc `unread_only`. Trả về `total`, `unread_count`, `page`, `page_size`, `total_pages`, `has_more`, `items`. | Mọi tài khoản đã xác thực (5 vai trò), luôn lọc theo `current_user.user_id`. **Từ chối `403 Forbidden`** nếu client cố truyền tham số `recipient_user_id`, `user_id` hoặc `recipient_id`. |
| `GET /api/notifications/unread-count` | Trả về `{"unread_count": int}` của người dùng đang xác thực bằng partial index unread. | Chỉ đếm theo `current_user.user_id`; từ chối `403 Forbidden` nếu truyền tham số người nhận tùy ý. |
| `PATCH /api/notifications/{notification_id}/read` | Đánh dấu 1 thông báo là đã đọc (`is_read = true`, `read_at = NOW()`), trả về bản ghi đã cập nhật và `unread_count` mới. | Trả **`404`** nếu không tồn tại; trả **`403 Forbidden`** nếu thông báo thuộc người dùng khác (**kể cả Admin**). |
| `POST /api/notifications/read-all` | Đánh dấu tất cả thông báo chưa đọc của tài khoản đang xác thực là đã đọc, trả về `{"status": "ok", "updated_count": int, "unread_count": 0}`. | Chỉ cập nhật `WHERE user_id = current_user.user_id AND is_read = FALSE/0`; không ảnh hưởng thông báo của người dùng khác. |

---

## 3. Ma trận người nhận & Bảo toàn giao dịch nghiệp vụ

Toàn bộ người nhận được truy vấn **động từ bảng `employees` và `users`** (`is_active = 1` và `employment_status = 'active'`) tại [notification_service.py](file:///c:/Users/DEll/OneDrive/Dokumen/code/AI%20buildathon/backend/app/services/notification_service.py) — **không hardcode bất kỳ `user_id` nào**:

| Kịch bản | Sự kiện kích hoạt | `event_type` | Người nhận thực tế từ DB | `link_path` | Khóa chống trùng (`dedup_key`) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **A** | Nhân viên tạo đơn nghỉ (`POST /api/leaves`) | `leave_created` | Trưởng phòng trực tiếp (`manager_id` hoặc fallback Trưởng phòng cùng phòng ban) + tất cả HR đang hoạt động (+ Executive nếu `requires_executive_approval = true`). | `/leaves?request_id={id}` | `leave_created:{request_id}:{uid}` |
| **B** | Trưởng phòng tạo đơn nghỉ (`POST /api/leaves`) | `leave_created` | Tất cả HR đang hoạt động + tất cả Executive đang hoạt động nếu đơn thuộc quy trình phê duyệt cấp cao (`requires_executive_approval = true` hoặc `manager_id` là Executive). | `/leaves?request_id={id}` | `leave_created:{request_id}:{uid}` |
| **C** | Đơn nghỉ được duyệt / từ chối (`POST /api/leaves/{id}/review`) | `leave_approved` / `leave_rejected` | Người gửi đơn + Trưởng phòng quản lý phòng ban nếu HR là người xử lý thay cho đơn của nhân viên phòng ban đó. | `/leaves?request_id={id}` | `leave_{decision}:{request_id}:{uid}` |
| **D** | Nhân viên hủy đơn (`POST /api/leaves/{id}/cancel`) | `leave_cancelled` | Trưởng phòng trực tiếp / phòng ban + tất cả HR đang hoạt động (+ Executive nếu đơn thuộc quy trình cấp cao). | `/leaves?request_id={id}` | `leave_cancelled:{request_id}:{uid}` |
| **E** | Quét phát hiện bất thường R1–R8 (`run_anomaly_scan`) | `anomaly_detected` | Nhân viên liên quan (nếu `scope_type = 'employee'`) + Trưởng phòng ban + HR đang hoạt động + **Executive khi `severity = 'high'` hoặc `rule_code = 'R5'`**. | `/anomalies/{anomaly_id}` | `anomaly_detected:{anom_dedup_key}:{uid}` |
| **F1** | Tạo tài khoản mới (`POST /api/accounts`) | `account_created` | Nhân viên có tài khoản mới (`/profile`) + Admin đang hoạt động (`/admin/accounts`) + HR đang hoạt động (`/admin/accounts`, chỉ trong phạm vi vai trò nghiệp vụ `employee`/`manager`/`hr`). | `/profile` hoặc `/admin/accounts` | `account_created:{new_user_id}:{uid}` |
| **F2** | Điều chỉnh chấm công (`PATCH /api/attendance/{id}`) & Nhập chấm công Excel (`confirm_staged_import`) | `attendance_updated` | Nhân viên bị ảnh hưởng + HR khác trong phạm vi + Trưởng phòng ban liên quan (không rò rỉ dữ liệu chấm công nghiệp vụ sang Admin kỹ thuật). | `/attendance` hoặc `/admin/import` | `attendance_updated:{record_id}:{hash}:{uid}` / `attendance_import:{batch_id}:{uid}` |

**Cô lập lỗi (Fault Isolation):** Mọi lời gọi gửi thông báo được thực thi **sau `conn.commit()`** của giao dịch nghiệp vụ chính và bọc bởi `_safe_dispatch(...)`. Nếu phát sinh lỗi gửi thông báo, hệ thống ghi log lỗi qua `logger.exception(...)` và chỉ rollback giao dịch thông báo cục bộ — **tuyệt đối không làm rollback** đơn nghỉ phép, điều chỉnh chấm công, cảnh báo hay tài khoản đã commit thành công.

---

## 4. Các file đã sửa và tạo mới

### Backend
- [backend/app/db/schema.sql](file:///c:/Users/DEll/OneDrive/Dokumen/code/AI%20buildathon/backend/app/db/schema.sql#L320-L364): Bổ sung định nghĩa bảng `notifications` và 3 index tương đồng Supabase cho SQLite.
- [backend/app/db/schema_postgres.sql](file:///c:/Users/DEll/OneDrive/Dokumen/code/AI%20buildathon/backend/app/db/schema_postgres.sql#L625-L632), [L734-L736](file:///c:/Users/DEll/OneDrive/Dokumen/code/AI%20buildathon/backend/app/db/schema_postgres.sql#L734-L736), [L966-L993](file:///c:/Users/DEll/OneDrive/Dokumen/code/AI%20buildathon/backend/app/db/schema_postgres.sql#L966-L993): Bổ sung cột `dedup_key`, index `idx_notifications_user_created`, `idx_notifications_dedup_key` và 2 RLS policy `notifications_select_own`, `notifications_update_own`.
- [backend/app/db/migrations.py](file:///c:/Users/DEll/OneDrive/Dokumen/code/AI%20buildathon/backend/app/db/migrations.py#L417-L566): Bổ sung `ensure_notifications_schema(conn)` và `migrate_notifications_sprint3()` không phá hủy.
- [backend/app/db/seed.py](file:///c:/Users/DEll/OneDrive/Dokumen/code/AI%20buildathon/backend/app/db/seed.py#L86-L90): Bổ sung `notifications` vào thứ tự reset DB kiểm thử SQLite.
- [backend/app/services/notification_service.py](file:///c:/Users/DEll/OneDrive/Dokumen/code/AI%20buildathon/backend/app/services/notification_service.py) *(tạo mới)*: Dịch vụ thông báo hoàn chỉnh, dynamic recipient resolver, chống trùng, ISO UTC timestamp, fault isolation, ma trận A–F.
- [backend/app/api/notifications.py](file:///c:/Users/DEll/OneDrive/Dokumen/code/AI%20buildathon/backend/app/api/notifications.py) *(tạo mới)*: 4 endpoint REST `/api/notifications*` kèm kiểm soát chống truyền `recipient_user_id`.
- [backend/app/main.py](file:///c:/Users/DEll/OneDrive/Dokumen/code/AI%20buildathon/backend/app/main.py#L12): Đăng ký `notifications_router`.
- [backend/app/api/operations.py](file:///c:/Users/DEll/OneDrive/Dokumen/code/AI%20buildathon/backend/app/api/operations.py): Gắn trigger post-commit cho `adjust_attendance_record`, `create_leave_request`, `cancel_leave_request`, `review_leave_request`.
- [backend/app/services/anomaly_service.py](file:///c:/Users/DEll/OneDrive/Dokumen/code/AI%20buildathon/backend/app/services/anomaly_service.py#L273-L345): Thu thập các bất thường R1–R8 mới phát hiện và gọi `notify_anomalies_detected` sau `conn.commit()`.
- [backend/app/api/admin.py](file:///c:/Users/DEll/OneDrive/Dokumen/code/AI%20buildathon/backend/app/api/admin.py#L1140-L1156): Gắn trigger `notify_account_created` sau `conn.commit()` tại `create_account`.
- [backend/app/services/import_service.py](file:///c:/Users/DEll/OneDrive/Dokumen/code/AI%20buildathon/backend/app/services/import_service.py#L1218-L1233): Gắn trigger `notify_attendance_import_completed` sau `conn.commit()` khi nhập dữ liệu chấm công.
- [backend/tests/test_sprint3_notifications.py](file:///c:/Users/DEll/OneDrive/Dokumen/code/AI%20buildathon/backend/tests/test_sprint3_notifications.py) *(tạo mới)*: 7 tổ hợp kiểm thử toàn diện cho Unit, RBAC 5 vai trò, Integration A–F, chống trùng, fault isolation và RLS/Index.

### Frontend
- [frontend/src/components/layout/NotificationBell.tsx](file:///c:/Users/DEll/OneDrive/Dokumen/code/AI%20buildathon/frontend/src/components/layout/NotificationBell.tsx) *(tạo mới)*: Biểu tượng Bell, badge đỏ unread count (`99+`), dropdown responsive (Desktop/Tablet/Mobile), tab `Tất cả` / `Chưa đọc`, nút `Đánh dấu đã đọc` từng mục, nút `Đánh dấu tất cả đã đọc`, điều hướng nội bộ an toàn, trạng thái loading/empty/error + retry, phân trang `Xem thêm thông báo`.
- [frontend/src/components/layout/AppShell.tsx](file:///c:/Users/DEll/OneDrive/Dokumen/code/AI%20buildathon/frontend/src/components/layout/AppShell.tsx#L232-L239): Thay thế liên kết chuông cứng `/anomalies` bằng `<NotificationBell />` thống nhất cho cả 5 vai trò mà không làm ảnh hưởng Sidebar hay các chức năng hiện có.
- [frontend/src/__tests__/NotificationBell.test.tsx](file:///c:/Users/DEll/OneDrive/Dokumen/code/AI%20buildathon/frontend/src/__tests__/NotificationBell.test.tsx) *(tạo mới)*: Kiểm thử badge, dropdown, đánh dấu đã đọc, đọc tất cả, điều hướng `link_path`, trạng thái lỗi/retry/rỗng, responsive và giữ nguyên Sidebar Admin.

---

## 5. Kết quả kiểm thử tự động & Regression

| Bộ kiểm thử | Kết quả | Chi tiết |
| :--- | :--- | :--- |
| **Backend Sprint 3 (`test_sprint3_notifications.py`)** | **7 / 7 PASS** | Tạo thông báo, chống trùng `dedup_key`, phân trang + sắp xếp mới nhất trước, mark-read (`200`/`403`/`404`), read-all, cách ly 5 vai trò (Admin bị chặn `403`), ma trận tích hợp A–F (nghỉ phép tạo/duyệt/từ chối/hủy, R1–R8 & R5/high cho Executive, tạo tài khoản, điều chỉnh chấm công), fault isolation không rollback nghiệp vụ, và kiểm tra DDL RLS + Index. |
| **Backend Full Regression (`pytest -q`)** | **132 / 132 PASS** | `113` nền tảng + `6` Sprint 1 RBAC (`BUG-01`/`BUG-02`) + `6` Sprint 2 Employee Form + `7` Sprint 3 Notification Center — `0` lỗi, `0` regression. |
| **Frontend Vitest (`npx vitest run`)** | **55 / 55 PASS** | `8/8` file test (`AppShell`, `LoginPage`, `Bugfixes`, `BusinessEvidence`, `RbacCompletion`, `AssistantPage`, `EmployeesPage`, `NotificationBell`). |
| **TypeScript & Production Build (`tsc -b && vite build`)** | **PASS** | Biên dịch sạch `0` lỗi (`6.82s`, `frontend/tsconfig.tsbuildinfo` sạch). |

---

## 6. Bằng chứng Live API trên Supabase PostgreSQL

Kịch bản xác minh thực tế trên FastAPI live (`http://127.0.0.1:8000`) kết nối thẳng `postgresql (supabase)` đạt **`4 / 4 PASS` (`49.96s`)**:

1. **Health & OpenAPI:**
   - `GET /api/health` -> `200 OK`, `"database": "postgresql (supabase)"`.
   - `GET /openapi.json` -> đăng ký đầy đủ 4 route `/api/notifications`, `/api/notifications/unread-count`, `/api/notifications/{notification_id}/read`, `/api/notifications/read-all` (`total_paths: 60`).
2. **PostgreSQL Dedup, Indexes & RLS trên Supabase thật:**
   - Phát thông báo từ `10` bất thường đang mở hiện hữu trên Supabase -> lần 1 tạo `37` bản ghi thông báo cho các vai trò liên quan; **lần gọi lặp lại (retry) tạo `0` bản ghi trùng** (`ON CONFLICT (dedup_key)`).
   - Xác minh trực tiếp danh mục hệ thống PostgreSQL: `relrowsecurity = true`, 2 policy `notifications_select_own` & `notifications_update_own`, 4 index (`notifications_pkey`, `idx_notifications_user_created`, `idx_notifications_user_unread`, `idx_notifications_dedup_key`).
3. **Cách ly 5 vai trò & chống vượt quyền trực tiếp trên Live API:**
   - `employee` (`nv007@company.vn`): `total = 1`, `unread_count = 1`.
   - `manager` (`manager.sales@company.vn`): `total = 3`, `unread_count = 3` (chỉ thuộc `DEPT_SALES`).
   - `hr` (`hr@company.vn`): `total = 10`, `unread_count = 10`, phân trang `page_size=5` trả `5` dòng.
   - `executive` (`director@company.vn`): `total = 2`, `unread_count = 2` (chỉ cảnh báo mức cao / `R5`).
   - `admin` (`admin@company.vn`): `total = 0`, `unread_count = 0` (không thấy cảnh báo nghiệp vụ HR/nhân viên).
   - **Tất cả 5 vai trò** nhận `403 Forbidden` khi truyền `?recipient_user_id=...` hoặc `?user_id=...`, và `404 Not Found` với ID không tồn tại.
   - **Thử gọi `PATCH /api/notifications/36/read` (thông báo của HR) bằng 4 vai trò còn lại:** `admin: 403`, `employee: 403`, `manager: 403`, `executive: 403`.

---

## 7. Bằng chứng Live Browser E2E (Desktop · Tablet · Mobile · Admin Isolation)

Xác thực trực tiếp trên `http://127.0.0.1:5173` kết nối Live FastAPI + Supabase (`BROWSER_HOST_FACTS`: `visited_origins: http://127.0.0.1:5173`, `blocked_origins: none`, **`0` console errors**, **`0` failed API requests**):

- **HR Flow:** Badge đỏ hiển thị `10` -> mở dropdown thấy danh sách thông báo R1–R8 cùng nhãn thời gian tương đối chuẩn giờ Việt Nam (`7 phút trước`) -> bấm `"Đánh dấu đã đọc"` ở mục 1 giảm badge `10 -> 9` (đổi trạng thái `Đã đọc`, giữ nguyên trang `/dashboard`) -> bấm vào mục 2 tự đóng dropdown, điều hướng tới `/anomalies/2`, mở chi tiết cảnh báo và giảm badge `9 -> 8`.
- **Manager Flow (`manager.sales@company.vn`):** Badge hiển thị đúng `3` thông báo thuộc phòng `DEPT_SALES` -> bấm `"Đánh dấu tất cả đã đọc"` -> badge biến mất (`0`), chuyển tab `"Chưa đọc"` hiển thị empty state `"Không có thông báo chưa đọc"`.
- **Admin Flow (`admin@company.vn`):** Sidebar kỹ thuật giữ nguyên 100%, Bell không có badge đỏ (`0` thông báo nghiệp vụ của nhân sự khác), mở dropdown hiển thị `"Chưa có thông báo nào"`.
- **Đo đạc Responsive:**
  - Desktop `1440×900`: Dropdown neo gọn dưới biểu tượng Bell, không che vỡ bố cục.
  - Tablet `768×1024`: `dropdown` tại `x=340.8..736.8` (`<= 768px`, `0` tràn ngang trên `/dashboard`).
  - Mobile `390×844`: `dropdown` tại `x=12..363.2` (`<= 390px`, `0` tràn ngang, tiêu đề `"Thông báo"` hiển thị đầy đủ không bị cắt).

### Ảnh chụp màn hình bằng chứng
1. **Desktop `1440×900` (HR – Badge đỏ, danh sách, thời gian `7 phút trước`, trạng thái Đã đọc / Chưa đọc):**  
   [01_hr_desktop_1440x900.png](file:///c:/Users/DEll/OneDrive/Dokumen/code/AI%20buildathon/docs/evidence/sprint3/01_hr_desktop_1440x900.png)
2. **Tablet `768×1024` (HR – Dropdown căn phải trong khung nhìn, không tràn):**  
   [02_hr_tablet_768x1024.png](file:///c:/Users/DEll/OneDrive/Dokumen/code/AI%20buildathon/docs/evidence/sprint3/02_hr_tablet_768x1024.png)
3. **Mobile `390×844` (HR – Header wrap gọn, tiêu đề `"Thông báo"` rõ nét, không tràn ngang):**  
   [03_hr_mobile_390x844.png](file:///c:/Users/DEll/OneDrive/Dokumen/code/AI%20buildathon/docs/evidence/sprint3/03_hr_mobile_390x844.png)
4. **Desktop `1440×900` (Admin Isolation – Sidebar nguyên vẹn, 0 thông báo cá nhân của vai trò khác):**  
   [04_admin_isolation_1440x900.png](file:///c:/Users/DEll/OneDrive/Dokumen/code/AI%20buildathon/docs/evidence/sprint3/04_admin_isolation_1440x900.png)

---

## 8. Lỗi / hạng mục còn tồn tại

Trong phạm vi **Sprint 3 – Notification Center**, không còn lỗi mở nào. Các ghi nhận ngoài phạm vi Sprint 3 cho các bước tiếp theo gồm:

1. **Ngoài phạm vi Sprint 3 (UX trang `/anomalies` ở độ rộng Tablet `768px`):** Khi kiểm thử E2E trên `/anomalies` ở `768×1024`, thanh bộ lọc của `AnomaliesPage` (không thuộc Sprint 3) chưa tự xuống dòng nên gây rộng ngang `847px`; tuy nhiên dropdown `NotificationBell` đã được neo cố định theo viewport (`sm:right-4`) nên bản thân Notification Center luôn nằm gọn trong màn hình.
2. **Sprint 4 tiếp theo (theo lộ trình đã thống nhất):** Hoàn thiện phần quản trị kho tài liệu RAG còn thiếu (`RagKnowledgePage` / backend RAG upload/versioning/re-index UX) và tiến hành Final QA toàn hệ thống.
3. **Hạng mục Audit P2/P3 backlog giữ nguyên từ `FINAL_GAP_AUDIT.md`:** Chuẩn hóa phần phụ còn lại ở `/api/reports/summary` (`BUG-03`), danh mục phụ trợ (`BUG-05`), tối ưu hóa hiệu năng (`OPT-01`, `OPT-02`).
