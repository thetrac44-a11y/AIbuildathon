# FINAL GAP AUDIT – HR ATTENDANCE COPILOT

**Báo cáo rà soát, kiểm định chất lượng và đối chiếu thiếu hụt chức năng (Read-Only Audit)**

> **Phạm vi tuân thủ tuyệt đối:** Đợt kiểm tra này chỉ thực hiện **AUDIT (không sửa mã nguồn ứng dụng, không phát triển tính năng, không thay đổi schema/dữ liệu thật trên Supabase PostgreSQL, và không chạm tới module Webcam / Face Recognition / InsightFace)**.

---

## PHẦN A – TỔNG QUAN

| Hạng mục | Thông tin xác minh thực tế |
| --- | --- |
| **Ngày kiểm toán** | 2026-11-28 |
| **Phiên bản source / commit** | `7177e18` (`main` — working tree sạch trước khi xuất báo cáo này; mã nguồn ứng dụng giống hệt commit `44401d5`) |
| **Backend Live Server** | FastAPI + Uvicorn đang chạy ổn định tại `http://127.0.0.1:8000` (`PID 2636`, `GET /api/health` → `200 OK`, `54` OpenAPI routes) |
| **Frontend Live Server** | Vite 5.4.21 đang chạy ổn định tại `http://127.0.0.1:5173` (`PID 8360`, HTTP `200`) |
| **Kết nối Database thật** | **Supabase PostgreSQL** (`database: "postgresql (supabase)"`): `29` bảng trong schema `public`, **`29/29` bảng đã bật RLS (`rls_disabled_tables = []`)**, `80` nhân viên hoạt động / `80` tài khoản hoạt động (`employee: 72`, `manager: 4`, `hr: 2`, `executive: 1`, `admin: 1`), `role_permissions` khớp 100% `DEFAULT_ROLE_PERMISSIONS`, `user_roles` đồng bộ 1:1 (`0` lệch), `3/3` tài liệu RAG active (`29/29` chunks có vector pgvector). |
| **Tình trạng tổng thể hệ thống** | - **Nhóm 4 (Hybrid AI SQL Guard + RAG):** Hoàn chỉnh, ổn định, 0 regression.<br>- **Nhóm 3 (RBAC 5 vai trò):** Nền tảng chính vững chắc (chặn vượt quyền/chéo phòng/Admin-HR tách bạch đều PASS), **còn 2 lỗ hổng P1 về thu hẹp quyền động & HR PATCH hồ sơ Admin/Executive**.<br>- **Nhóm 1 (Quản lý nhân viên):** CRUD cơ bản & chống HR nâng quyền đã hoạt động, **nhưng chưa triển khai tự sinh mã `NVxxx`, gợi ý `role` theo chức danh, và dropdown quản lý trực tiếp (`/employees/next-id`, `/employees/managers`)**.<br>- **Nhóm 2 (Trung tâm thông báo):** Mới chỉ tạo sẵn bảng `public.notifications` ở schema PostgreSQL (`0` dòng dữ liệu); **chưa triển khai ở SQLite, Backend (`notification_service.py` + APIs) và Frontend (icon Bell chỉ là link tĩnh tới `/anomalies`)**. |

---

## PHẦN B – BẢNG KIỂM TRA CHỨC NĂNG (4 NHÓM TRONG PHẠM VI)

> Quy ước trạng thái: `PASS` (đã chạy và kiểm chứng thành công) · `PARTIAL` (đã triển khai một phần, còn thiếu) · `FAIL` (đã kiểm tra và phát hiện lỗi) · `NOT IMPLEMENTED` (chưa triển khai) · `UNVERIFIED` (chưa đủ bằng chứng).

### Nhóm 1 – Quản lý nhân viên

| ID | Nhóm | Chức năng | Trạng thái | File liên quan | Bằng chứng | Lỗi |
| -- | ---- | --------- | ---------- | -------------- | ---------- | --- |
| G1-A1 | Nhóm 1 | API `GET /api/employees/next-id` | **NOT IMPLEMENTED** | `backend/app/api/admin.py` | OpenAPI (`54` routes) không có `/api/employees/next-id`; gọi live `GET /api/employees/next-id` trả `404` (bị route `/api/employees/{employee_id}` bắt nhầm). | GAP-01 (P2) |
| G1-A2 | Nhóm 1 | Tự sinh mã nhân viên `NVxxx` | **NOT IMPLEMENTED** | `frontend/src/pages/EmployeesPage.tsx` (L425–435), `backend/app/api/admin.py` (L505–562) | Live UI modal *"Thêm hồ sơ nhân viên mới"* hiển thị ô `Mã nhân viên *` rỗng nhập tay (`placeholder="VD: NV081"`). | GAP-01 (P2) |
| G1-A3 | Nhóm 1 | Chống trùng mã khi nhiều HR tạo nhân viên cùng lúc | **FAIL** | `backend/app/api/admin.py` (L518–562) | `create_employee()` chỉ kiểm tra `SELECT 1` rồi `INSERT` không có `begin_write_transaction()` hay bắt `DB_INTEGRITY_ERRORS` → tranh chấp đồng thời ném ngoại lệ `IntegrityError` (HTTP 500) thay vì 409 hoặc tự cấp mã kế tiếp nguyên tử. | BUG-04 (P2) |
| G1-A4 | Nhóm 1 | Backend tự sinh mã nếu Frontend không gửi `employee_id` | **NOT IMPLEMENTED** | `backend/app/schemas/auth.py` (L52–53), `backend/app/api/admin.py` (L518) | `EmployeeCreateRequest.employee_id` là trường bắt buộc (`Field(..., min_length=3)`); gọi live `POST /api/employees` bỏ trống `employee_id` trả `422`. | GAP-01 (P2) |
| G1-B1 | Nhóm 1 | Tách biệt `position` và `role` | **PASS** | `schema.sql` (L16, L20), `schema_postgres.sql` (L71, L80), `admin.py`, `EmployeesPage.tsx` | 2 cột riêng trong DB, 2 trường riêng trong API và Form UI; Pytest + Live API + UI đều xác nhận tách biệt hoàn toàn. | Không |
| G1-B2 | Nhóm 1 | Nhãn *"Chức danh công việc"* và *"Nhóm quyền truy cập"* | **PARTIAL** | `frontend/src/pages/EmployeesPage.tsx` (L246, L249, L465, L479) | UI hiện dùng nhãn *"Chức vụ"* và *"Vai trò"* / *"Vai trò hệ thống"*, chưa dùng đúng nhãn nghiệp vụ *"Chức danh công việc"* và *"Nhóm quyền truy cập"*. | GAP-02 (P3) |
| G1-B3 | Nhóm 1 | Gợi ý `role` theo chức danh (`position`) | **NOT IMPLEMENTED** | `frontend/src/pages/EmployeesPage.tsx` (L464–489) | Live Browser audit: nhập `"Trưởng phòng Kỹ thuật"` vào ô `Chức vụ *` và rời khỏi ô → `Vai trò hệ thống *` vẫn giữ nguyên `"Nhân viên"` (`employee`). | GAP-02 (P2) |
| G1-B4 | Nhóm 1 | HR không thể tự cấp quyền `admin` hoặc nâng quyền trái phép | **PASS** | `backend/app/api/admin.py` (L512–516, L593–605, L770–774, L831–843), `EmployeesPage.tsx` (L283–290, L480–488) | Live API: HR gửi `POST /api/employees` với `role=admin`/`executive` trả `403`, `PATCH /api/employees/NV007` với `role=admin` trả `403`. Live UI: hàng `NV079`/`NV080` khóa bằng badge `"Được bảo vệ"`, dropdown chỉ gồm `employee/manager/hr`. | Không |
| G1-B5 | Nhóm 1 | Kiểm soát đổi `role` tại backend & đồng bộ `user_roles` | **PARTIAL** | `backend/app/api/admin.py` (L593–648, L831–868), `EmployeesPage.tsx` (L152) | Backend kiểm soát quyền đổi `role`, bảo vệ Admin/HR cuối cùng, ghi `activity_logs` và gọi `sync_user_role_mapping()`. Tuy nhiên HR vẫn có thể PATCH các trường ngoài `role`/`employment_status` trên hồ sơ Admin/Executive qua API trực tiếp (`admin.py:600`), và `EmployeesPage.tsx:152` ép `role` về `'employee'` nếu một vai trò có `role.manage` mở form sửa Admin/Executive. | BUG-02 (P1), BUG-07 (P2) |
| G1-C1 | Nhóm 1 | API `GET /api/employees/managers` | **NOT IMPLEMENTED** | `backend/app/api/admin.py` | OpenAPI không có `/api/employees/managers`; gọi live `GET /api/employees/managers` trả `404` (bị route `/api/employees/{employee_id}` bắt nhầm). | GAP-03 (P2) |
| G1-C2 | Nhóm 1 | Dropdown quản lý trực tiếp hiển thị Tên, Mã NV, Chức danh | **NOT IMPLEMENTED** | `frontend/src/pages/EmployeesPage.tsx` (L516–525) | Live UI modal hiển thị `<input type="text" placeholder="VD: NV001" />` nhập tay thuần túy, không có dropdown/tìm kiếm. | GAP-03 (P2) |
| G1-C3 | Nhóm 1 | Tự chọn trưởng phòng khi chọn phòng ban | **NOT IMPLEMENTED** | `frontend/src/pages/EmployeesPage.tsx` (L451–463, L516–525) | Live Browser audit: đổi `Phòng ban *` sang `DEPT_TECH` hoặc `DEPT_MKT` không tự điền `Mã quản lý trực tiếp` (vẫn rỗng `""`). | GAP-03 (P2) |
| G1-C4 | Nhóm 1 | Gợi ý cấp lãnh đạo khi người được tạo là trưởng phòng | **NOT IMPLEMENTED** | `frontend/src/pages/EmployeesPage.tsx` | Không có logic lọc/gợi ý tài khoản `executive` khi chọn `role = manager`. | GAP-03 (P2) |
| G1-C5 | Nhóm 1 | Không cho chọn chính nhân viên làm quản lý trực tiếp | **PARTIAL** | `admin.py` (L527–531, L633–640), `schema_postgres.sql` (L88), `schema.sql` (L12–26), `EmployeesPage.tsx` (L516–525) | Live API `PATCH /api/employees/NV007` với `manager_id="NV007"` bị chặn `400`; PostgreSQL có `CHECK (manager_id IS NULL OR manager_id <> employee_id)`. Còn thiếu: SQLite `schema.sql` chưa có `CHECK` tương ứng, `POST /api/employees` chưa kiểm tra tường minh `manager_id == emp_id`, Frontend chưa chặn/lọc bản thân. | GAP-04 (P2) |

### Nhóm 2 – Trung tâm thông báo

| ID | Nhóm | Chức năng | Trạng thái | File liên quan | Bằng chứng | Lỗi |
| -- | ---- | --------- | ---------- | -------------- | ---------- | --- |
| G2-DB1 | Nhóm 2 | Bảng `notifications`, FK, index, `is_read`/`read_at`, phân trang | **PARTIAL** | `backend/app/db/schema_postgres.sql` (L613–630, L733, L893–906, L928–931, L963), `backend/app/db/schema.sql`, `backend/app/db/migrations.py` | Live Supabase xác nhận `public.notifications` tồn tại (`13` cột, FK → `users(user_id)`, trigger `trg_notifications_read_at`, RLS bật, `idx_notifications_user_unread`, `0` dòng). Thiếu: bảng `notifications` hoàn toàn vắng mặt ở SQLite (`schema.sql`/`migrations.py`); PG thiếu index `(user_id, created_at DESC)` cho lịch sử đã đọc + thiếu `dedup_key`/unique index chống trùng ở tầng DB. | GAP-05 (P2) |
| G2-BE1 | Nhóm 2 | `notification_service.py` (tạo, phân phối 5 vai trò, chống trùng) | **NOT IMPLEMENTED** | `backend/app/services/` (thiếu `notification_service.py`) | Không tồn tại tệp `notification_service.py`; `operations.py`, `anomalies.py`, `admin.py` chưa gọi bất kỳ hàm tạo thông báo nào (`notifications_row_count = 0` trên Supabase). | GAP-06 (P2) |
| G2-BE2 | Nhóm 2 | Phát thông báo tạo/duyệt/từ chối/hủy đơn nghỉ, R1–R8, tạo tài khoản, chỉnh chấm công | **NOT IMPLEMENTED** | `backend/app/api/operations.py`, `anomalies.py`, `admin.py` | Đọc toàn bộ mã nguồn: không có lệnh `INSERT INTO notifications` nào trong backend. | GAP-06 (P2) |
| G2-BE3 | Nhóm 2 | API đọc, phân trang, đánh dấu đã đọc & cô lập quyền đọc theo `user_id` | **NOT IMPLEMENTED** | `backend/app/api/` | OpenAPI xác nhận `0` endpoint `/api/notifications*`. | GAP-06 (P2) |
| G2-FE1 | Nhóm 2 | Biểu tượng Bell, badge số chưa đọc, dropdown, mark read / mark all read | **NOT IMPLEMENTED** | `frontend/src/components/layout/AppShell.tsx` (L235–251) | Live Browser audit: nút Bell là `<a href="/anomalies">` không có badge số chưa đọc dù Dashboard có `4` cảnh báo mở; click nhảy thẳng sang `/anomalies`, không mở dropdown; với Admin không hiện Bell mà hiện link `ScrollText` tới `/admin/audit`. | GAP-07 (P2) |
| G2-FE2 | Nhóm 2 | Điều hướng từ thông báo đến đúng đơn nghỉ phép hoặc cảnh báo | **PARTIAL** | `frontend/src/App.tsx` (L83–105), `AnomaliesPage.tsx` (L112–145), `LeavesPage.tsx` | `/anomalies/:anomalyId` đã hỗ trợ deep-link mở thẳng modal chi tiết cảnh báo kèm xử lý 403/404; tuy nhiên `LeavesPage.tsx` chưa hỗ trợ deep-link `/leaves/:requestId` hay query `?request_id=`, và chưa có dropdown thông báo để điều hướng. | GAP-07 (P2) |
| G2-FE3 | Nhóm 2 | Responsive Desktop, Tablet, Mobile cho khu vực header Bell | **PASS** *(cho nút Bell hiện tại)* / **NOT IMPLEMENTED** *(cho dropdown)* | `frontend/src/components/layout/AppShell.tsx` | Live Browser audit xác nhận nút Bell hiện tại hiển thị sạch ở Desktop `1440×900`, Tablet `820×1180`, Mobile `390×844` (0 tràn ngang), nhưng chưa có dropdown trung tâm thông báo để kiểm thử responsive. | GAP-07 (P2) |

### Nhóm 3 – RBAC 5 vai trò

| ID | Nhóm | Chức năng | Trạng thái | File liên quan | Bằng chứng | Lỗi |
| -- | ---- | --------- | ---------- | -------------- | ---------- | --- |
| G3-01 | Nhóm 3 | Authentication JWT + Persistent Revocation + Active check | **PASS** | `backend/app/core/security.py` (L86–169, L325–383), `backend/app/api/auth.py` | Unauthenticated → `401`; logout thu hồi JTI bền vững trong bảng `revoked_tokens`; Pytest `test_audit_sec04` PASS + Live API xác nhận. | Không |
| G3-02 | Nhóm 3 | `list_employees()` chặn Employee & giới hạn theo scope | **PASS** | `backend/app/api/admin.py` (L390–477) | Chặn cứng `RoleEnum.employee` (403 kể cả khi gán nhầm quyền), chặn `admin` (403), khóa `manager` trong phòng ban. Pytest `test_audit_sec01` + Live API PASS. | Không |
| G3-03 | Nhóm 3 | `load_user_permissions()` không kế thừa quyền từ `user_roles` cũ | **PASS** | `backend/app/core/security.py` (L180–215) | Chỉ truy vấn `role_permissions` theo `employees.role` duy nhất, không OR-union với `user_roles`. Pytest `test_audit_sec02` PASS + Live Supabase `user_roles_mismatches = []`. | Không |
| G3-04 | Nhóm 3 | Không tự khôi phục `DEFAULT_ROLE_PERMISSIONS` khi Admin gỡ hết quyền trong DB | **PASS** | `backend/app/core/security.py` (L202–215), `frontend/src/config/navigation.ts` (L108–110) | Khi `role_code` tồn tại trong `roles` nhưng `role_permissions` rỗng → trả `[]`. Pytest `test_audit_sec02` + Vitest `RbacCompletion.test.tsx` PASS. | Không |
| G3-05 | Nhóm 3 | `sync_user_role_mapping()` xử lý lỗi đồng bộ | **PARTIAL** | `backend/app/core/security.py` (L218–256) | Không nuốt lỗi DB tổng quát (chỉ bỏ qua `_is_missing_table_error`, còn lại `logger.exception` và `raise`); tuy nhiên L235–236 `if not role_row: return` âm thầm bỏ qua nếu bảng `roles` thiếu `role_code` mà không cảnh báo/raise. | BUG-06 (P3) |
| G3-06 | Nhóm 3 | Bảo vệ Admin (và HR) cuối cùng khỏi tự khóa / hạ quyền / xóa | **PASS** | `backend/app/api/admin.py` (L38–68, L612–625, L847–860), `system_admin.py` (L264–270) | Dùng khóa nguyên tử (`BEGIN IMMEDIATE` / `FOR UPDATE`); không có endpoint xóa cứng user; chặn gỡ quyền cốt lõi của Admin. Live API: Admin tự khóa → `400`, tự hạ quyền → `400`. | Không |
| G3-07 | Nhóm 3 | Chặn HR nâng quyền lên `admin`/`executive` | **PASS** | `admin.py` (L512–516, L593–605, L770–774, L831–843), `import_service.py`, `system_admin.py` | Pytest `test_audit_sec06_and_sec07`, `test_rbac_5_roles`, và Live API đều xác nhận chặn `403` mọi đường tạo/sửa/import/RBAC. | Không |
| G3-08 | Nhóm 3 | Chặn Manager đọc dữ liệu phòng ban khác qua API trực tiếp | **PASS** | `security.py` (L424–547), `admin.py`, `operations.py`, `anomalies.py`, `report_service.py` | Live API `manager.sales@company.vn`: tất cả 6 probe `DEPT_TECH` (`/employees`, `/attendance`, `/leaves`, `/anomalies`, `/reports/preview`, `/employees/NV002`) đều trả `403`; `/employees` chỉ trả đúng `16` NV `DEPT_SALES`. | Không |
| G3-09 | Nhóm 3 | Chặn Employee truy cập dữ liệu nhân viên khác qua API trực tiếp | **PASS** | `security.py` (L441–442, L518–521, L539–540), `admin.py`, `operations.py`, `anomalies.py` | Live API `nv007@company.vn`: `/employees` → `403`, `/employees/NV001` → `403`, `department_id=DEPT_TECH` → `403`, `/reports/preview` → `403`; mọi danh sách chỉ trả dữ liệu `NV007`. | Không |
| G3-10 | Nhóm 3 | Áp dụng thu hẹp quyền động (Dynamic RBAC Matrix) trên mọi endpoint dữ liệu | **FAIL** | `backend/app/api/operations.py` (L82–90, L324–331), `anomalies.py` (L96–103), `admin.py` (L480–486), `auth.py` (L196–209), `security.py` (L424–447) | `build_scope_filter()` chỉ xét `user.role`, bỏ qua thu hẹp quyền động trên `GET /attendance`, `GET /leaves`, `GET /anomalies`, `GET /employees/{id}` (và `GET /employees/{id}` thiếu `require_permissions` + cờ `allow_manager_employee_read`; `GET/PATCH /profile` thiếu `require_permissions`). | BUG-01 (P1), BUG-03 (P2) |
| G3-11 | Nhóm 3 | Tách biệt hoàn toàn Admin kỹ thuật khỏi dữ liệu nghiệp vụ HR | **PASS** | `permissions.py`, `security.py`, `admin.py`, `operations.py`, `anomalies.py`, `reports.py`, `assistant.py` | Live API `admin@company.vn`: toàn bộ `12/12` endpoint nghiệp vụ HR & AI trả `403`; toàn bộ `6/6` endpoint kỹ thuật (`/admin/system-dashboard`, `/rbac/roles`, `/system/config`, `/audit/queries`, `/rag/documents`, `/kiosk/devices`) trả `200`. | Không |
| G3-12 | Nhóm 3 | Đồng bộ Sitemap & Navigation Frontend/Backend cho 5 vai trò | **PARTIAL** | `backend/app/api/routes.py` (L10–157), `frontend/src/config/navigation.ts` (L131–352) | `routes.py` có `16` màn hình (thiếu `department_analytics` và `kiosk_config` so với `18` màn hình ở `navigation.ts`); màn hình `/attendance` không liệt kê `attendance.read.self` trong `anyPermissions`. | BUG-05 (P2) |

### Nhóm 4 – Hybrid AI SQL Guard + RAG (Regression Audit)

| ID | Nhóm | Chức năng | Trạng thái | File liên quan | Bằng chứng | Lỗi |
| -- | ---- | --------- | ---------- | -------------- | ---------- | --- |
| G4-01 | Nhóm 4 | AST SQL Guard v2 (chỉ đọc, allowlist 4 views, chặn bảng nhạy cảm/hàm nguy hiểm) | **PASS** | `backend/app/services/sql_guard.py` | Pytest `test_ai_and_sql_guard.py` (3/3), `test_ai_phase1_sql_intelligence.py` (6/6), `test_security_audit_fixes.py` (`revoked_tokens` blocked) chạy mới đều PASS 100%. | Không |
| G4-02 | Nhóm 4 | RAG-only & Citation trích dẫn chính xác (tài liệu hiệu lực, chống prompt injection) | **PASS** | `ai_rag_service.py`, `rag_retriever.py`, `rag_security.py`, `ai_citation_service.py` | Pytest `test_ai_phase2_rag_intelligence.py` (6/6 PASS); Live Supabase xác nhận `3/3` tài liệu active (`29/29` embedded chunks); Vitest `AssistantPage.test.tsx` (10/10 PASS). | Không |
| G4-03 | Nhóm 4 | Hybrid SQL + RAG & Numeric Fact Verification | **PASS** | `ai_orchestrator.py`, `ai_router.py`, `ai_fact_verifier.py`, `ai_llm_client.py` | Pytest `test_ai_phase3_hybrid_orchestrator.py` (36/36 PASS) xác minh định tuyến, tách bạch dữ liệu thật vs quy định, chặn bịa số, fallback minh bạch khi thiếu API key. | Không |
| G4-04 | Nhóm 4 | Multi-turn giữ `conversation_id` & cô lập lịch sử hội thoại theo `user_id` | **PASS** | `ai_context_manager.py`, `backend/app/api/assistant.py`, `ConversationSidebar.tsx` | Pytest `test_ai_phase3_hybrid_orchestrator.py` (TC-35 + cross-user `404` cho `GET/PATCH/DELETE` + zero duplicate `query_audit_log`) & Vitest `AssistantPage.test.tsx` PASS 100%. | Không |
| G4-05 | Nhóm 4 | Phạm vi AI theo 5 vai trò (Employee/Manager/HR/Executive/Admin) | **PASS** | `security.py` (`resolve_ai_effective_scope`), `ai_tools.py`, `assistant.py`, `AssistantPage.tsx` | Pytest 5-role AI tests PASS; Live API xác nhận `admin` bị chặn `403` trên `/assistant/ask`, `/assistant/conversations`, `/assistant/suggestions`, `/rag/search`; `executive` đọc được `/assistant/suggestions` (`200`) và bị chặn mọi ghi nghiệp vụ (`403`). | Không |
| G4-06 | Nhóm 4 | Biểu đồ (`LineChart`, `BarChart`) và bảng tiếng Việt không lộ JSON/SQL thô | **PASS** | `AssistantAnalytics.tsx`, `CitationCards.tsx`, `SafeMarkdown.tsx` | Vitest `AssistantPage.test.tsx` (test #4, #8, #10) PASS 100%; đối chiếu đồng bộ với báo cáo nghiệm thu Live E2E Phase 4 trên cùng codebase (`44401d5`). | Không |
| G4-07 | Nhóm 4 | Giao diện quản trị kho RAG (`RagKnowledgePage.tsx`) kết nối đầy đủ API Phase 2 | **PARTIAL** | `frontend/src/pages/RagKnowledgePage.tsx`, `backend/app/api/system_admin.py` (L514–650) | Trang `/admin/rag` mới chỉ kết nối `POST /rag/documents` (dán văn bản JSON), **chưa kết nối** 3 API Phase 2 đã có sẵn ở Backend: `POST /rag/documents/upload` (upload file PDF/DOCX/TXT/MD), `GET /rag/documents/{id}/chunks` (xem chunks) và `POST /rag/documents/{id}/archive` (lưu trữ phiên bản). | GAP-08 (P2) |

---

## PHẦN C – LỖI & THIẾU HỤT PHÁT HIỆN

> Phân loại: **P0** (lỗ hổng cực nghiêm trọng / nguy cơ mất dữ liệu) · **P1** (lỗi bảo mật, phân quyền hoặc sai nghiệp vụ nghiêm trọng) · **P2** (lỗi chức năng, thiếu tính năng theo phạm vi hoặc UX) · **P3** (tối ưu và cải thiện).  
> **Số lỗi P0 phát hiện: 0.**

### 1. Mức độ P1 (Bảo mật & Phân quyền nghiêm trọng)

#### `[BUG-01] [P1]` Bỏ qua thu hẹp quyền động (Dynamic RBAC Matrix) trên `GET /api/employees/{id}`, `GET /api/attendance`, `GET /api/leaves`, `GET /api/anomalies`
- **Mô tả:** Hệ thống có giao diện `/admin/rbac` cho phép Admin chỉnh sửa ma trận quyền theo vai trò trong DB (ví dụ thu hẹp `hr`/`executive` từ `*.read.all` xuống `*.read.department` hoặc thu hồi `employee.read.*`). Tuy nhiên:
  1. `GET /api/employees/{employee_id}` chỉ dùng `Depends(get_current_user)` và `assert_employee_access()` — **không kiểm tra `require_permissions(...)` và không kiểm tra `settings.allow_manager_employee_read`**.
  2. `build_scope_filter()` chỉ xét `user.role` mà không xét quyền thực tế trong `user.permissions`. Do đó tại `list_attendance`, `list_leaves`, `list_anomalies`, `get_attendance_detail`, `get_leave_detail`, nếu Admin thu hẹp quyền của `hr`/`executive` xuống mức `*.department` hoặc `*.self`, API vẫn trả dữ liệu toàn công ty (`1 = 1`).
- **File & vị trí code:**
  - `backend/app/api/admin.py` (L480–502)
  - `backend/app/api/operations.py` (L67–156, L311–459)
  - `backend/app/api/anomalies.py` (L28–39, L83–168)
  - `backend/app/core/security.py` (L424–447, L524–547)
- **Cách tái hiện:**
  1. Admin vào `/admin/rbac`, gỡ quyền `attendance.read.all` khỏi vai trò `executive` và chỉ giữ `attendance.read.department` (hoặc gỡ `employee.read.department` khỏi `manager`).
  2. Gọi `GET /api/attendance?period=2026-10` bằng token Executive → API vẫn trả chấm công toàn công ty thay vì giới hạn phòng ban.
  3. Gọi `GET /api/employees/NV007` bằng token Manager (khi đã gỡ `employee.read.department` hoặc đặt `ALLOW_MANAGER_EMPLOYEE_READ=false`) → API vẫn trả `200 OK` hồ sơ `NV007`.
- **Ảnh hưởng:** Ma trận phân quyền động RBAC bị mất hiệu lực trên 4 nhóm endpoint đọc dữ liệu chính; vi phạm nguyên tắc *defense-in-depth* khi Admin cấu hình thu hẹp phạm vi truy cập.
- **Hướng sửa đề xuất:**
  - Bổ sung helper chung (tương tự `resolve_ai_effective_scope`) tính phạm vi hiệu lực `role ∩ permissions` cho từng miền (`attendance`, `leave`, `anomaly`, `employee`) và dùng thống nhất trong `operations.py`, `anomalies.py`, `admin.py`.
  - Tại `GET /api/employees/{employee_id}`: cho phép mọi vai trò đọc hồ sơ của chính mình (`employee_id == current_user.employee_id`), còn khi đọc người khác phải kiểm tra `employee.read.department`/`employee.read.all`/`employee.manage` và cờ `settings.allow_manager_employee_read`.

#### `[BUG-02] [P1]` HR có thể PATCH trực tiếp thông tin hồ sơ của tài khoản `admin` và `executive` qua API
- **Mô tả:** Tại `PATCH /api/employees/{employee_id}`, backend chỉ chặn HR khi payload có chứa `"role"` hoặc `"employment_status"`. Nếu HR gửi trực tiếp `PATCH /api/employees/NV080` với `{"department_id": "DEPT_SALES", "email": "changed@company.vn", "full_name": "..."}`, backend vẫn cho phép ghi đè dù trên giao diện `EmployeesPage.tsx` hàng `NV079`/`NV080` đã bị khóa với nhãn `"Được bảo vệ"`.
- **File & vị trí code:** `backend/app/api/admin.py` (L593–605), đối chiếu `frontend/src/pages/EmployeesPage.tsx` (L283–290).
- **Cách tái hiện:** Đăng nhập tài khoản `hr@company.vn`, gửi `PATCH /api/employees/NV080` với body `{"position": "Test"}` → Backend cho phép cập nhật thay vì từ chối `403`.
- **Ảnh hưởng:** Không đồng nhất giữa chính sách bảo vệ UI và API; HR có thể thay đổi email/phòng ban/quản lý của tài khoản quản trị hệ thống (`admin`) và Ban Điều hành (`executive`).
- **Hướng sửa đề xuất:** Chặn hoàn toàn thao tác `PATCH /api/employees/{employee_id}` khi `before_dict["role"] in PRIVILEGED_SYSTEM_ROLES` và người gọi không có `role.manage` (hoặc quy định rõ danh sách trường hành chính được phép sửa nếu nghiệp vụ yêu cầu HR cập nhật phép năm cho Executive, đồng bộ rõ giữa API và UI).

---

### 2. Mức độ P2 (Chức năng chưa hoàn thiện, lỗi nghiệp vụ & UX)

#### `[GAP-01] [P2]` Nhóm 1A – Chưa triển khai cơ chế mã nhân viên tự động `NVxxx`
- **Mô tả:** Chưa có `GET /api/employees/next-id`; `EmployeeCreateRequest.employee_id` đang là bắt buộc (bỏ trống bị `422`); UI `EmployeesPage.tsx` yêu cầu HR gõ tay mã nhân viên.
- **File & vị trí code:** `backend/app/api/admin.py` (L390–562), `backend/app/schemas/auth.py` (L52–62), `frontend/src/pages/EmployeesPage.tsx` (L133–140, L179–195, L424–435).
- **Cách tái hiện:** Gọi `GET /api/employees/next-id` → trả `404`; mở modal *"Thêm nhân viên"* → ô `Mã nhân viên *` rỗng; gửi `POST /api/employees` không kèm `employee_id` → trả `422`.
- **Ảnh hưởng:** Dễ gõ sai định dạng mã, trùng mã hoặc gián đoạn khi nhiều HR nhập liệu song song.
- **Hướng sửa đề xuất:**
  - Khai báo `GET /api/employees/next-id` **trước** route động `/api/employees/{employee_id}` trong `admin.py`.
  - Cho phép `EmployeeCreateRequest.employee_id: Optional[str] = None`; khi trống, backend tự sinh mã `NVxxx` kế tiếp trong write transaction (`BEGIN IMMEDIATE` / PostgreSQL advisory lock hoặc retry `IntegrityError`).
  - Frontend tự gọi `/api/employees/next-id` khi mở modal thêm mới (hiển thị gợi ý/readonly kèm tùy chọn tùy biến nếu cần).

#### `[BUG-04] [P2]` `POST /api/employees` thiếu transaction & bắt `IntegrityError` khi tạo đồng thời
- **Mô tả:** `create_employee()` kiểm tra trùng mã bằng `SELECT 1` ngoài transaction rồi `INSERT` trực tiếp mà không bọc `begin_write_transaction()` và không bắt `DB_INTEGRITY_ERRORS` (kể cả trùng `employee_id` lẫn trùng `email` UNIQUE!).
- **File & vị trí code:** `backend/app/api/admin.py` (L505–562).
- **Cách tái hiện:** Hai HR gửi đồng thời `POST /api/employees` cùng `employee_id` hoặc cùng `email` (đã tồn tại) → `email` thậm chí không có bước `SELECT 1` trước nên sẽ phát sinh `IntegrityError` chưa xử lý (HTTP `500`).
- **Ảnh hưởng:** Gây lỗi `500 Internal Server Error` và thất bại chống tranh chấp đồng thời.
- **Hướng sửa đề xuất:** Bọc `begin_write_transaction(conn)`, kiểm tra trùng `email`, bắt `DB_INTEGRITY_ERRORS` để rollback và trả HTTP `409 Conflict` (hoặc tự retry sinh mã mới nếu là auto-ID).

#### `[GAP-02] [P2]` Nhóm 1B – Thiếu gợi ý `role` theo chức danh (`position`) và chuẩn hóa nhãn
- **Mô tả:** Nhập chức danh như `"Trưởng phòng Kỹ thuật"`, `"Chuyên viên Nhân sự"` không gợi ý tự động nhóm quyền truy cập (`manager` / `hr` / `employee`). Nhãn form đang là *"Chức vụ *"* và *"Vai trò hệ thống *"* thay vì *"Chức danh công việc"* và *"Nhóm quyền truy cập"*.
- **File & vị trí code:** `frontend/src/pages/EmployeesPage.tsx` (L246–256, L464–489).
- **Cách tái hiện:** Mở modal *"Thêm nhân viên"*, nhập `"Trưởng phòng Kỹ thuật"` vào ô `Chức vụ *` → ô `Vai trò hệ thống *` không đổi/không hiện gợi ý.
- **Ảnh hưởng:** HR dễ chọn nhầm nhóm quyền không khớp chức danh.
- **Hướng sửa đề xuất:** Thêm helper gợi ý `role` theo từ khóa chức danh (hiển thị gợi ý rõ ràng, vẫn cho HR chủ động chỉnh trong phạm vi `employee/manager/hr` mà backend cho phép) và chuẩn hóa nhãn *"Chức danh công việc"* / *"Nhóm quyền truy cập"*.

#### `[GAP-03] [P2]` Nhóm 1C – Chưa triển khai chọn Quản lý trực tiếp thông minh (`GET /api/employees/managers` & Dropdown)
- **Mô tả:** Thiếu endpoint `GET /api/employees/managers`; UI đang dùng `<input type="text">` nhập tay mã quản lý; chưa tự chọn trưởng phòng khi đổi phòng ban; chưa gợi ý cấp lãnh đạo (`executive`) khi tạo trưởng phòng.
- **File & vị trí code:** `backend/app/api/admin.py`, `frontend/src/pages/EmployeesPage.tsx` (L451–463, L516–525).
- **Cách tái hiện:** Gọi `GET /api/employees/managers` → trả `404`; mở modal thêm nhân viên → ô `Mã quản lý trực tiếp` là ô nhập chữ rỗng, đổi phòng ban không tự điền trưởng phòng.
- **Ảnh hưởng:** HR phải nhớ thuộc lòng mã `NVxxx` của trưởng phòng/lãnh đạo, dễ nhập sai mã.
- **Hướng sửa đề xuất:** Thêm `GET /api/employees/managers` (đặt **trước** `/employees/{employee_id}`, lọc nhân sự active theo `department_id`/`role`), thay `<input>` bằng searchable dropdown hiển thị `Họ tên · Mã NV · Chức danh`, tự chọn trưởng phòng theo phòng ban đang chọn và gợi ý `executive` khi `role === 'manager'`, đồng thời loại trừ chính nhân viên đang sửa (`editingId`).

#### `[GAP-04] [P2]` Thiếu đồng bộ kiểm tra tự quản lý chính mình (`manager_id == employee_id`) ở SQLite, `POST /employees` và Frontend
- **Mô tả:** `PATCH /api/employees/{id}` đã chặn `400` và `schema_postgres.sql` đã có `CHECK (manager_id IS NULL OR manager_id <> employee_id)`, nhưng `schema.sql` (SQLite) chưa có ràng buộc `CHECK` này, `POST /api/employees` không kiểm tra tường minh `payload.manager_id == emp_id`, và Frontend chưa chặn nhập mã trùng `employee_id`.
- **File & vị trí code:** `backend/app/db/schema.sql` (L12–26), `backend/app/api/admin.py` (L527–531), `frontend/src/pages/EmployeesPage.tsx` (L516–525).
- **Hướng sửa đề xuất:** Bổ sung check `manager_id.strip().upper() == emp_id` ở `POST /api/employees`, thêm `CHECK` trong `schema.sql`, và loại trừ chính nhân viên khỏi dropdown quản lý trên Frontend.

#### `[GAP-05] [P2]` Nhóm 2 (Database) – Bảng `notifications` chưa có trên SQLite, thiếu index phân trang toàn bộ và thiếu cơ chế chống trùng ở DB
- **Mô tả:** Trên Supabase PostgreSQL bảng `public.notifications` đã có đủ 13 cột, FK, trigger `trg_notifications_read_at` và RLS, nhưng:
  1. `backend/app/db/schema.sql` và `migrations.py` hoàn toàn không tạo bảng `notifications` cho SQLite (làm test/môi trường SQLite sẽ lỗi nếu kích hoạt notification service).
  2. `schema_postgres.sql` mới có partial index `idx_notifications_user_unread (user_id, created_at DESC) WHERE is_read = FALSE`, thiếu index `(user_id, created_at DESC)` cho truy vấn phân trang toàn bộ thông báo (cả đã đọc lẫn chưa đọc).
  3. Chưa có cột `dedup_key` + unique index theo `(user_id, dedup_key)` để bảo đảm chống tạo thông báo trùng ở tầng DB (đặc biệt khi chạy quét R1–R8 nhiều lần).
- **File & vị trí code:** `backend/app/db/schema.sql`, `backend/app/db/schema_postgres.sql` (L613–630, L733), `backend/app/db/migrations.py`.
- **Hướng sửa đề xuất:** Bổ sung bảng `notifications` đồng nhất vào `schema.sql` và `migrations.py`, thêm cột `dedup_key TEXT NULL` + unique index `(user_id, dedup_key)` (partial `WHERE dedup_key IS NOT NULL`) và index `(user_id, created_at DESC)`.

#### `[GAP-06] [P2]` Nhóm 2 (Backend) – Chưa triển khai `notification_service.py` và các API `/api/notifications*`
- **Mô tả:** Toàn bộ tầng backend Trung tâm thông báo chưa được xây dựng: chưa có `notification_service.py`, chưa phát thông báo tại các sự kiện (tạo/duyệt/từ chối/hủy đơn nghỉ phép, quét cảnh báo R1–R8, tạo tài khoản, điều chỉnh chấm công), chưa có API liệt kê phân trang, đếm chưa đọc, đánh dấu đã đọc, đánh dấu tất cả đã đọc và cô lập quyền đọc theo `current_user.user_id`.
- **File & vị trí code:** `backend/app/services/` (chưa có `notification_service.py`), `backend/app/api/` (chưa có `notifications.py`), `backend/app/main.py`, `operations.py`, `anomalies.py`, `admin.py`.
- **Cách tái hiện:** Kiểm tra OpenAPI (`notification_routes = []`) và `SELECT COUNT(*) FROM public.notifications` trên Supabase (`0` dòng dù hệ thống đã có 80 NV, đơn nghỉ phép và cảnh báo R1–R8).
- **Ảnh hưởng:** Người dùng (Employee, Manager, HR, Executive, Admin) không nhận được thông báo nghiệp vụ chủ động.
- **Hướng sửa đề xuất:** Xây dựng `notification_service.py` (hỗ trợ SQLite + Supabase PG, định tuyến chuẩn 5 vai trò, chống trùng bằng `dedup_key`), thêm router `/api/notifications` (`GET /`, `GET /unread-count`, `PATCH /{id}/read`, `POST /read-all` luôn lọc cứng `WHERE user_id = current_user.user_id`), và tích hợp gọi non-blocking/an toàn trong transaction ở `operations.py`, `anomalies.py`, `admin.py`.

#### `[GAP-07] [P2]` Nhóm 2 (Frontend) – Chưa triển khai Trung tâm thông báo trên Header (`AppShell.tsx`) & deep-link đơn nghỉ phép
- **Mô tả:** Nút chuông `Bell` trong `AppShell.tsx` hiện chỉ là `<Link to="/anomalies">` tĩnh không có badge số chưa đọc, không có dropdown danh sách thông báo, không có thao tác đánh dấu đã đọc/tất cả đã đọc; Admin thậm chí không có nút Bell. Đồng thời `LeavesPage.tsx` chưa hỗ trợ mở thẳng chi tiết đơn qua URL (`/leaves/:requestId` hoặc `?request_id=`).
- **File & vị trí code:** `frontend/src/components/layout/AppShell.tsx` (L235–251), `frontend/src/pages/LeavesPage.tsx`, `frontend/src/App.tsx` (L83–89).
- **Cách tái hiện:** Đăng nhập HR trên `http://127.0.0.1:5173`, quan sát icon `Bell` ở góc phải trên → không có số badge, nhấp vào chuyển thẳng sang `/anomalies`.
- **Hướng sửa đề xuất:** Xây dựng component `NotificationCenter.tsx` (Bell + badge đếm chưa đọc + dropdown phân trang + đánh dấu đã đọc / tất cả đã đọc + responsive mobile/tablet/desktop) gắn vào `AppShell.tsx` cho cả 5 vai trò, và hỗ trợ deep-link `/leaves/:requestId` trên `LeavesPage.tsx` (tương tự `/anomalies/:anomalyId`).

#### `[BUG-03] [P2]` `GET /api/profile` và `PATCH /api/profile` không kiểm tra quyền `profile.read.self` / `profile.update.self`
- **Mô tả:** Hai endpoint hồ sơ cá nhân chỉ gắn `Depends(get_current_user)`, không kiểm tra `require_permissions("profile.read.self")` và `require_permissions("profile.update.self")`.
- **File & vị trí code:** `backend/app/api/auth.py` (L196–209).
- **Cách tái hiện:** Admin thu hồi `profile.update.self` khỏi vai trò `employee` → Employee vẫn gọi `PATCH /api/profile` thành công `200`.
- **Hướng sửa đề xuất:** Gắn `require_permissions("profile.read.self")` cho `GET /api/profile` và `require_permissions("profile.update.self")` cho `PATCH /api/profile`.

#### `[BUG-05] [P2]` Lệch đồng bộ giữa `/api/meta/sitemap` (`routes.py`) và `navigation.ts` + thiếu `attendance.read.self` ở quyền màn hình `/attendance`
- **Mô tả:**
  1. `backend/app/api/routes.py` chỉ liệt kê `16` màn hình (thiếu `department_analytics` `/executive/departments` và `kiosk_config` `/admin/kiosk/config`), trong khi `frontend/src/config/navigation.ts` định nghĩa `18` màn hình.
  2. Màn hình `attendance` tại `navigation.ts:178` & `routes.py:28` chỉ kiểm tra `['attendance.face_checkin', 'attendance.read.department', 'attendance.adjust']` (không có `attendance.read.self`). Nếu Admin gỡ `attendance.face_checkin` của Employee, Employee bị chặn truy cập lịch sử chấm công cá nhân dù vẫn có `attendance.read.self`.
- **File & vị trí code:** `backend/app/api/routes.py` (L10–157), `frontend/src/config/navigation.ts` (L131–352).
- **Hướng sửa đề xuất:** Đồng bộ đủ `18` màn hình giữa `routes.py` và `navigation.ts`; bổ sung `attendance.read.self` vào `anyPermissions` của màn hình `attendance` (hoặc giữ `allowedRoles` rõ ràng để không làm Executive thấy nhầm menu `/attendance`).

#### `[BUG-07] [P2]` `EmployeesPage.tsx` ép `form.role` về `'employee'` khi mở modal sửa tài khoản `admin`/`executive`
- **Mô tả:** Dòng `role: (emp.role === 'hr' || emp.role === 'manager' ? emp.role : 'employee')` sẽ âm thầm đổi giá trị form thành `'employee'` nếu người có quyền `role.manage` + `employee.manage` mở sửa một tài khoản `admin`/`executive`.
- **File & vị trí code:** `frontend/src/pages/EmployeesPage.tsx` (L152, L480–488).
- **Hướng sửa đề xuất:** Lưu đúng `emp.role` thực tế vào form state và chỉ cho phép sửa trường `role` khi người dùng có quyền tương ứng.

#### `[GAP-08] [P2]` Giao diện `/admin/rag` chưa kết nối 3 API RAG Phase 2 đã triển khai ở Backend
- **Mô tả:** Backend đã cung cấp `POST /api/rag/documents/upload` (upload file PDF/DOCX/TXT/MD thật), `GET /api/rag/documents/{doc_id}/chunks` và `POST /api/rag/documents/{doc_id}/archive`, nhưng `RagKnowledgePage.tsx` hiện chỉ gọi `POST /api/rag/documents` (dán text JSON), `reindex` và `DELETE`.
- **File & vị trí code:** `frontend/src/pages/RagKnowledgePage.tsx` (L54–183), `backend/app/api/system_admin.py` (L514–609).
- **Hướng sửa đề xuất:** Bổ sung chế độ upload file PDF/DOCX/TXT/MD, nút *"Xem chunks"* và nút *"Lưu trữ (Archive)"* trên `RagKnowledgePage.tsx`.

---

### 3. Mức độ P3 (Tối ưu, đồng bộ kỹ thuật & cải thiện UX)

#### `[BUG-06] [P3]` `sync_user_role_mapping()` âm thầm `return` khi `role_code` không tồn tại trong bảng `roles`
- **File & vị trí code:** `backend/app/core/security.py` (L235–236).
- **Ảnh hưởng:** Nếu bảng `roles` chưa seed đủ 5 vai trò, `user_roles` sẽ bị bỏ qua đồng bộ mà không có log cảnh báo.
- **Hướng sửa đề xuất:** Ghi `logger.warning(...)` rõ ràng (hoặc raise `ValueError`) khi bảng `roles` tồn tại nhưng không tìm thấy `role_code`.

#### `[OPT-01] [P3]` Giá trị mặc định trong `system_settings` còn sót thông số cũ từ trước Phase 2/3
- **Mô tả:** Trên cả `permissions.py` (L170–175) và live Supabase `public.system_settings`, các khóa cấu hình đang lưu `ai.provider = "hybrid_sql_guard"`, `ai.model_name = "gpt-4o-mini"`, `embedding.model_name = "text-embedding-3-small"`, trong khi hệ thống Phase 2–3 đang ưu tiên `gemini-2.5-flash` và `local_tfidf_svd_256`.
- **File & vị trí code:** `backend/app/core/permissions.py` (L169–176), `frontend/src/pages/SystemConfigPage.tsx`.
- **Hướng sửa đề xuất:** Cập nhật seed mặc định về `ai.provider = "gemini"`, `ai.model_name = "gemini-2.5-flash"`, `embedding.model_name = "local_tfidf_svd_256"` (và chuẩn hóa mô tả tiếng Việt trên `SystemConfigPage`).

#### `[OPT-02] [P3]` Trải nghiệm bảng `EmployeesPage`, ô tìm kiếm Mobile và URL sau khi đăng xuất
- **Mô tả:** Quan sát trực tiếp từ Live Browser Audit:
  1. Ở Desktop `1440×900` khi sidebar mở rộng, bảng nhân viên rộng `1206.5px` làm nút `"Ngừng HĐ"` ở cột cuối bị khuất nhẹ, phải cuộn ngang bên trong wrapper.
  2. Ở Mobile `390×844`, ô search trong `FilterBar` thu hẹp còn `100.4px` làm chữ placeholder bị cắt thành `"Tìm theo"`.
  3. Khi đăng xuất từ `/admin/employees`, `AppRoutes` hiển thị `LoginPage` inline nhưng thanh địa chỉ vẫn giữ nguyên `/admin/employees`.
- **File & vị trí code:** `frontend/src/pages/EmployeesPage.tsx`, `frontend/src/components/ui/FilterBar.tsx`, `frontend/src/context/AuthContext.tsx` / `frontend/src/App.tsx`.
- **Hướng sửa đề xuất:** Thu gọn padding/độ rộng cột bảng `EmployeesPage` cho khớp Desktop `1440px`; cho input tìm kiếm của `FilterBar` chiếm `w-full` trên Mobile (`flex-col sm:flex-row`); điều hướng về `/` sau `logout()`.

#### `[OPT-03] [P3]` Kiểm soát các Backend API chưa được Frontend gọi & dọn cảnh báo test
- **Danh sách API Backend chưa nối Frontend (ngoài Nhóm 1/2):**
  - `POST /api/rag/documents/upload`, `GET /api/rag/documents/{doc_id}/chunks`, `POST /api/rag/documents/{doc_id}/archive` *(xem `GAP-08`)*.
  - `POST /api/rag/search`, `GET /api/meta/sitemap`, `GET /api/employees/{employee_id}`, `GET /api/attendance/{record_id}`, `GET /api/assistant/history` *(legacy endpoint sau Phase 3/4)*.
- **Ghi chú dữ liệu demo:** Kiểm tra toàn bộ source xác nhận `DemoAccountsPanel.tsx` khóa chặt bằng `if (!import.meta.env.DEV) return null;` (0 mật khẩu hardcode trong frontend), `seed.py` và `migrations.py` khóa chặt `APP_ENV=production`, `config.py` từ chối khởi động production với JWT secret mặc định — **không rò rỉ dữ liệu demo vào luồng production**.

---

## PHẦN D – KẾT QUẢ KIỂM THỬ THỰC TẾ TRONG ĐỢT AUDIT

| Bộ kiểm thử | Lệnh / Phương pháp chạy thực tế | Kết quả | Thời gian / Ghi chú |
| --- | --- | :---: | --- |
| **1. Backend Pytest** | `cd backend && python -m pytest -v` | **113 / 113 PASS** (0 FAIL) | `69.49s` — gồm RBAC 5 roles (`7`), RBAC completion (`5`), Security audit fixes (`7`), Security review (`7`), AI & SQL Guard (`3`), Phase 1 (`6`), Phase 2 (`6`), Phase 3 (`36`), Anomalies (`4`), Operations/Import (`6`), Reports (`2`), Postgres compat (`5`), QA bugfixes (`8`), Auth/Seed/Smoke (`11`). |
| **2. Frontend Vitest** | `cd frontend && npx vitest run --pool=forks --poolOptions.forks.minForks=1 --poolOptions.forks.maxForks=1` | **48 / 48 PASS** (6/6 files) | `21.29s` — `AssistantPage.test.tsx` (10), `BusinessEvidence.test.tsx` (11), `Bugfixes.test.tsx` (8), `AppShell.test.tsx` (7), `LoginPage.test.tsx` (6), `RbacCompletion.test.tsx` (6). |
| **3. TypeScript & Production Build** | `cd frontend && npm run build` (`tsc -b && vite build`) | **PASS** (0 lỗi TS/build) | `8.14s` — đóng gói đầy đủ 30 chunks, `AssistantPage` `45.23 kB` (gzip `13.67 kB`). |
| **4. Live Supabase PostgreSQL Audit (Read-Only)** | Truy vấn `SELECT` chỉ đọc trực tiếp tới Supabase | **PASS (schema & RBAC) · GAP ở `notifications`** | `29/29` bảng bật RLS, `role_permissions` khớp 100%, `user_roles` 0 lệch, `29/29` chunks RAG có vector; `public.notifications` có `0` bản ghi. |
| **5. Live 5-Role API & RBAC Audit (Read-Only)** | Chạy `run_gap_audit_live.py` trực tiếp lên `http://127.0.0.1:8000/api` với đủ 5 tài khoản | **15 / 15 probes hoàn tất** | `69.09s` — Xác nhận: unauth `401`, Admin bị chặn `403` trên `12/12` API HR/AI, Employee bị chặn `403` ngoài `NV007`, Manager bị chặn `403` toàn bộ `DEPT_TECH`, HR bị chặn `403` tạo/nâng `admin`/`executive` & toàn bộ API kỹ thuật, Executive chỉ đọc `can_edit=false` & chặn `403` mọi ghi, Last Admin chặn `400` tự khóa/hạ quyền; xác nhận thực tế `/employees/next-id` (`404`), `/employees/managers` (`404`), `POST /employees` thiếu ID (`422`), `0` route notifications. |
| **6. AI Regression (Group 4)** | Pytest AI suites (`51` tests) + Vitest `AssistantPage` (`10` tests) + Live API Admin/Exec checks | **PASS (0 regression)** | SQL Guard v2, RAG citations, Hybrid + Fact Verifier, Multi-turn, 5-role AI isolation và Analytics/Charts giữ nguyên độ ổn định 100%. |
| **7. Live Browser E2E & Responsive (Read-Only)** | Kiểm thử trình duyệt thật tại origin xác thực bởi host `http://127.0.0.1:5173` (HR + Manager trên `/dashboard`, `/anomalies`, `/admin/employees`; Desktop `1440×900`, Tablet `820×1180`, Mobile `390×844`) | **Hoàn tất — 0 lỗi console, 0 lỗi API 5xx** | Xác nhận trực quan: Bell icon không có badge & nhảy thẳng `/anomalies`; Modal *"Thêm hồ sơ nhân viên mới"* dùng nhập tay `Mã nhân viên *` và `Mã quản lý trực tiếp`, không gợi ý `role`; Manager chỉ thấy `16` NV Phòng Kinh doanh ở chế độ chỉ xem; không tràn ngang tài liệu ở Tablet/Mobile (nhưng ghi nhận bảng Desktop rộng `1206.5px` và ô search Mobile hẹp `100.4px`). |

---

## PHẦN E – DANH SÁCH VIỆC CẦN LÀM (THEO THỨ TỰ ƯU TIÊN & PHỤ THUỘC KỸ THUẬT)

### Đợt 1 – Bắt buộc trước khi release (Ưu tiên cao nhất: Bảo mật P1)
1. **[P1 · `BUG-01`]** Xây dựng bộ tính phạm vi động `role ∩ permissions` thống nhất cho `attendance`, `leave`, `anomaly`, `employee`; áp dụng cho `GET /api/employees/{id}`, `GET /api/attendance`, `GET /api/leaves`, `GET /api/anomalies` và kiểm tra `allow_manager_employee_read`.
2. **[P1 · `BUG-02`]** Siết chặt `PATCH /api/employees/{employee_id}` để chặn HR chỉnh sửa trái phép hồ sơ tài khoản `admin`/`executive` (đồng bộ với khóa UI `"Được bảo vệ"`).
3. **[P2 · `BUG-03`, `BUG-05`, `BUG-07`]** Gắn `require_permissions("profile.read.self" / "profile.update.self")` ở `auth.py`; đồng bộ `routes.py` với `navigation.ts` (`18` màn hình + `attendance.read.self`); sửa lỗi ép `role` ở `EmployeesPage.tsx:152`.
4. Viết bổ sung Pytest + Vitest hồi quy cho toàn bộ Đợt 1.

### Đợt 2 – Hoàn thiện Nhóm 1 (Quản lý nhân viên thông minh)
5. **[P2 · `GAP-01`, `BUG-04`]** Tạo `GET /api/employees/next-id` (đặt trước `/employees/{employee_id}`), cho phép `employee_id` tùy chọn ở `POST /api/employees` kèm tự sinh `NVxxx` nguyên tử + bọc transaction & bắt `DB_INTEGRITY_ERRORS` → `409`.
6. **[P2 · `GAP-03`, `GAP-04`]** Tạo `GET /api/employees/managers` (đặt trước `/employees/{employee_id}`), bổ sung `CHECK (manager_id IS NULL OR manager_id <> employee_id)` cho SQLite `schema.sql` và kiểm tra tự quản lý ở `POST /api/employees`.
7. **[P2 · `GAP-02`, `GAP-03`]** Nâng cấp modal `EmployeesPage.tsx`: tự nạp mã `NVxxx`, đổi nhãn *"Chức danh công việc"* & *"Nhóm quyền truy cập"*, gợi ý `role` theo chức danh, thay ô nhập tay `manager_id` bằng dropdown hiển thị Tên · Mã NV · Chức danh (tự chọn trưởng phòng theo phòng ban, gợi ý Executive khi tạo Manager, loại trừ bản thân).
8. Viết bổ sung Pytest (kể cả concurrency & duplicate email) và Vitest cho `EmployeesPage`.

### Đợt 3 – Triển khai đầy đủ Nhóm 2 (Trung tâm thông báo Full-Stack)
9. **[P2 · `GAP-05`]** Chuẩn hóa schema `notifications` đồng bộ trên cả SQLite (`schema.sql` + `migrations.py`) và Supabase PostgreSQL (`dedup_key` + unique index chống trùng + index phân trang `(user_id, created_at DESC)`).
10. **[P2 · `GAP-06`]** Xây dựng `backend/app/services/notification_service.py` và router `backend/app/api/notifications.py` (phân trang, đếm chưa đọc, đánh dấu đã đọc, đánh dấu tất cả đã đọc, cô lập tuyệt đối theo `user_id`, phân phối chuẩn 5 vai trò + chống trùng); gắn sự kiện vào `operations.py` (tạo/duyệt/từ chối/hủy đơn nghỉ, chỉnh chấm công), `anomalies.py` (R1–R8), `admin.py` (tạo tài khoản).
11. **[P2 · `GAP-07`]** Xây dựng `NotificationCenter.tsx` thay cho link tĩnh `Bell` trong `AppShell.tsx` (hiển thị cho cả 5 vai trò, badge chưa đọc, dropdown, mark read / mark all read, responsive Desktop/Tablet/Mobile) và bổ sung deep-link `/leaves/:requestId` ở `LeavesPage.tsx`.
12. Viết bổ sung Pytest (cô lập quyền đọc chéo tài khoản, phân phối 5 vai trò, chống trùng) + Vitest + Live Browser E2E cho Trung tâm thông báo.

### Đợt 4 – Hoàn thiện kết nối & tối ưu UX (P2/P3)
13. **[P2 · `GAP-08`]** Kết nối upload file PDF/DOCX/TXT/MD (`/rag/documents/upload`), xem chunks và lưu trữ tài liệu trên `RagKnowledgePage.tsx`.
14. **[P3 · `BUG-06`, `OPT-01`, `OPT-02`]** Thêm cảnh báo ở `sync_user_role_mapping()`, đồng bộ mặc định `system_settings` về Gemini 2.5 Flash, tối ưu độ rộng bảng `EmployeesPage` Desktop + `FilterBar` Mobile + điều hướng `/` khi đăng xuất.

---

## PHẦN F – KẾT LUẬN NGHIỆM THU

### Kết luận chính thức: **NOT READY** *(chưa sẵn sàng phát hành đủ 4 nhóm chức năng trong phạm vi audit)*

**Lý do minh bạch:**
- Các phân hệ lõi vận hành chấm công, đơn nghỉ phép, cảnh báo R1–R8, báo cáo PDF/Excel và toàn bộ **Nhóm 4 (Hybrid AI SQL Guard + RAG Phase 1–4)** đều đã ổn định trên Supabase PostgreSQL thật (`113/113` Backend Pytest, `48/48` Frontend Vitest, Production Build PASS, 0 lỗi P0, 0 regression).
- Tuy nhiên, đối chiếu trực tiếp với phạm vi nghiệm thu 4 nhóm, hệ thống **chưa đủ điều kiện phát hành (`NOT READY`)** vì còn:
  1. **02 lỗi P1 về bảo mật/phân quyền RBAC** (`BUG-01` bỏ qua thu hẹp quyền động ở một số endpoint đọc; `BUG-02` HR vẫn PATCH được trường ngoài `role/status` của tài khoản Admin/Executive qua API trực tiếp).
  2. **Nhóm 2 (Trung tâm thông báo)** đang ở trạng thái **`NOT IMPLEMENTED`** ở toàn bộ SQLite, Backend (`notification_service.py` + APIs) và Frontend (icon Bell chỉ là link tĩnh tới `/anomalies`).
  3. **Nhóm 1 (Quản lý nhân viên)** còn thiếu các hạng mục bắt buộc: tự sinh mã `NVxxx` (`/employees/next-id`, chống trùng đồng thời, backend fallback), gợi ý `role` theo chức danh, và dropdown quản lý trực tiếp thông minh (`/employees/managers`).

---

*Báo cáo kết thúc tại đây theo đúng nguyên tắc AUDIT. Không có tệp mã nguồn ứng dụng nào bị chỉnh sửa và không có dữ liệu thật nào bị thay đổi trên Supabase PostgreSQL.*
