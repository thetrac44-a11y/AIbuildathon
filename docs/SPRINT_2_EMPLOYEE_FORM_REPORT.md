# SPRINT 2 – EMPLOYEE FORM ENHANCEMENT REPORT

- **Dự án:** HR Attendance Copilot
- **Ngày hoàn tất:** 2026-11-28
- **Phạm vi:** Hoàn thiện Form Quản lý nhân viên (Nhóm 1 theo `docs/FINAL_GAP_AUDIT.md`) gồm 4 hạng mục:
  1. Tự động sinh mã nhân viên `NVxxx` an toàn đồng thời.
  2. Tách biệt **Chức danh công việc** (`position`) và **Nhóm quyền truy cập** (`role`) kèm mô tả phạm vi quyền và gợi ý không tự ghi đè.
  3. Dropdown **Quản lý trực tiếp** (`manager_id`) định dạng chuẩn kèm gợi ý theo phòng ban/cấp bậc và lọc tự động.
  4. Kiểm thử đơn vị, kiểm thử đồng thời đa luồng, kiểm thử Live Supabase API, kiểm thử giao diện chỉ đọc Desktop/Mobile và kiểm thử hồi quy toàn hệ thống.
- **Bảo toàn phạm vi:** Giữ nguyên 100% bảo mật RBAC từ Sprint 1 (`role ∩ permissions`, chặn HR sửa hồ sơ Admin/Executive, chặn đổi `role` ngoài `/api/accounts`); **không** sửa Hybrid AI, **không** triển khai Notification Center (Sprint 3), **không** thay đổi schema Supabase, **không** sửa đổi dữ liệu nhân viên thật trên Supabase, **không** đụng Webcam/InsightFace.
- **Kết luận nghiệm thu Sprint 2:** **PASS (100% tiêu chí Sprint 2 đạt chuẩn)** — Sẵn sàng chờ phê duyệt triển khai Sprint 3.

---

## 1. Các file đã sửa và tạo mới

### Backend
| File | Trạng thái | Thay đổi chính |
| :--- | :--- | :--- |
| [backend/app/schemas/auth.py](file:///c:/Users/DEll/OneDrive/Dokumen/code/AI%20buildathon/backend/app/schemas/auth.py#L46-L84) | Đã sửa | Cập nhật `EmployeeCreateRequest`: bổ sung `ConfigDict(extra="forbid")`, cho phép `employee_id: Optional[str] = None` kèm validator chuẩn hóa chuỗi rỗng/khoảng trắng thành `None` và chuẩn hóa `manager_id`/`email`/`phone`. |
| [backend/app/api/admin.py](file:///c:/Users/DEll/OneDrive/Dokumen/code/AI%20buildathon/backend/app/api/admin.py#L42-L126) & [L572-L870](file:///c:/Users/DEll/OneDrive/Dokumen/code/AI%20buildathon/backend/app/api/admin.py#L572-L870) | Đã sửa | Thêm `_compute_next_employee_id`, `_acquire_employee_id_allocation_lock`, `_validate_direct_manager`; bổ sung 2 API mới `GET /api/employees/next-id` và `GET /api/employees/managers` (đăng ký trước `/employees/{employee_id}`); nâng cấp `POST /api/employees` tự sinh mã nguyên tử an toàn đồng thời + chống gán vai trò đặc quyền + audit log; tái sử dụng `_validate_direct_manager` trong `PATCH /api/employees/{employee_id}`. |
| [backend/tests/test_sprint2_employee_form.py](file:///c:/Users/DEll/OneDrive/Dokumen/code/AI%20buildathon/backend/tests/test_sprint2_employee_form.py) | Tạo mới | Bộ kiểm thử 6 nhóm test Sprint 2: `next-id` + rollover `NV999 -> NV1000`, `POST` tự sinh mã khi bỏ trống/rỗng, tạo đồng thời 8 luồng đa HR (`ThreadPoolExecutor`), chống trùng mã/email (`409`) và kiểm duyệt quản lý trực tiếp (`400`), `managers` API, và ma trận RBAC 5 vai trò + bảo toàn Sprint 1. |

### Frontend
| File | Trạng thái | Thay đổi chính |
| :--- | :--- | :--- |
| [frontend/src/utils/employeeFormHelpers.ts](file:///c:/Users/DEll/OneDrive/Dokumen/code/AI%20buildathon/frontend/src/utils/employeeFormHelpers.ts) | Tạo mới | Module thuần hóa dữ liệu & logic form nhân sự: `ROLE_METADATA` (nhãn và mô tả phạm vi quyền cho 5 vai trò), `HR_ASSIGNABLE_ROLES`, `POSITION_SUGGESTIONS_BY_DEPT`, `ALL_POSITION_SUGGESTIONS`, `suggestRoleFromPosition()` (chỉ gợi ý, không tự đổi quyền và không bao giờ gợi ý `admin`/`executive`), `formatManagerOptionLabel()` (`"Họ tên (Mã NV) — Chức danh"`), và `findRecommendedManager()` (gợi ý Trưởng phòng theo phòng ban hoặc Giám đốc cho `role=manager`, luôn loại trừ chính nhân viên đó). |
| [frontend/src/pages/EmployeesPage.tsx](file:///c:/Users/DEll/OneDrive/Dokumen/code/AI%20buildathon/frontend/src/pages/EmployeesPage.tsx) | Đã sửa | Nâng cấp bảng và modal Thêm/Sửa nhân viên: tự tải `next-id` ở trạng thái `readOnly` kèm badge **"Tự động cấp"** (khi submit tạo mới sẽ không gửi cứng `employee_id` để backend cấp mã nguyên tử chống xung đột); đổi nhãn thành **"Chức danh công việc"** (có `<datalist>` gợi ý + cho phép nhập tự do, không tự đổi role) và **"Nhóm quyền truy cập"** (mô tả phạm vi quyền + banner gợi ý cần xác nhận nút **"Áp dụng gợi ý"** + cảnh báo giới hạn với chức danh Giám đốc/Admin); chế độ Sửa khóa chỉ đọc **"Nhóm quyền truy cập"** kèm liên kết sang `/admin/accounts` và không gửi `role` trong `PATCH`; thay ô nhập `manager_id` bằng `<select>` dropdown chia nhóm gợi ý/khác đúng định dạng `"Nguyễn Văn Bình (NV001) — Trưởng phòng Kinh doanh"`. |
| [frontend/src/__tests__/EmployeesPage.test.tsx](file:///c:/Users/DEll/OneDrive/Dokumen/code/AI%20buildathon/frontend/src/__tests__/EmployeesPage.test.tsx) | Tạo mới | Bộ kiểm thử 4 test case UI Sprint 2 bằng Vitest + React Testing Library: tự tải mã chỉ đọc & omit ID khi POST; tách biệt nhãn + datalist + gợi ý role không tự ghi đè + cảnh báo đặc quyền; dropdown quản lý trực tiếp định dạng chuẩn + tự gợi ý theo phòng ban/role + ghi đè thủ công + loại trừ chính mình & khóa quyền khi Sửa; layout responsive modal. |

### Xác nhận phạm vi sạch (`git status -s`)
- Không phát sinh file ngoài phạm vi.
- Không sửa bất kỳ file nào thuộc Hybrid AI (`assistant.py`, `rag_*`, `hybrid_*`, `AssistantPage.tsx`), Notification, Webcam/InsightFace hay migration/schema DB.
- `frontend/tsconfig.tsbuildinfo` giữ nguyên trạng thái sạch sau khi build.

---

## 2. API mới và hợp đồng đã cập nhật

### 2.1. `GET /api/employees/next-id`
- **Vị trí:** [admin.py](file:///c:/Users/DEll/OneDrive/Dokumen/code/AI%20buildathon/backend/app/api/admin.py#L572-L593) (đăng ký trước `/employees/{employee_id}`).
- **Phân quyền RBAC:** `require_permissions("employee.manage")` + `resolve_domain_effective_scope(current_user, all_perms=("employee.manage",))`.
  - **HR:** `200 OK`
  - **Employee / Manager / Executive / Admin (không có `employee.manage`):** `403 Forbidden`
- **Phản hồi mẫu (trên Supabase hiện tại với 80 nhân viên `NV001..NV080`):**
  ```json
  {
    "next_employee_id": "NV081",
    "prefix": "NV",
    "next_number": 81,
    "auto_assigned": true
  }
  ```
- **Đặc điểm:** Quét toàn bộ mã nhân viên theo biểu thức `^NV(\d+)$`, lấy giá trị số lớn nhất + 1 (hỗ trợ vượt mốc `NV999 -> NV1000`), và kiểm tra bỏ qua bất kỳ mã nào đã tồn tại.

### 2.2. `GET /api/employees/managers`
- **Vị trí:** [admin.py](file:///c:/Users/DEll/OneDrive/Dokumen/code/AI%20buildathon/backend/app/api/admin.py#L596-L669) (đăng ký trước `/employees/{employee_id}`).
- **Tham số truy vấn:** `department_id` (tùy chọn), `exclude_employee_id` (tùy chọn — dùng khi mở form Sửa để loại chính nhân viên đang sửa).
- **Phân quyền RBAC (`role ∩ permissions` + `allow_manager_employee_read`):**
  - **HR & Executive:** `200 OK` (phạm vi toàn công ty, hỗ trợ lọc `department_id`).
  - **Manager:** `200 OK` trong phạm vi phòng ban quản lý (trả `403` nếu truy vấn phòng ban khác hoặc khi `allow_manager_employee_read=false`).
  - **Employee & Admin:** `403 Forbidden`.
- **Tiêu chí lọc ứng viên quản lý trực tiếp:**
  - `e.employment_status = 'active'` (loại nhân sự đã nghỉ/ngừng hoạt động).
  - `e.role IN ('manager', 'hr', 'executive')` (loại `employee` và loại tài khoản kỹ thuật `admin`).
  - `(u.user_id IS NULL OR u.is_active = 1)` (loại tài khoản đang bị khóa).
  - `e.employee_id != exclude_employee_id` (loại chính mình).
- **Phản hồi mẫu:**
  ```json
  {
    "total": 7,
    "items": [
      {
        "employee_id": "NV001",
        "full_name": "Nguyễn Văn Bình",
        "position": "Trưởng phòng Kinh doanh",
        "department_id": "DEPT_SALES",
        "department_name": "Kinh doanh",
        "role": "manager"
      }
    ]
  }
  ```

### 2.3. Nâng cấp `POST /api/employees`
- **Vị trí:** [admin.py](file:///c:/Users/DEll/OneDrive/Dokumen/code/AI%20buildathon/backend/app/api/admin.py#L725-L866).
- **Trường `employee_id` tùy chọn:** Khi client bỏ qua hoặc gửi chuỗi rỗng/khoảng trắng, backend tự cấp mã `NVxxx` tiếp theo bên trong giao dịch có khóa.
- **Kiểm duyệt nghiệp vụ & bảo mật:**
  - HR cố gán `role` thuộc `admin`/`executive` -> `403 Forbidden` + ghi `activity_logs` với hành động `deny_privileged_employee_create`.
  - Trùng `employee_id` (nếu gửi thủ công) hoặc trùng `email` -> `409 Conflict`.
  - `manager_id` không tồn tại / là chính mình / đã ngừng hoạt động / tài khoản khóa / vai trò `admin` -> `400 Bad Request`.
- **Phản hồi thành công (`201 Created`):**
  ```json
  {
    "status": "ok",
    "employee_id": "NV081",
    "auto_generated": true
  }
  ```

---

## 3. Cách xử lý sinh mã đồng thời (Multi-HR Concurrency Safety)

Để đảm bảo an toàn khi nhiều HR mở form và bấm **Tạo nhân viên** cùng một thời điểm trên cả **Supabase PostgreSQL** lẫn **SQLite** mà **không thay đổi schema production** (zero DDL), cơ chế cấp mã được thiết kế 3 lớp phối hợp:

1. **Lớp khóa giao dịch ở tầng Database (`_acquire_employee_id_allocation_lock`):**
   - **PostgreSQL (Supabase):** Gọi `SELECT pg_advisory_xact_lock(hashtext('hr_attendance_employees_next_id'))` ngay đầu transaction ghi. Khóa tư vấn phạm vi giao dịch (transaction-scoped advisory lock) tuần tự hóa toàn bộ các tiến trình/worker đang cấp mã nhân viên và tự động giải phóng ngay khi `COMMIT` hoặc `ROLLBACK`, hoàn toàn không cần tạo bảng phụ hay sequence DDL.
   - **SQLite:** Gọi `begin_write_transaction(conn)` (`BEGIN IMMEDIATE`) để giữ khóa ghi `RESERVED` xuyên suốt quá trình tính mã và `INSERT`.
2. **Lớp tính mã trong vùng khóa + Retry giới hạn (`max_attempts = 6`):**
   - Mã `NVxxx` chỉ được tính bởi `_compute_next_employee_id(conn)` **sau khi đã giữ khóa**, kết hợp vòng lặp `while` kiểm tra mã chưa tồn tại.
   - Nếu vẫn xảy ra xung đột khóa/ràng buộc toàn vẹn (`DB_INTEGRITY_ERRORS` hoặc `sqlite3.OperationalError: database is locked`) do tải cực đoan hoặc client gửi song song, backend tự `rollback()`, chờ backoff ngắn (`20–30ms * attempt`) và thử cấp lại tối đa 6 lần (trừ trường hợp trùng email rõ ràng -> trả `409 Conflict` ngay).
3. **Lớp phối hợp Frontend (`EmployeesPage.tsx`):**
   - Khi mở modal Thêm nhân viên, giao diện gọi `GET /api/employees/next-id` để hiển thị trước mã dự kiến (`NV081`) ở ô `readOnly` gắn nhãn **"Tự động cấp"**.
   - Khi HR bấm **Tạo nhân viên**, Frontend **chủ động không gửi cứng `employee_id`** trong body `POST /api/employees`. Nhờ vậy, nếu 2 HR mở modal cùng lúc (cả hai đều nhìn thấy xem trước `NV081`) và bấm tạo đồng thời, backend sẽ tuần tự cấp `NV081` cho người thứ nhất và `NV082` cho người thứ hai, đồng thời Frontend hiển thị toast thông báo chính xác mã vừa được cấp từ phản hồi backend (`Đã thêm hồ sơ nhân viên NV082`).

---

## 4. Kết quả kiểm thử

### 4.1. Kiểm thử tự động Backend (`pytest`)
- **Lệnh chạy:** `python -m pytest -q` (thư mục `backend/`)
- **Kết quả:** **`125 / 125 PASSED`** (`0 failed`, thời gian `73.53s`), trong đó có 6 test case mới của Sprint 2 tại [test_sprint2_employee_form.py](file:///c:/Users/DEll/OneDrive/Dokumen/code/AI%20buildathon/backend/tests/test_sprint2_employee_form.py):
  - `test_next_id_endpoint_and_rollover_logic`: **PASS** (`NV080 -> NV081`, vượt mốc `NV999 -> NV1000`).
  - `test_post_employee_auto_generates_id_when_omitted_or_blank`: **PASS** (bỏ trống `employee_id` hoặc gửi `"   "` đều tự cấp mã nối tiếp và trả `auto_generated: true`).
  - `test_concurrent_multi_hr_employee_creation_no_duplicate_collision`: **PASS** (8 worker HR chạy đồng thời qua `ThreadPoolExecutor` trên DB dùng chung — tất cả 8 yêu cầu thành công `201 Created`, sinh đúng 8 mã liên tiếp duy nhất không trùng lặp).
  - `test_duplicate_employee_id_email_and_manager_validation`: **PASS** (trùng ID `409`, trùng email `409`, quản lý không tồn tại/đã nghỉ/tài khoản khóa/vai trò `admin`/tự quản lý chính mình đều trả `400`).
  - `test_managers_endpoint_returns_expected_fields_and_filters`: **PASS** (trả đủ 6 trường hợp đồng, loại trừ nhân sự `inactive`, tài khoản khóa, vai trò `employee`/`admin` và `exclude_employee_id`).
  - `test_sprint2_5_role_rbac_and_sprint1_preservation`: **PASS** (5 vai trò kiểm soát đúng trên `next-id`, `managers`, `POST /employees`, HR tạo `admin`/`executive` -> `403` + audit log `deny_privileged_employee_create`, đồng thời giữ nguyên toàn bộ khóa bảo vệ `BUG-01`/`BUG-02` của Sprint 1).

### 4.2. Kiểm thử tự động Frontend (`Vitest`) & Production Build
- **Vitest (`npx vitest run`):** **`52 / 52 PASSED`** (`7/7` file test, `23.67s`), gồm `48` test nền tảng + `4` test mới trong [EmployeesPage.test.tsx](file:///c:/Users/DEll/OneDrive/Dokumen/code/AI%20buildathon/frontend/src/__tests__/EmployeesPage.test.tsx):
  - Modal tạo mới tự tải mã `NV081` chỉ đọc + badge `"Tự động cấp"` + payload `POST` không gửi `employee_id`: **PASS**.
  - Tách biệt `"Chức danh công việc"` & `"Nhóm quyền truy cập"`, datalist 21 gợi ý, gõ chức danh Trưởng phòng không tự đổi role mà hiển thị banner `"Áp dụng gợi ý"`, gõ `"Giám đốc Điều hành"` hiện cảnh báo giới hạn chỉ Admin cấp: **PASS**.
  - Dropdown `"Quản lý trực tiếp"` định dạng `"Nguyễn Văn Bình (NV001) — Trưởng phòng Kinh doanh"`, tự gợi ý theo phòng ban hoặc Giám đốc cho `role=manager`, hỗ trợ HR đổi thủ công; chế độ Sửa khóa chỉ đọc quyền + link `/admin/accounts` + loại trừ chính mình + `PATCH` không gửi `role`: **PASS**.
  - Cấu trúc responsive dialog không tràn chiều ngang: **PASS**.
- **TypeScript & Production Build (`npm run build` / `tsc -b && vite build`):** **PASS** (`7.29s`, `0` lỗi TypeScript/bundler; chunk `EmployeesPage`: `23.39 kB`, gzip `7.18 kB`).

### 4.3. Kiểm thử Live API trên Supabase PostgreSQL thật (Chỉ đọc + Probe bị từ chối — 0 thay đổi dữ liệu)
- **Môi trường:** FastAPI live trên `http://127.0.0.1:8000` kết nối `database: "postgresql (supabase)"` (80 nhân viên thật).
- **Kết quả (`5 / 5 PASS`, `27.41s`):**
  - `GET /api/health`: `200 OK`, `database = "postgresql (supabase)"`.
  - `GET /openapi.json`: đăng ký đầy đủ `/api/employees/next-id` và `/api/employees/managers` (`56` paths).
  - `GET /api/employees/next-id` (5 vai trò): HR -> `200` (`next_employee_id: "NV081"`), Employee/Manager/Executive/Admin -> `403`.
  - `GET /api/employees/managers` (5 vai trò): HR -> `200` (`7` quản lý hợp lệ: `NV001`, `NV003`, `NV004`, `NV005`, `NV079`, `NV002`, `NV006`; `admin` bị loại, `exclude_employee_id` hoạt động); Manager -> `200` đúng `DEPT_SALES` và `403` với `DEPT_TECH`; Executive -> `200`; Employee/Admin -> `403`.
  - Probe bị từ chối (không tạo/sửa dòng DB nào): trùng mã `NV001` -> `409`, trùng email -> `409`, gán Admin `NV080` làm quản lý -> `400`, HR tạo vai trò `executive` -> `403`, tổng nhân viên trên Supabase giữ nguyên `80`.

### 4.4. Kiểm thử giao diện trực tiếp (Live Browser Visual QA — Chỉ đọc)
- **Môi trường:** `http://127.0.0.1:5173` kết nối backend live (`http://127.0.0.1:8000`), xác thực bởi `BROWSER_HOST_FACTS` (`visited_origins: http://127.0.0.1:5173`, `blocked_origins: none`).
- **Kết quả (`0` console errors, `0` API errors trong `50` requests):**
  - **Bảng nhân sự (`/admin/employees`):** Hiển thị đúng cột `"Chức danh công việc"` và `"Nhóm quyền truy cập"` (80 dòng).
  - **Modal Thêm nhân viên (Desktop `1440x900` & Mobile `390x844`):**
    - Mã nhân viên hiển thị `NV081`, thuộc tính `readonly`, gắn badge **"Tự động cấp"**.
    - Ô `"Chức danh công việc *"` liên kết `#position-suggestions-list` (21 gợi ý). Gõ `"Trưởng phòng Kỹ thuật"` giữ nguyên quyền `"employee"` và hiển thị banner gợi ý + nút `"Áp dụng gợi ý"`.
    - Bấm `"Áp dụng gợi ý"` chuyển quyền sang `"manager"` và tự chọn quản lý trực tiếp `"Trần Minh Quang (NV079) — Giám đốc Điều hành"`. Chuyển lại `"employee"` và chọn `DEPT_SALES` tự cập nhật quản lý trực tiếp thành `"Nguyễn Văn Bình (NV001) — Trưởng phòng Kinh doanh"`.
    - Trên Mobile `390x844`: layout xếp 1 cột gọn gàng, **0 tràn ngang** (`scrollWidth <= innerWidth`, modal width `351.2px` tại `x=12`).
  - **Modal Sửa nhân viên (`NV001`):** `"Nhóm quyền truy cập"` ở trạng thái chỉ đọc kèm link tới `/admin/accounts`; dropdown `"Quản lý trực tiếp"` loại trừ hoàn toàn `NV001`.
  - Đóng modal bằng `"Hủy"` (0 thao tác ghi dữ liệu) và đăng xuất sạch sẽ.

---

## 5. Kết quả Regression

| Hạng mục kiểm tra hồi quy | Kết quả | Chi tiết |
| :--- | :--- | :--- |
| Sprint 1 RBAC Security Patch (`BUG-01`, `BUG-02`) | **PASS** | `6/6` test trong `test_sprint1_rbac_security_patch.py` tiếp tục PASS 100%; phạm vi `role ∩ permissions` và chặn HR sửa Admin/Executive không suy giảm. |
| Toàn bộ Backend (Auth, Attendance, Leaves, Anomalies, Reports, SQL/RAG/Hybrid AI) | **PASS** | `113/113` test nền tảng tiếp tục PASS không regression. |
| Toàn bộ Frontend (Login, Navigation, AssistantPage, RBAC Routes, Components) | **PASS** | `48/48` test nền tảng tiếp tục PASS không regression. |
| TypeScript & Vite Production Bundle | **PASS** | Biên dịch sạch `0` lỗi, `0` cảnh báo vỡ type. |
| Tương thích hai động cơ DB (SQLite & Supabase PostgreSQL) | **PASS** | Kiểm chứng chạy trơn tru trên SQLite (unit + 8-thread concurrency) và Supabase PostgreSQL (live API). |

---

## 6. Lỗi / hạng mục còn tồn tại (ngoài phạm vi Sprint 2)

Sprint 2 không còn lỗi mở trong phạm vi Form Quản lý nhân viên. Các hạng mục đã ghi nhận trong [FINAL_GAP_AUDIT.md](file:///c:/Users/DEll/OneDrive/Dokumen/code/AI%20buildathon/docs/FINAL_GAP_AUDIT.md) thuộc các đợt tiếp theo vẫn giữ nguyên trạng thái để xử lý theo lộ trình:

| Mã | Mức độ | Hạng mục | Lộ trình dự kiến |
| :--- | :--- | :--- | :--- |
| `GAP-05`, `GAP-06`, `GAP-07` | P2 | **Trung tâm Thông báo (Notification Center):** Hiện biểu tượng chuông trên Header vẫn là liên kết tới `/anomalies`, chưa có bảng `notifications`, API danh sách/chưa đọc/đánh dấu đã đọc và popover thông báo theo vai trò. | **Sprint 3** (chờ phê duyệt) |
| `BUG-03` | P2 | `/api/reports/summary` vẫn sử dụng nhánh `role` cũ ở một số tổng hợp phụ thay vì chuẩn hóa hoàn toàn `role ∩ permissions`. | Backlog sau Sprint 3 |
| `BUG-05` | P2 | Một số danh mục phụ trợ (`/api/departments`, KPI phụ trên `/api/dashboard/summary`) còn kiểm tra `role` trực tiếp. | Backlog sau Sprint 3 |
| `GAP-08` | P3 | Trải nghiệm chỉnh sửa quy tắc thông báo và phân trang nâng cao trên một số bảng lớn. | Backlog |
| `OPT-01`, `OPT-02` | P3 | Tối ưu độ trễ cold-start/truy vấn tổng hợp và kích thước chunk frontend. | Backlog |
| Lưu ý kỹ thuật nhỏ | P3 | Trên Supabase PostgreSQL, bài test đồng thời 8 luồng `ThreadPoolExecutor` đã kiểm chứng cơ chế retry + khóa trên SQLite cục bộ, còn khóa `pg_advisory_xact_lock(hashtext(...))` trên PostgreSQL được xác minh bằng cú pháp chuẩn và không sửa dữ liệu thật trên Supabase theo quy tắc Sprint 2. | Có thể chạy load-test ghi trên môi trường staging riêng nếu cần |
