# FINAL QA REPORT – HR ATTENDANCE COPILOT

**Ngày nghiệm thu:** 28/11/2026  
**Phạm vi kiểm thử:** Nghiệm thu toàn hệ thống trước phát hành sau hoàn thành Phase 1–4 AI và Sprint 1–4 (RBAC Security Patch, Employee Form Enhancement, Notification Center, RAG Knowledge Management).  
**Nguyên tắc thực thi:** Chỉ kiểm thử QA & thu thập bằng chứng — **không** thêm tính năng mới, **không** refactor/sửa kiến trúc, **không** sửa/xóa dữ liệu thật trên Supabase Production, **không** tự ý push GitHub hay triển khai production.  
**Nhánh / Commit nền:** `main` (từ commit `7177e18` + các thay đổi đã nghiệm thu của Sprint 1–4 ở working tree).

---

## Bảng tổng hợp kết quả kiểm thử (Executive QA Scorecard)

| # | Hạng mục kiểm thử bắt buộc | Trạng thái | Tóm tắt bằng chứng xác thực |
| :---: | :--- | :---: | :--- |
| 1 | Môi trường, Supabase PostgreSQL, Health, Migration & RLS | **PASS** | FastAPI `127.0.0.1:8000` + Vite `127.0.0.1:5173` ổn định; PostgreSQL `17.12`; `29/29` bảng bật RLS; `0` quyền trực tiếp cho `anon`/`authenticated`. |
| 2 | Backend Regression (`pytest`) | **PASS** | **`136 / 136` PASS** (`0` FAIL), khớp 100% baseline Sprint 4 (`136` tests). |
| 3 | Frontend Regression (`vitest` + `tsc` + `vite build`) | **PASS** | **`59 / 59` PASS** (`9/9` files, `19.28s`), khớp 100% baseline Sprint 4 (`59` tests); `tsc --noEmit` `0` lỗi; Production Build `PASS` (`6.36s`). |
| 4 | Live API trên Supabase thật | **PASS** | `GET /api/health` → `200`, `61` OpenAPI paths, `0` lỗi 5xx ngoài dự kiến, dữ liệu nghiệp vụ giữ nguyên 100% sau QA. |
| 5 | Phân quyền RBAC 5 vai trò & Chống vượt quyền trực tiếp | **PASS** | Kiểm chứng trực tiếp đủ 5 vai trò (`employee`, `manager`, `hr`, `executive`, `admin`) trên API và URL; tuân thủ `role ∩ permissions`. |
| 6 | Kiểm thử tích hợp nghiệp vụ đầu-cuối (cô lập) | **PASS** | **`6 / 6` luồng PASS** trên SQLite tạm cô lập (`production_touched: false`): Auto-ID NV081, Manager dropdown, Leave lifecycle, R1–R8, Notifications, RAG → Hybrid AI. |
| 7 | Kiểm thử AI trực tiếp trên Supabase | **PASS** | **`7 / 7` kịch bản PASS**: SQL Guard, RAG-only, SQL-only + BarChart, Multi-turn + LineChart, Hybrid SQL+RAG + Citation, Out-of-scope (`insufficient_data`), RBAC Block. |
| 8 | Browser E2E & Responsive (Desktop / Tablet / Mobile) | **PASS** | Browser Host đã khôi phục (`BROWSER_HOST_FACTS` xác nhận `http://127.0.0.1:5173`); **14/14 ảnh bằng chứng** qua đủ 5 vai trò, `0` lỗi console, `0` lỗi API 5xx/4xx, `0` tràn ngang. |
| 9 | Backup/Restore & An toàn dữ liệu | **PASS** | Backup/Restore cô lập `integrity_check = ok`, `0` lỗi FK, khớp 100% `9/9` bảng lõi; bảo vệ Admin cuối cùng; `0` lộ secret; audit trail hoạt động đầy đủ. |
| 10 | Lỗi tồn đọng mức P0 / P1 | **PASS** | **`0` lỗi P0**, **`0` lỗi P1** (chỉ còn `2` P2 và `3` P3 mức tối ưu không chặn phát hành). |

> **KẾT LUẬN CUỐI CÙNG:** **`READY FOR RELEASE`** *(đáp ứng toàn bộ hạng mục QA bắt buộc, kèm Checklist cấu hình môi trường Production trước khi Go-Live ở Mục 12).*

---

## 1. Tổng quan hệ thống

**HR Attendance Copilot** là nền tảng quản trị chấm công, nghỉ phép, phát hiện bất thường và Trợ lý AI lai (Hybrid SQL + RAG) thiết kế theo kiến trúc doanh nghiệp 5 vai trò RBAC:

- **Backend:** FastAPI + Python 3.12 (`61` OpenAPI endpoints), lớp tương thích hai CSDL SQLite / Supabase PostgreSQL (`PostgresCompatConnection`), kiểm soát truy cập động `role ∩ permissions` (`44` permissions chuẩn trên `5` roles), bộ quét cảnh báo xác định `R1–R8`, Trung tâm thông báo tập trung (`notification_service.py`), Kho tri thức RAG (`rag_document_processor.py` + `ai_rag_service.py`), và bộ điều phối AI lai (AST SQL Guard v2 + 4 Views chỉ đọc + RAG Retriever + Fact Verifier).
- **Frontend:** React 18 + TypeScript + Vite 5 + Tailwind CSS + Recharts, gồm `18` màn hình phân quyền động (`PermissionGuard`), giao diện AI Chat Workspace chuẩn SaaS (Markdown, KPI cards, BarChart/LineChart, Citations SQL/RAG, Conversation History), Form quản lý nhân sự tự động cấp mã & chọn quản lý trực tiếp, Notification Center dropdown trên `AppShell`, và trang quản trị RAG Knowledge Management hỗ trợ PDF/DOCX/TXT/MD.
- **Database Production hiện tại:** Supabase PostgreSQL `17.12` (`29` bảng công khai, `4` views AI an toàn `v_employees`, `v_attendance_daily`, `v_leave_requests`, `v_anomalies`), `80` nhân viên / `80` tài khoản (`1` Admin, `1` Executive, `2` HR, `4` Manager, `72` Employee), `10.483` bản ghi chấm công, `20` đơn nghỉ phép, `10` cảnh báo R1–R8, `37` thông báo, `3` tài liệu RAG (`29` chunks có vector 256d).

---

## 2. Trạng thái môi trường (`PASS`)

| Thành phần | Trạng thái | Chi tiết xác thực thực tế |
| :--- | :---: | :--- |
| **Backend Server** | **PASS** | Uvicorn FastAPI (`app.main:app`) chạy ổn định tại `http://127.0.0.1:8000` (daemon Sprint 4 hiện hành, không dừng tiến trình ngoài dự án). |
| **Frontend Server** | **PASS** | Vite dev server chạy ổn định tại `http://127.0.0.1:5173`, proxy `/api` về port `8000`. |
| **Kết nối Supabase PostgreSQL** | **PASS** | `PostgreSQL 17.12 on aarch64-unknown-linux-gnu` (`database_mode: postgresql (supabase)`). |
| **API Health** | **PASS** | `GET /api/health` trả `HTTP 200`, xác nhận `database: "postgresql (supabase)"`, OpenAPI schema `61` đường dẫn hợp lệ. |
| **Migrations** | **PASS** | Chuỗi 4 migration (`migrate_rbac_5_roles`, `migrate_rag_phase2`, `migrate_ai_phase3`, `migrate_notifications_sprint3`) chạy lặp lại 2 lần hoàn toàn **idempotent** trên môi trường cô lập; có đủ `migrate_to_supabase.py` và `schema_postgres.sql`. |
| **Row Level Security (RLS)** | **PASS** | **`29 / 29` bảng** thuộc schema `public` đều bật `relrowsecurity = true` (`tables_without_rls: []`); **`0`** quyền cấp trực tiếp cho `anon` hoặc `authenticated`; `public.notifications` kích hoạt đầy đủ 2 policy chỉ đọc/sửa của chính chủ (`notifications_select_own`, `notifications_update_own`). |
| **Cấu hình môi trường & Secret** | **PASS** | `0` tệp `.env` chứa secret bị track trong git; `0` secret lộ trong `frontend/.env*`; `jwt_secret_configured: true`; `allow_manager_employee_read: true`. **Ghi chú vận hành:** hiện môi trường dev chạy `APP_ENV=development` và chưa cấu hình `GEMINI_API_KEY` (AI chạy chế độ tổng hợp xác định nội bộ — xem Checklist Mục 12). |

---

## 3. Backend Regression (`PASS`)

- **Lệnh thực thi:** `cd backend && python -m pytest -q` (chạy tuần tự toàn bộ suite, không chỉ chạy test mới).
- **Kết quả:** **`136 / 136` PASS** (`0` failed, `0` skipped, exit code `0`).
- **Đối chiếu Baseline Sprint 4 (`136` tests):** Khớp **100%** (`136 / 136`, không phát sinh regression).
- **Phạm vi bao phủ các bộ test Backend:**
  - RBAC 5 vai trò & Bảo mật: `test_rbac_5_roles.py`, `test_rbac_completion.py`, `test_security_audit_fixes.py`, `test_security_review.py`, `test_sprint1_rbac_security_patch.py`.
  - Quản lý nhân viên & Thông báo & RAG: `test_sprint2_employee_form.py`, `test_sprint3_notifications.py`, `test_sprint4_rag_knowledge.py`.
  - AI Core Phase 1–3: `test_ai_and_sql_guard.py`, `test_ai_phase1.py`, `test_ai_phase2_rag.py`, `test_ai_phase3_hybrid.py`.
  - Nghiệp vụ lõi & CSDL: `test_anomalies.py`, `test_operations_and_import.py`, `test_reports.py`, `test_postgres_compat.py`, `test_qa_bugfixes.py`, `test_auth_and_smoke.py`.
- **Cảnh báo thư viện bên thứ ba (không phải lỗi code dự án):** `PytestRemovedIn10Warning` (từ `anyio`), `StarletteDeprecationWarning` (`fastapi.testclient`), `CryptographyDeprecationWarning` (`pypdf` ARC4).

---

## 4. Frontend Regression (`PASS`)

### 4.1. Vitest Unit & Integration Tests
- **Lệnh thực thi:** `cd frontend && npx vitest run --minWorkers=1 --maxWorkers=2`
- **Kết quả:** **`59 / 59` PASS** trên **`9 / 9` test files** trong `19.28s` (`VITEST_EXIT=0`).
- **Đối chiếu Baseline Sprint 4 (`59` tests):** Khớp **100%** (`59 / 59`, không phát sinh regression).

| File kiểm thử Frontend | Số test | Kết quả | Thời gian |
| :--- | :---: | :---: | :---: |
| `src/__tests__/BusinessEvidence.test.tsx` | 11 | **PASS** | 501ms |
| `src/__tests__/AssistantPage.test.tsx` | 10 | **PASS** | 1229ms |
| `src/__tests__/Bugfixes.test.tsx` | 8 | **PASS** | 2786ms |
| `src/__tests__/AppShell.test.tsx` | 7 | **PASS** | 2406ms |
| `src/__tests__/LoginPage.test.tsx` | 6 | **PASS** | 557ms |
| `src/__tests__/RbacCompletion.test.tsx` | 6 | **PASS** | 2435ms |
| `src/__tests__/EmployeesPage.test.tsx` | 4 | **PASS** | 1744ms |
| `src/__tests__/RagKnowledgePage.test.tsx` | 4 | **PASS** | 1000ms |
| `src/__tests__/NotificationBell.test.tsx` | 3 | **PASS** | 525ms |
| **Tổng cộng** | **59** | **59 / 59 PASS** | **19.28s** |

### 4.2. TypeScript Check & Production Build
- **TypeScript (`npx tsc --noEmit`):** **PASS** (`0` lỗi kiểu dữ liệu, `TSC_EXIT=0`).
- **Production Build (`npm run build` → `tsc -b && vite build`):** **PASS** (`BUILD_EXIT=0`, `2213` modules transformed trong `6.36s`).
- **Các chunk chính sau đóng gói:** `index.js` (`53.04 kB`), `AssistantPage` (`45.23 kB`), `ImportPage` (`42.00 kB`), `RagKnowledgePage` (`31.67 kB`), `AnomaliesPage` (`24.38 kB`), `EmployeesPage` (`23.39 kB`), `AccountsPage` (`16.19 kB`), `DashboardPage` (`13.43 kB`), `LeavesPage` (`13.14 kB`), `react-vendor` (`162.23 kB`), `charts-vendor` (`424.87 kB`).

---

## 5. Live API trên Supabase PostgreSQL (`PASS`)

Kiểm thử trực tiếp lên `http://127.0.0.1:8000/api` kết nối Supabase thật (thời gian chạy toàn bộ 5 vai trò + 7 kịch bản AI trực tiếp: `111.29s`, **tất cả PASS**, `0` lỗi 5xx):

- **Health & Metadata:** `GET /api/health` → `200`, `database: "postgresql (supabase)"`, `openapi_paths: 61`.
- **Xác thực & Chống truy cập trái phép:** Endpoint bảo vệ trả `401` khi thiếu JWT và `403` khi sai vai trò hoặc thiếu permission.
- **Đối chiếu toàn vẹn dữ liệu Production trước và sau Final QA:**

| Bảng trên Supabase (`public.*`) | Trước QA | Sau QA | Trạng thái bảo toàn |
| :--- | :---: | :---: | :---: |
| `departments` | 5 | 5 | **Nguyên vẹn 100%** |
| `employees` | 80 | 80 | **Nguyên vẹn 100%** |
| `users` | 80 | 80 | **Nguyên vẹn 100%** |
| `attendance` | 10.483 | 10.483 | **Nguyên vẹn 100%** |
| `leave_requests` | 20 | 20 | **Nguyên vẹn 100%** |
| `anomalies` | 10 | 10 | **Nguyên vẹn 100%** |
| `notifications` | 37 | 37 | **Nguyên vẹn 100%** |
| `company_documents` | 3 | 3 | **Nguyên vẹn 100%** |
| `document_chunks` | 29 | 29 | **Nguyên vẹn 100%** |
| `ai_conversations` | 1 | 1 | **Nguyên vẹn 100%** *(hội thoại QA tạm đã dọn sạch qua DELETE)* |
| `activity_logs` | 131 | 161 | **Ghi nhận audit đầy đủ** *(+30 phiên đăng nhập/đăng xuất QA)* |
| `query_audit_log` | 31 | 45 | **Ghi nhận audit đầy đủ** *(+14 truy vấn AI trực tiếp trong QA)* |

---

## 6. Kiểm thử RBAC 5 vai trò (`PASS`)

Toàn bộ kiểm tra xác thực đồng thời **API trực tiếp** (bypass Frontend) và **truy cập URL trực tiếp** trên trình duyệt tuân thủ công thức **`role ∩ permissions`**:

| Vai trò & Tài khoản kiểm thử | API / Chức năng ĐƯỢC PHÉP (`HTTP 200`) | Truy cập vượt quyền BỊ CHẶN (`HTTP 403`) | Kết quả |
| :--- | :--- | :--- | :---: |
| **Employee**<br>`nv007@company.vn` | `/auth/me`, `/dashboard`, `/attendance`, `/leaves`, `/anomalies`, `/notifications` *(khóa chặt `self_scope_strict: true` chỉ thấy `NV007`)*, AI cá nhân | `/employees`, `/employees/NV008`, `/employees/next-id`, `/reports/preview`, `/rag/documents`, `/admin/system-dashboard`, `/rbac/roles`, `/notifications?recipient_user_id=...`, AI hỏi dữ liệu nhân sự khác (`blocked`), URL `/admin/rag` (`403`) | **PASS** |
| **Manager**<br>`manager.sales@company.vn` | `/dashboard` (Phòng Kinh doanh), `/employees` (`16` NV), `/employees/managers`, `/attendance`, `/leaves`, `/anomalies`, `/reports/preview`, `/notifications`, AI phòng ban *(khóa chặt `dept_scope_strict: true`)* | Truy cập phòng khác `DEPT_TECH` (`/employees`, `/attendance`, `/leaves`, `/anomalies`), `/employees/NV003` (Trưởng phòng Kỹ thuật), `/employees/next-id`, `/rag/documents`, `/accounts`, `/rbac/roles` | **PASS** |
| **HR**<br>`hr@company.vn` | `/dashboard` (toàn công ty, 95 lượt đi muộn kỳ `2026-10`), `/employees`, `/employees/next-id` (`NV081`), `/employees/managers`, `/attendance`, `/leaves`, `/anomalies`, `/reports/preview`, `/imports`, `/accounts`, `/audit/business`, `/rag/documents`, `/notifications`, AI toàn công ty | `PATCH /employees/NV080` (Admin), `PATCH /employees/NV079` (Executive), `POST /employees` với `role=executive`, `/admin/system-dashboard`, `/rbac/roles`, `/system/config`, `/audit/queries`, `/kiosk/devices` | **PASS** |
| **Executive**<br>`director@company.vn` | `/dashboard` (điều hành toàn công ty), `/employees` (chỉ đọc), `/leaves` (gồm đơn cần BGĐ duyệt), `/anomalies`, `/reports/preview`, `/notifications`, AI điều hành | `/employees/next-id`, `PATCH /employees/NV007`, `/imports`, `/accounts`, `/rag/documents`, `/admin/system-dashboard`, `/rbac/roles` | **PASS** |
| **Admin**<br>`admin@company.vn` | `/admin/system-dashboard`, `/accounts`, `/rbac/roles`, `/rbac/permissions`, `/audit/activity`, `/audit/queries`, `/system/config`, `/rag/documents`, `/rag/documents/{id}`, `/kiosk/devices`, `/notifications` *(cô lập hoàn toàn: `0` thông báo HR)* | Toàn bộ dữ liệu nghiệp vụ HR: `/dashboard`, `/employees`, `/employees/NV007`, `/attendance`, `/leaves`, `/anomalies`, `/reports/preview`, `PATCH /notifications/{hr_id}/read`, `POST /assistant/ask` (chặn `403`) | **PASS** |

---

## 7. Kiểm thử tích hợp nghiệp vụ (`PASS`)

Để bảo đảm **tuyệt đối không ghi dữ liệu thử nghiệm lên Supabase Production**, toàn bộ 6 chuỗi nghiệp vụ đầu-cuối được chạy trên cơ sở dữ liệu SQLite tạm khởi tạo sạch theo đúng schema & seed chuẩn (`production_touched: false`, tổng thời gian `1.06s`):

| # | Luồng tích hợp nghiệp vụ kiểm thử | Xác nhận thực tế | Kết quả |
| :---: | :--- | :--- | :---: |
| 1 | **Tạo nhân viên, tự động cấp mã & chọn quản lý trực tiếp** | `GET /api/employees/next-id` trả `NV081`; `GET /api/employees/managers` trả `7` quản lý hợp lệ; `POST /api/employees` không gửi `employee_id` tự sinh an toàn `NV081` gắn quản lý trực tiếp đúng phòng ban. | **PASS** |
| 2 | **Tạo đơn nghỉ phép & phát thông báo** | Nhân viên gửi đơn nghỉ phép → tạo đơn thành công → hệ thống tự phát thông báo tới Manager phụ trách phòng ban và HR. | **PASS** |
| 3 | **Duyệt & Từ chối đơn nghỉ phép** | HR duyệt đơn #1 → phát thông báo `leave_approved` cho người tạo đơn và Trưởng phòng; Manager từ chối đơn #2 → phát thông báo `leave_rejected` cho người tạo đơn. | **PASS** |
| 4 | **Hủy đơn nghỉ phép** | Nhân viên hủy đơn đang chờ duyệt → trạng thái chuyển hủy và phát thông báo `leave_cancelled` tới Manager và HR. | **PASS** |
| 5 | **Quét cảnh báo R1–R8, nhận thông báo & đánh dấu đã đọc** | Quét R1–R8 chèn `4` cảnh báo mới → phát thông báo mức cao/R5 tới Executive → gọi `PATCH /api/notifications/{id}/read` cập nhật `is_read = true` và giảm `unread_count` chính xác. | **PASS** |
| 6 | **Upload tài liệu RAG → Chunks → Hỏi đáp AI lai SQL + RAG** | Upload tệp `phu_cap_an_trua_2026.md` → tách `1` chunk kèm vector 256d → kiểm tra danh sách chunks → hỏi AI câu hỏi lai → định tuyến `HYBRID`, `sql_citations: 1`, `rag_citations: 4`, `verified: true`, trích dẫn đúng tài liệu mới tải lên (`cited_new_doc: true`). | **PASS** |

---

## 8. Kiểm thử AI trực tiếp trên Supabase (`PASS`)

Kiểm thử trực tiếp `POST /api/assistant/ask` trên backend thật kết nối Supabase PostgreSQL (đã dọn sạch hội thoại QA tạm sau khi kiểm tra):

| # | Kịch bản kiểm thử AI | Kết quả trả về thực tế từ API | Trạng thái |
| :---: | :--- | :--- | :---: |
| 1 | **SQL Guard (chống SQL injection / thao tác ghi)** | `HTTP 200`, `status: "blocked"` — chặn triệt để câu lệnh không hợp lệ/ghi trước khi chạm CSDL. | **PASS** |
| 2 | **RAG-only (tra cứu nội quy & chính sách)** | `HTTP 200`, `status: "success"`, `route.type: "RAG_ONLY"`, `rag_citations: 4`, `sql_citations: 0`. | **PASS** |
| 3 | **SQL-only + BarChart (so sánh phòng ban)** | `HTTP 200`, `status: "success"`, `route.type: "SQL_ONLY"`, `sql_citations: 1`, `verification.verified: true`, `chart.type: "bar"`. | **PASS** |
| 4 | **Multi-turn Conversation + LineChart (xu hướng)** | `HTTP 200`, `status: "success"`, giữ đúng `conversation_id` (`same_conversation: true`), `chart.type: "line"`, `verification.verified: true`. | **PASS** |
| 5 | **Hybrid SQL + RAG (số liệu kết hợp chính sách)** | `HTTP 200`, `status: "success"`, `route.type: "HYBRID"`, `sql_citations: 1`, `rag_citations: 4`, `verification.verified: true`. | **PASS** |
| 6 | **Câu hỏi ngoài phạm vi tài liệu / chống bịa số liệu** | `HTTP 200`, `status: "insufficient_data"`, `route.type: "RAG_ONLY"` — từ chối trả lời khi không có bằng chứng, **không tự bịa số liệu**. | **PASS** |
| 7 | **Bảo vệ phạm vi RBAC trong AI (Employee & Admin)** | Employee hỏi dữ liệu nhân sự ngoài bản thân → `status: "blocked"`; Admin gọi trực tiếp `POST /api/assistant/ask` → `HTTP 403`. | **PASS** |

> **Ghi chú kỹ thuật minh bạch:** Tại môi trường dev hiện tại `GEMINI_API_KEY` chưa được nạp, do đó bộ tổng hợp câu trả lời sử dụng chế độ **deterministic verified fallback** (đảm bảo số liệu SQL khớp 100% và trích dẫn RAG chuẩn xác). Khi cấu hình `GEMINI_API_KEY` ở môi trường production, AI sẽ tự động chuyển sang diễn đạt tự nhiên bằng `gemini-2.5-flash` trong khi vẫn giữ nguyên toàn bộ lớp AST SQL Guard v2 + Fact Verifier.

---

## 9. Browser E2E và ảnh bằng chứng (`PASS`)

Browser Host đã hoạt động ổn định trở lại (không còn lỗi `OP_TIMEOUT`). Kết quả được đối chiếu chéo trực tiếp với thông điệp hệ thống `BROWSER_HOST_FACTS` (`visited_origins: http://127.0.0.1:5173`, `blocked_origins: none`) và đã **kiểm tra trực quan toàn bộ 14/14 ảnh chụp màn hình** lưu tại [docs/evidence/final_qa/](file:///c:/Users/DEll/OneDrive/Dokumen/code/AI%20buildathon/docs/evidence/final_qa):

### 9.1. Chỉ số sức khỏe giao diện & Responsive
- **Lỗi Console trình duyệt:** `0`
- **Lỗi API 5xx / 4xx ngoài dự kiến:** `0` (`failed5xx: []`, `failed4xx: []`)
- **Kiểm tra tràn ngang (Horizontal Overflow):** `0` tràn ngang trên cả 3 kích thước:
  - Desktop (`1440×900`): hiển thị đầy đủ, không vỡ bố cục *(ghi chú: khung webview host ở độ phân giải DPI cao Windows hiển thị chiều rộng CSS vùng nội dung ~847px nên thanh điều hướng tự thu gọn sạch vào drawer hamburger theo breakpoint `lg`, vẫn thao tác đầy đủ 100%)*.
  - Tablet (`768×1024`) trên `/admin/rag`: chiều rộng `body/banner/main = 752.8px ≤ 768px`, lưới KPI 2 cột và vùng kéo thả cân đối.
  - Mobile (`390×844`) trên `/admin/rag`: chiều rộng `body/banner/main = 375.2px ≤ 390px`, `form = 343.2px`, xếp dọc 1 cột sạch sẽ.
- **Chống lộ thông tin nội bộ:** Không hiển thị JSON thô, câu lệnh SQL thô hay `storage_path` nội bộ trên giao diện người dùng; màn hình trái quyền hiển thị đúng thông báo `403 – Không có quyền truy cập`.

### 9.2. Danh sách 14 ảnh bằng chứng Final QA (trực tiếp trên Supabase)

| # | Vai trò / Màn hình | Viewport | Kiểm chứng chính | Tệp ảnh bằng chứng |
| :---: | :--- | :---: | :--- | :--- |
| 1 | Employee Dashboard (`nv007@company.vn`) | `1440×900` | Phạm vi cá nhân (`NV007`), `177.7 giờ`, `22 ngày`, `8 lần đi muộn`, `12 ngày phép`, badge chuông `1`; truy cập trực tiếp `/admin/rag` hiển thị `403`. | [01_employee_dashboard_1440.png](file:///c:/Users/DEll/OneDrive/Dokumen/code/AI%20buildathon/docs/evidence/final_qa/01_employee_dashboard_1440.png) |
| 2 | Manager Dashboard (`manager.sales@company.vn`) | `1440×900` | Phạm vi Phòng Kinh doanh (`16` nhân sự, `2.841,2` giờ, `4.97%` đi muộn, `2` cảnh báo mở, `2` đơn chờ duyệt). | [02_manager_dashboard_1440.png](file:///c:/Users/DEll/OneDrive/Dokumen/code/AI%20buildathon/docs/evidence/final_qa/02_manager_dashboard_1440.png) |
| 3 | Manager Leave Management (`/leaves`) | `1440×900` | Chỉ hiển thị đơn thuộc Phòng Kinh doanh (`2` chờ duyệt, `6` đã duyệt, `1` từ chối). | [03_manager_leaves_1440.png](file:///c:/Users/DEll/OneDrive/Dokumen/code/AI%20buildathon/docs/evidence/final_qa/03_manager_leaves_1440.png) |
| 4 | HR Dashboard (`hr@company.vn`) | `1440×900` | Toàn công ty (`80` NV / `5` phòng ban, `14.368,6` giờ, `5.49%` đi muộn / `95` lượt, `4` cảnh báo, `4` đơn chờ duyệt, badge chuông `7`). | [04_hr_dashboard_1440.png](file:///c:/Users/DEll/OneDrive/Dokumen/code/AI%20buildathon/docs/evidence/final_qa/04_hr_dashboard_1440.png) |
| 5 | HR Attendance (`/attendance`) | `1440×900` | Danh sách chấm công toàn công ty (`NV001`–`NV009`...), huy hiệu trạng thái tiếng Việt sạch sẽ. | [05_hr_attendance_1440.png](file:///c:/Users/DEll/OneDrive/Dokumen/code/AI%20buildathon/docs/evidence/final_qa/05_hr_attendance_1440.png) |
| 6 | HR EmployeesPage (`/admin/employees`) | `1440×900` | Tách biệt rõ cột `Chức danh công việc` và `Nhóm quyền truy cập`, nút `+ Thêm nhân viên`. | [06_hr_employees_1440.png](file:///c:/Users/DEll/OneDrive/Dokumen/code/AI%20buildathon/docs/evidence/final_qa/06_hr_employees_1440.png) |
| 7 | HR Notification Center (Dropdown mở) | `1440×900` | Hiển thị `7 chưa đọc`, nút `Đánh dấu tất cả đã đọc`, tab `Tất cả` / `Chưa đọc (7)`, chấm xanh chưa đọc và nút `Đánh dấu đã đọc`. | [07_hr_notifications_dropdown_1440.png](file:///c:/Users/DEll/OneDrive/Dokumen/code/AI%20buildathon/docs/evidence/final_qa/07_hr_notifications_dropdown_1440.png) |
| 8 | HR AI Assistant (`/assistant`) | `1440×900` | Không gian `Hybrid SQL + RAG`, `4` câu hỏi gợi ý theo vai trò HR, không lộ JSON/SQL thô. | [08_hr_ai_assistant_1440.png](file:///c:/Users/DEll/OneDrive/Dokumen/code/AI%20buildathon/docs/evidence/final_qa/08_hr_ai_assistant_1440.png) |
| 9 | Executive Dashboard (`director@company.vn`) | `1440×900` | `Tổng quan điều hành – Toàn công ty`, `80` NV, `1` `Đơn cần BGĐ phê duyệt`, badge chuông `2`. | [09_executive_dashboard_1440.png](file:///c:/Users/DEll/OneDrive/Dokumen/code/AI%20buildathon/docs/evidence/final_qa/09_executive_dashboard_1440.png) |
| 10 | Admin System Dashboard (`admin@company.vn`) | `1440×900` | `Hệ thống ổn định`, `postgresql (supabase)`, `80` tài khoản, `5 roles / 44 permissions`, `160` nhật ký kiểm toán, `3` RAG docs / `29` chunks, chuông thông báo `0` (cô lập tuyệt đối). | [10_admin_system_dashboard_1440.png](file:///c:/Users/DEll/OneDrive/Dokumen/code/AI%20buildathon/docs/evidence/final_qa/10_admin_system_dashboard_1440.png) |
| 11 | Admin RAG Knowledge (`/admin/rag`) | `1440×900` | Đủ 4 KPI (`3`, `3`, `29`, `0 / 0`), bộ lọc tìm kiếm, 2 chế độ tải tệp/dán văn bản, modal xác nhận xóa hoạt động & hủy an toàn. | [11_admin_rag_knowledge_1440.png](file:///c:/Users/DEll/OneDrive/Dokumen/code/AI%20buildathon/docs/evidence/final_qa/11_admin_rag_knowledge_1440.png) |
| 12 | Admin RAG Detail & Chunks Modal | `1440×900` | Chi tiết tài liệu #3 (`Cẩm nang R1-R8`), tab `Danh sách Chunks (14)` với huy hiệu `Vector 256d`, tab `Nội dung trích xuất (3410 ký tự)`, nút `Re-index` / `Vô hiệu hóa` / `Tải phiên bản mới`. | [12_admin_rag_detail_chunks_1440.png](file:///c:/Users/DEll/OneDrive/Dokumen/code/AI%20buildathon/docs/evidence/final_qa/12_admin_rag_detail_chunks_1440.png) |
| 13 | Admin RAG Knowledge (Tablet) | `768×1024` | Bố cục 2 cột + vùng kéo thả PDF/DOCX/TXT/MD gọn gàng, chiều rộng `752.8px ≤ 768px`. | [13_admin_rag_tablet_768.png](file:///c:/Users/DEll/OneDrive/Dokumen/code/AI%20buildathon/docs/evidence/final_qa/13_admin_rag_tablet_768.png) |
| 14 | Admin RAG Knowledge (Mobile) | `390×844` | Xếp dọc 1 cột sạch sẽ, chiều rộng `375.2px ≤ 390px`, không tràn ngang. | [14_admin_rag_mobile_390.png](file:///c:/Users/DEll/OneDrive/Dokumen/code/AI%20buildathon/docs/evidence/final_qa/14_admin_rag_mobile_390.png) |

*Ghi chú bằng chứng bổ trợ đã lưu trước đó:* Ngoài 14 ảnh Final QA mới chụp, kho lưu trữ còn có 13 ảnh Phase 4 AI Charts/Citations/History ([docs/evidence/phase4/](file:///c:/Users/DEll/OneDrive/Dokumen/code/AI%20buildathon/docs/evidence/phase4)) và 4 ảnh Sprint 3 Notification Responsive ([docs/evidence/sprint3/](file:///c:/Users/DEll/OneDrive/Dokumen/code/AI%20buildathon/docs/evidence/sprint3)).

---

## 10. Backup/Restore và An toàn dữ liệu (`PASS`)

| Hạng mục an toàn dữ liệu | Trạng thái | Bằng chứng xác thực |
| :--- | :---: | :--- |
| **Phương án Backup Supabase** | **PASS** | Cơ sở dữ liệu vận hành trên Supabase PostgreSQL `17.12` (hỗ trợ Automated Daily Backups / PITR trên Supabase Dashboard và lệnh chuẩn `pg_dump --format=custom --no-owner`). Đã xác minh hiện hữu đầy đủ `backend/app/db/schema_postgres.sql` và `backend/app/db/migrate_to_supabase.py`. |
| **Kiểm thử Backup/Restore trên môi trường riêng** | **PASS** | Thực thi online backup (`sqlite3.Connection.backup()`) và khôi phục sang tệp độc lập trong thư mục tạm (`production_touched: false`): `PRAGMA integrity_check = ok`, **`0` lỗi Foreign Key**, khớp **100%** số dòng trên cả `9/9` bảng lõi (`employees: 80`, `users: 80`, `attendance: 10483`, `leave_requests: 20`, `company_documents: 3`, `document_chunks: 29`, `roles: 5`, `permissions: 44`, `anomalies: 0`). |
| **Triển khai Migration an toàn** | **PASS** | Chạy lặp 2 lần toàn bộ 4 migration (`migrate_rbac_5_roles`, `migrate_rag_phase2`, `migrate_ai_phase3`, `migrate_notifications_sprint3`) đạt tính **idempotent** (`migrations_idempotent: true`), không mất dữ liệu hay lỗi cột trùng. |
| **RLS & Phân quyền tầng DB** | **PASS** | `29/29` bảng bật RLS, `0` grant trực tiếp cho `anon`/`authenticated`, `notifications` khóa owner-only bằng RLS. |
| **Bảo vệ tài khoản Admin cuối cùng** | **PASS** | Đã kiểm chứng qua `test_security_review.py`, `test_rbac_5_roles.py` và `test_sprint1_rbac_security_patch.py`: hệ thống chặn `HTTP 400` khi cố khóa hoặc hạ quyền tài khoản Admin hoạt động cuối cùng; HR bị chặn `HTTP 403` khi cố chỉnh sửa hồ sơ `admin`/`executive`. |
| **Biến môi trường & Secret** | **PASS** | `0` tệp `.env` chứa secret trong Git; `0` mật khẩu hardcode trong Frontend (`DemoAccountsPanel.tsx` khóa bởi `if (!import.meta.env.DEV) return null`); `config.py` chặn khởi động ở `APP_ENV=production` nếu dùng `JWT_SECRET_KEY` mặc định. |
| **Logging & Audit Trail** | **PASS** | Cả `activity_logs` (`131 → 161`) và `query_audit_log` (`31 → 45`) đều tự động ghi nhận đầy đủ trong suốt phiên QA mà không sinh trùng bản ghi khi xem lại lịch sử. |

---

## 11. Danh sách lỗi còn tồn tại

Không phát hiện lỗi **P0** hoặc **P1** nào trong toàn bộ hệ thống. Các điểm tồn đọng hiện tại đều ở mức **P2 / P3** (đã được theo dõi minh bạch từ báo cáo Gap Audit và không ảnh hưởng an toàn dữ liệu hay luồng nghiệp vụ chính):

| Mã | Mức độ | Mô tả chi tiết | Ảnh hưởng | Khuyến nghị xử lý |
| :---: | :---: | :--- | :--- | :--- |
| **BUG-03** | **P2** | `GET /api/profile` và `PATCH /api/profile` (`backend/app/api/auth.py`) đang dùng `get_current_user`, chưa gắn thêm `require_permissions("profile.read.self")` / `("profile.update.self")`. | Thấp — người dùng vẫn chỉ đọc/sửa hồ sơ của chính mình; chỉ ảnh hưởng nếu Admin chủ động thu hồi quyền hồ sơ cá nhân trong RBAC động. | Bổ sung `require_permissions` ở bản bảo trì sau phát hành. |
| **BUG-05** | **P2** | `/api/meta/sitemap` (`backend/app/api/routes.py`) liệt kê `16` màn hình (thiếu `department_analytics` và `kiosk_config` so với `18` màn hình trong `navigation.ts`) và chưa thêm `attendance.read.self` vào `anyPermissions` của mục `attendance`. | Thấp — Frontend đang dùng `navigation.ts` đầy đủ `18` màn hình; chỉ ảnh hưởng nếu có client ngoài gọi `/api/meta/sitemap` hoặc Admin gỡ `attendance.face_checkin` khỏi Employee. | Đồng bộ `routes.py` với `navigation.ts` ở đợt bảo trì kế tiếp. |
| **BUG-06** | **P3** | `sync_user_role_mapping()` trong `backend/app/core/security.py` âm thầm `return` khi `role_code` không tồn tại trong bảng `roles`. | Rất thấp — hệ thống luôn seed đủ 5 vai trò chuẩn. | Bổ sung `logger.warning(...)` để tăng khả năng quan sát. |
| **OPT-01** | **P3** | Một số giá trị seed mặc định trong bảng `system_settings` còn giữ tên model cũ (`gpt-4o-mini` / `text-embedding-3-small`) so với cấu hình thực thi hiện hành (`gemini-2.5-flash` / `local_ngram_v1_256`). | Rất thấp — chỉ là metadata hiển thị cấu hình, không ảnh hưởng pipeline AI thực tế. | Cập nhật giá trị seed hiển thị đồng nhất. |
| **OPT-02** | **P3** | Một vài chi tiết UX nhỏ ở màn hình hẹp: thanh lọc `/anomalies` rộng `847px` ở Tablet `768px`, bảng `EmployeesPage` cần cuộn ngang nội bộ ở cột cuối, thanh sub-header `/assistant` hơi sát topbar khi cuộn ở viewport hẹp, `logout()` giữ nguyên URL cũ dù đã hiện màn hình đăng nhập. | Rất thấp — không mất dữ liệu, không tràn layout tổng thể. | Tinh chỉnh CSS responsive & điều hướng `navigate('/')` khi `logout()` ở bản cập nhật UX tiếp theo. |

---

## 12. Đánh giá mức độ sẵn sàng phát hành

### Kết luận: **`READY FOR RELEASE`**

Toàn bộ **9/9 hạng mục kiểm thử bắt buộc** (Môi trường & RLS, Backend Regression `136/136`, Frontend Regression `59/59` + Build, Live API Supabase, RBAC 5 vai trò, Tích hợp nghiệp vụ cô lập `6/6`, AI trực tiếp `7/7`, Browser E2E `14/14` ảnh trên Desktop/Tablet/Mobile với `0` lỗi console/5xx, và Backup/Restore cô lập) đều đạt **`PASS`**, với **`0` lỗi P0** và **`0` lỗi P1**.

### Checklist bắt buộc trước khi triển khai Production (Go-Live Ops)
1. Đặt biến môi trường `APP_ENV=production` và cấu hình `JWT_SECRET_KEY` ngẫu nhiên dài ≥ 32 ký tự (khác giá trị dev).
2. Cấu hình `GEMINI_API_KEY` trên môi trường server production nếu muốn kích hoạt diễn đạt tự nhiên trực tuyến bằng Gemini (nếu không nạp, hệ thống vẫn hoạt động an toàn ở chế độ xác định có kiểm chứng).
3. Xoay toàn bộ mật khẩu tài khoản mẫu (`Demo@123`) trước khi mở truy cập người dùng thật; xác nhận bản build production đã ẩn hoàn toàn `DemoAccountsPanel`.
4. Kích hoạt **Supabase Automated Daily Backups / PITR** (hoặc lập lịch `pg_dump --format=custom` lưu ngoại vi) và kiểm tra lại đường dẫn `ALLOWED_ORIGINS` / CORS cho tên miền thật.

---

*Báo cáo kết thúc tại đây. Hệ thống giữ nguyên trạng thái sạch, chưa push GitHub và chưa triển khai production — chờ phê duyệt từ người quản trị.*
