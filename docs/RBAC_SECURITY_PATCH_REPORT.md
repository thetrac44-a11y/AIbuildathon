# BÁO CÁO TRIỂN KHAI SPRINT 1 – RBAC SECURITY PATCH (BUG-01 & BUG-02)

- **Dự án:** HR Attendance Copilot
- **Ngày hoàn thành:** 2026-11-28
- **Trạng thái Sprint 1:** **PASS — HOÀN TẤT VÁ 2 LỖI BẢO MẬT P1 (119/119 Pytest · 48/48 Vitest · Production Build PASS · 6/6 Live Supabase API Checks PASS)**
- **Phạm vi tuân thủ:** Chỉ vá `BUG-01` và `BUG-02` ở tầng Backend + bổ sung kiểm thử tự động & live. **Không** thay đổi thiết kế RBAC 5 vai trò, **không** thay đổi schema/dữ liệu nhân sự Supabase, **không** chạm tới `EmployeesPage.tsx`, Hybrid AI, Notification, hay Webcam/InsightFace.

---

## 1. Nguyên nhân gốc của BUG-01 và BUG-02

### 1.1. Nguyên nhân gốc của `BUG-01` (Thiếu thu hẹp phạm vi dữ liệu động theo `role ∩ permissions`)
1. `GET /api/employees/{employee_id}` tại `backend/app/api/admin.py` trước đây chỉ dùng `Depends(get_current_user)` và `assert_employee_access()` (xét thuần `user.role`), **không** gọi `require_permissions(...)` và **không** kiểm tra cờ `settings.allow_manager_employee_read`. Do đó:
   - Nếu Admin thu hồi `employee.read.department` hoặc `employee.read.all` (hoặc tắt `ALLOW_MANAGER_EMPLOYEE_READ=false`), Manager/HR/Executive vẫn đọc được chi tiết từng nhân viên qua `/api/employees/{id}`.
   - Nếu Admin thu hồi toàn bộ quyền (`[]`) của người dùng, họ vẫn gọi được `/api/employees/{self}`.
2. Các endpoint `GET /api/attendance`, `GET /api/attendance/{record_id}`, `GET /api/leaves`, `GET /api/leaves/{request_id}`, `GET /api/anomalies` trước đây gọi `build_scope_filter()`, `assert_department_access()`, `assert_employee_access()` — các hàm này chỉ nhìn vào `user.role` mà bỏ qua tập quyền thực tế trong `user.permissions`. Do đó khi Admin dùng ma trận `/admin/rbac` thu hẹp `hr`/`executive` từ `*.read.all` xuống `*.read.department` hoặc `*.read.self`, hoặc thu hẹp `manager` từ `*.read.department` xuống `*.read.self`, SQL `WHERE` vẫn sinh `1 = 1` (toàn công ty) hoặc theo phòng ban cũ thay vì thu hẹp tương ứng.
3. Tại `GET /api/employees`, khi `hr`/`executive` bị thu hẹp xuống `employee.read.department` và gửi tham số `?department_id=<phòng khác>`, `assert_department_access()` không trả `403` mà âm thầm rơi về phòng mình.

### 1.2. Nguyên nhân gốc của `BUG-02` (HR có thể PATCH hồ sơ Admin/Executive & thay đổi role ngoài luồng tài khoản)
1. Tại `PATCH /api/employees/{employee_id}` (`backend/app/api/admin.py`):
   - Điều kiện bảo vệ cũ chỉ chặn HR khi payload chứa `"role"` hoặc `"employment_status"` (`if before_dict["role"] in PRIVILEGED_SYSTEM_ROLES and ("role" in updates or "employment_status" in updates)`). Do đó HR vẫn có thể gửi HTTP `PATCH /api/employees/NV080` hoặc `/NV079` để sửa `full_name`, `department_id`, `position`, `email`, `phone`, `annual_leave_balance`, `manager_id` dù UI đã khóa bằng badge `"Được bảo vệ"`.
   - Nhánh kiểm tra rỗng `if not updates: return` đặt **trước** kiểm tra bảo vệ vai trò đặc quyền, nên `PATCH /api/employees/NV080` với body `{}` trả `200 OK` thay vì `403`.
2. Schema `EmployeeUpdateRequest` tại `backend/app/schemas/auth.py` chưa đặt `ConfigDict(extra="forbid")` và endpoint `PATCH /api/employees/{employee_id}` trước đây vẫn cho phép đổi `role` trong nhóm nghiệp vụ ngay tại luồng sửa hồ sơ nhân viên thay vì buộc đi qua luồng Quản trị tài khoản (`/api/accounts/{user_id}`).
3. Các hành vi cố tình sửa hồ sơ Admin/Executive hoặc đổi `role` bị từ chối chưa được ghi nhận vào bảng kiểm toán `activity_logs`.

---

## 2. Danh sách file đã sửa

| STT | Tệp tin | Vai trò thay đổi |
| :-: | --- | --- |
| 1 | `backend/app/core/security.py` | Bổ sung bộ helper phạm vi hiệu lực chuẩn `role ∩ permissions`: `resolve_domain_effective_scope()`, `build_effective_scope_filter()`, `resolve_scoped_department_filter()`, `assert_scoped_record_access()`. |
| 2 | `backend/app/schemas/auth.py` | Bổ sung `model_config = ConfigDict(extra="forbid")` vào `EmployeeUpdateRequest` để chặn mọi trường lạ/tiêm tham số. |
| 3 | `backend/app/api/admin.py` | Vá `BUG-01` trên `GET /api/employees` và `GET /api/employees/{employee_id}` (kiểm tra permission, `allow_manager_employee_read`, `role ∩ permissions`, chống existence oracle); vá `BUG-02` trên `PATCH /api/employees/{employee_id}` (chặn tuyệt đối HR sửa hồ sơ Admin/Executive, chặn đổi `role` ngoài luồng `/api/accounts`, ghi audit log cho hành vi bị từ chối). |
| 4 | `backend/app/api/operations.py` | Vá `BUG-01` trên `GET /api/attendance`, `GET /api/attendance/{record_id}`, `GET /api/leaves`, `GET /api/leaves/{request_id}` dùng phạm vi hiệu lực `role ∩ permissions` thống nhất cho cả SQL `WHERE`, lọc `department_id`, `search` và truy cập bản ghi đơn lẻ. |
| 5 | `backend/app/api/anomalies.py` | Vá `BUG-01` trên `GET /api/anomalies` và `GET /api/anomalies/{anomaly_id}` dùng `resolve_domain_effective_scope()` + `enforce_employee_scope_type=True` (khóa chặt `scope_type = 'employee'` khi thu hẹp về `self`). |
| 6 | `backend/tests/test_sprint1_rbac_security_patch.py` | Bổ sung 6 bộ kiểm thử tích hợp chuyên sâu cho toàn bộ kịch bản bắt buộc của `BUG-01` và `BUG-02`. |

> **Xác nhận bảo toàn phạm vi:** `git status` xác nhận **0** chỉnh sửa ở `frontend/src/`, **0** chỉnh sửa ở Hybrid AI (`ai_*.py`, `rag_*.py`, `sql_guard.py`, `assistant.py`), **0** chỉnh sửa ở Notification, **0** chỉnh sửa ở Webcam/InsightFace, và **0** thay đổi schema database.

---

## 3. Cách xử lý chi tiết từng lỗi

### 3.1. Xử lý `BUG-01` – Phạm vi hiệu lực `role ∩ permissions`
- Định nghĩa trần phạm vi theo vai trò (`_ROLE_MAX_DATA_SCOPE`: `employee → self`, `manager → department`, `hr → all`, `executive → all`, `admin → none`) và ánh xạ mức quyền thực tế từ DB (`*.read.all` / `*.manage` → `all`, `*.read.department` → `department`, `*.read.self` → `self`, không có → `none`).
- Hàm `resolve_domain_effective_scope()` luôn lấy **giao nhỏ hơn (`min`) giữa trần vai trò và quyền DB**:
  - Người dùng không bao giờ được nâng phạm vi vượt trần vai trò (kể cả khi gán nhầm quyền rộng hơn trong DB).
  - Khi Admin thu hẹp hoặc thu hồi quyền trong DB, phạm vi SQL `WHERE` và kiểm tra tham số `department_id` / bản ghi đơn lẻ lập tức co lại theo đúng quyền mới trên JWT đang hoạt động.
- Riêng `GET /api/employees/{employee_id}`:
  - Gắn `require_permissions("profile.read.self", "employee.read.department", "employee.read.all", "employee.manage")`.
  - Truy vấn chính mình (`employee_id == current_user.employee_id`) được phép khi còn quyền đọc tối thiểu (`profile.read.self` hoặc quyền đọc nhân sự); nếu bị gỡ toàn bộ quyền `[]` sẽ bị chặn `403`.
  - Truy vấn nhân viên khác kiểm tra `allow_manager_employee_read` với Manager, kiểm tra `effective_scope` (`none`/`self` bị chặn `403` **trước** khi truy vấn DB để chống existence oracle), và hậu kiểm `assert_scoped_record_access()` theo `department_id`.

### 3.2. Xử lý `BUG-02` – Bảo vệ tuyệt đối hồ sơ Admin/Executive & chặn đổi `role` ngoài luồng tài khoản
- Tại `PATCH /api/employees/{employee_id}`:
  1. Khóa dòng nhân sự mục tiêu trong transaction (`BEGIN IMMEDIATE` / `FOR UPDATE`) trước mọi nhánh xử lý (kể cả body rỗng `{}`).
  2. Nếu `before_dict["role"] in PRIVILEGED_SYSTEM_ROLES` (`admin` hoặc `executive`) và người gọi không có `role.manage`: `rollback()` ngay, ghi bản ghi kiểm toán `action = "deny_privileged_employee_update"` (kèm `actor_user_id`, `target_role`, `attempted_fields`) vào `activity_logs` rồi `commit()`, sau đó trả **`403 Forbidden`**.
  3. Nếu payload có `"role"`:
     - Trường hợp `requested_role != before_dict["role"]`: `rollback()`, ghi `action = "deny_employee_role_change"` vào `activity_logs`, `commit()`, trả **`403 Forbidden`** (yêu cầu đổi vai trò qua luồng Quản trị tài khoản `/api/accounts/{user_id}`).
     - Trường hợp `requested_role == before_dict["role"]` (no-op từ form sửa hiện tại của `EmployeesPage.tsx`): loại bỏ trường `"role"` khỏi `updates` để không động vào cột `role`, bảo toàn 100% tương thích giao diện mà không cần sửa Frontend.
  4. `EmployeeUpdateRequest` bật `ConfigDict(extra="forbid")` → mọi payload tiêm trường lạ (`permissions`, `user_role`, `is_active`...) bị Pydantic từ chối **`422 Unprocessable Entity`**.

---

## 4. Kết quả kiểm thử trước và sau khi sửa

| Hạng mục kiểm thử | Trước Sprint 1 | Sau Sprint 1 | Chi tiết |
| --- | :---: | :---: | --- |
| **Backend Pytest toàn dự án** (`python -m pytest -v`) | `113 / 113 PASS` (`69.49s`) | **`119 / 119 PASS`** (`53.60s`) | Giữ nguyên 100% 113 test cũ + **6/6 test mới** trong `test_sprint1_rbac_security_patch.py` đều PASS. |
| **Frontend Vitest** (`npx vitest run --pool=forks ...`) | `48 / 48 PASS` (`21.29s`) | **`48 / 48 PASS`** (`20.93s`) | 6/6 test files PASS (0 regression). |
| **TypeScript & Production Build** (`npm run build`) | `PASS` (`8.14s`) | **`PASS`** (`6.99s`) | 0 lỗi TypeScript (`tsc -b`) & 0 lỗi Vite build. |
| **Live API trên Backend đã vá (Supabase PostgreSQL)** | `BUG-01` & `BUG-02` còn lỗ hổng | **`6 / 6 nhóm PASS`** (`42.94s`) | Kiểm thử trực tiếp 5 vai trò trên Supabase thật, 0 thay đổi dữ liệu nhân sự. |

### Chi tiết 6 nhóm test mới trong `backend/tests/test_sprint1_rbac_security_patch.py` (6/6 PASS)
1. `test_bug01_employee_profile_access_and_revocation`: Employee đọc `NV007` (`200`), đọc `NV015` & `NV999` (`403` chống oracle), bị gán nhầm `employee.read.all` vẫn bị trần `self` chặn `403`, bị thu hồi `[]` bị chặn `403` toàn bộ 4 API.
2. `test_bug01_manager_employee_detail_enforces_permission_and_flag`: Manager đọc `NV007` (`200`), đọc `NV023` phòng khác (`403`), tắt `allow_manager_employee_read=False` chặn `NV007` (`403`) nhưng vẫn đọc được chính mình `NV001` (`200`), gỡ `employee.read.department` chặn `NV007` & `/employees` (`403`).
3. `test_bug01_dynamic_scope_narrowing_for_hr_executive_and_manager`: Kiểm chứng thu hẹp quyền động trên cả 4 API (`employees`, `attendance`, `leaves`, `anomalies` + `/{id}` detail + lọc `?department_id=`): HR `all → department → self`; Executive `all → department`; Manager `department → self` (chặn cả cảnh báo R5 cấp phòng).
4. `test_bug01_admin_default_hr_write_and_misconfig_blocked`: Admin đọc được chính mình `NV080` (`200`), mặc định bị chặn `403` toàn bộ đọc/ghi nghiệp vụ HR, và kể cả khi gán nhầm `*.read.all` vẫn bị trần `admin → none` chặn `403`.
5. `test_bug02_hr_blocked_from_patching_admin_and_executive_with_audit_log`: 12 payload `PATCH` trực tiếp từ HR lên `NV080` (Admin) và `NV079` (Executive) gồm đổi tên, phòng ban, chức vụ, email/SĐT, phép năm, trạng thái và `{}` đều bị chặn `403`, dữ liệu DB nguyên vẹn 100%, và sinh đúng `12` bản ghi `deny_privileged_employee_update` trong `activity_logs`.
6. `test_bug02_role_change_and_extra_fields_blocked_on_employee_patch`: Chặn `403` mọi nỗ lực đổi `role` (`admin`/`executive`/`manager`/`hr`) qua `PATCH /api/employees/NV007` (ghi đủ `4` bản ghi `deny_employee_role_change`), chặn `422` payload tiêm `permissions`/`user_role`/`is_active`, đồng thời xác nhận cập nhật hợp lệ có kèm `role` không đổi (`"employee"`) vẫn trả `200 OK`.

---

## 5. Bằng chứng kiểm thử trực tiếp (Live API trên Supabase PostgreSQL)

Đã khởi động lại Backend tại `http://127.0.0.1:8000` (`PID 12700`, kết nối `postgresql (supabase)`) và chạy kịch bản kiểm thử trực tiếp với đủ 5 tài khoản thật (không làm thay đổi bất kỳ dòng nhân viên/chấm công/nghỉ phép/quyền nào):

```json
{
  "all_pass": true,
  "elapsed_s": 42.94,
  "checks": [
    { "check": "health_live_supabase", "pass": true, "detail": { "status": "ok", "database": "postgresql (supabase)" } },
    { "check": "live_employee_scope_and_no_oracle", "pass": true, "detail": { "self": 200, "other": 403, "nonexistent_oracle_check": 403, "att_count": 22, "lv_count": 1, "an_count": 1 } },
    { "check": "live_manager_scope_and_cross_dept_blocked", "pass": true, "detail": { "own_dept_emp": 200, "other_dept_emp": 403, "att_tech": 403, "lv_tech": 403, "an_tech": 403 } },
    { "check": "live_hr_and_executive_company_scope", "pass": true, "detail": { "hr_total": 80, "exe_total": 80, "exe_patch": 403 } },
    {
      "check": "live_bug02_hr_patch_admin_exec_and_role_blocked_with_audit",
      "pass": true,
      "detail": {
        "hr_patch_admin_field": 403,
        "hr_patch_admin_empty": 403,
        "hr_patch_exec_field": 403,
        "hr_patch_exec_empty": 403,
        "hr_patch_role_outside_accounts": 403,
        "hr_patch_extra_fields": 422,
        "admin_patch_hr_employee": 403,
        "nv080_unchanged": true,
        "nv079_unchanged": true,
        "audit_has_deny_privileged": true,
        "audit_has_deny_role_change": true
      }
    },
    { "check": "live_admin_default_isolation", "pass": true, "detail": { "adm_self": 200, "adm_other": 403, "adm_att": 403, "adm_lv": 403, "adm_an": 403 } }
  ]
}
```

---

## 6. Các rủi ro & hạng mục còn tồn tại (ngoài phạm vi Sprint 1)

1. **`BUG-03` (P2):** `GET /api/profile` và `PATCH /api/profile` (`backend/app/api/auth.py`) chưa kiểm tra tường minh `require_permissions("profile.read.self" / "profile.update.self")`.
2. **`BUG-05` (P2):** `/api/meta/sitemap` (`routes.py`) còn lệch 2 màn hình so với `navigation.ts` và màn hình `/attendance` chưa liệt kê `attendance.read.self`.
3. **`BUG-07` (P2) & trải nghiệm sửa vai trò:** Hiện tại `EmployeesPage.tsx` vẫn hiển thị dropdown *"Vai trò hệ thống"* khi chỉnh sửa nhân viên; nếu HR đổi giá trị khác vai trò hiện tại trên màn hình nhân viên, Backend Sprint 1 sẽ chủ động từ chối `403` với thông báo hướng dẫn chuyển sang màn hình **Quản lý tài khoản**. Sẽ đồng bộ UX này sạch sẽ trong **Sprint 2 (Nhóm 1 – Quản lý nhân viên)**.
4. **Hạng mục chức năng cho các Sprint tiếp theo (từ `FINAL_GAP_AUDIT.md`):**
   - **Sprint 2 (Nhóm 1):** Tự sinh mã `NVxxx` (`GET /api/employees/next-id`, atomic transaction), gợi ý `role` theo chức danh, chuẩn hóa nhãn, và dropdown quản lý trực tiếp (`GET /api/employees/managers`).
   - **Sprint 3 (Nhóm 2):** Trung tâm thông báo full-stack (SQLite + PG schema, `notification_service.py`, `/api/notifications*`, Bell dropdown + badge + deep-link).
   - **Sprint 4 (Tối ưu P2/P3):** Kết nối upload file RAG trên `RagKnowledgePage.tsx`, đồng bộ `system_settings` mặc định và tinh chỉnh responsive nhỏ.

---

**Kết luận Sprint 1:** **PASS — Cả 2 lỗi bảo mật P1 (`BUG-01` và `BUG-02`) đã được xử lý triệt để ở tầng Backend + kiểm chứng tự động và trực tiếp trên Supabase PostgreSQL với 0 regression.** *(Dừng lại tại đây để chờ phê duyệt Sprint 2.)*
