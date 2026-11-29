# SPRINT 4 – RAG KNOWLEDGE MANAGEMENT REPORT

- **Dự án:** HR Attendance Copilot
- **Ngày hoàn tất:** 2026-11-28
- **Phạm vi:** Hoàn thiện module Quản trị Kho tri thức RAG (Backend APIs + Bảo mật kiểm duyệt tệp + Giao diện `RagKnowledgePage.tsx` đầy đủ), không xây dựng lại kiến trúc Hybrid AI, không sửa SQL Guard, Notification, EmployeesPage hay Webcam/InsightFace, không xóa kho tri thức production trên Supabase và không push GitHub.
- **Trạng thái tổng quan:**
  - **Backend APIs, Bảo mật & Automated Tests (`136/136`):** **PASS**
  - **Frontend UI, Vitest (`59/59`) & Production Build (`tsc -b && vite build`):** **PASS**
  - **Live Supabase PostgreSQL API Verification (`4/4`):** **PASS**
  - **Live Browser E2E & Ảnh chụp màn hình:** **BLOCKED** (lỗi hạ tầng `webview_browser` host `OP_TIMEOUT` ngay cả với script no-op `return 1;`; không giả mạo hay suy đoán ảnh chụp — sẽ chụp bổ sung ngay khi khởi động lại browser pane trong bước Final QA).

---

## 1. API đã kết nối và nâng cấp (không tạo endpoint trùng chức năng)

Toàn bộ API quản trị RAG được đặt trong [backend/app/api/system_admin.py](file:///c:/Users/DEll/OneDrive/Dokumen/code/AI%20buildathon/backend/app/api/system_admin.py#L455-L678), bảo vệ ở tầng Backend bởi `require_permissions("rag.manage")` (chỉ `admin` và `hr` có quyền này theo ma trận RBAC hiện có; `employee`, `manager`, `executive` bị chặn `403`, và nếu thu hồi `rag.manage` khỏi `hr` trong DB thì `hr` lập tức bị chặn `403`):

| Method & Endpoint | Trạng thái | Chức năng & Cải tiến Sprint 4 |
| :--- | :--- | :--- |
| `GET /api/rag/documents` | Đã nâng cấp | Hỗ trợ lọc `status`, `document_type`, `file_type`, `search`; bổ sung `file_type` (`PDF`/`DOCX`/`TXT`/`MD`), `uploaded_by_name`, `uploaded_at`, `processed_at`, `is_active`, `indexing_state`, `processing_error`, `byte_size`, `page_count`, `summary` (`active`/`archived`/`processing`/`failed`/`total_chunks`). **Loại bỏ hoàn toàn `storage_path` và `storage_bucket` khỏi JSON trả về** để không lộ đường dẫn lưu trữ nội bộ. |
| `GET /api/rag/documents/{doc_id}` | Bổ sung mới (chưa có ở Phase 2) | Trả chi tiết tài liệu đã làm sạch metadata (không lộ đường dẫn nội bộ), gồm `source_content` (nội dung trích xuất), `chunks` (kèm `has_embedding`, `embedding_model`, `embedding_dim`, `metadata`), `indexing_state`, `processing_error`, `injection_flagged_chunks`, `quarantined_chunks`. |
| `POST /api/rag/documents/upload` | Đã nâng cấp | Upload multipart `PDF`, `DOCX`, `TXT`, `MD`, hỗ trợ `supersedes_document_id` (upload phiên bản mới). **Nâng cấp giới hạn đọc luồng bộ nhớ `file.read(MAX_RAG_FILE_BYTES + 1)`** -> trả `413` ngay khi vượt `10 MB` trước khi nạp vào RAM; kiểm tra chữ ký định dạng thực tế (`%PDF-`, `PK\x03\x04` + `word/document.xml`, chặn binary/PDF/ZIP/EXE giả mạo `.txt`/`.md`). |
| `POST /api/rag/documents` | Giữ nguyên & kết nối | Tạo/đánh chỉ mục tài liệu trực tiếp từ văn bản/Markdown (tab dán nội dung trong `RagKnowledgePage.tsx`). |
| `GET /api/rag/documents/{doc_id}/chunks` | Giữ nguyên | Tương thích ngược hoàn toàn với Phase 2/3. |
| `PATCH /api/rag/documents/{doc_id}/status` | Bổ sung mới (bổ khuyết kích hoạt lại) | Kích hoạt (`is_active: true`) hoặc vô hiệu hóa (`is_active: false`) tài liệu an toàn kèm `activity_logs`. Chặn `400` nếu cố kích hoạt tài liệu ở trạng thái `failed` hoặc `0` chunks (đảm bảo trung thực indexing). |
| `POST /api/rag/documents/{doc_id}/reindex` | Giữ nguyên & kết nối | Thực hiện re-index thật (tách chunks, lọc Prompt Injection, tạo embedding mới và cập nhật DB). |
| `POST /api/rag/documents/{doc_id}/archive` | Giữ nguyên | Tương thích ngược Phase 2/3, ủy quyền về `toggle_rag_document_status(..., is_active=False)`. |
| `DELETE /api/rag/documents/{doc_id}` | Đã nâng cấp | Xóa đồng bộ nguyên tử trong 1 transaction: gỡ tham chiếu `supersedes_document_id`, xóa toàn bộ `document_chunks`, xóa `company_documents`, ghi `activity_logs` kèm `deleted_chunks` (không lộ đường dẫn nội bộ). |

---

## 2. Các file đã sửa và tạo mới

### Backend
- [backend/app/services/rag_document_processor.py](file:///c:/Users/DEll/OneDrive/Dokumen/code/AI%20buildathon/backend/app/services/rag_document_processor.py#L14-L45) & [L168-L176](file:///c:/Users/DEll/OneDrive/Dokumen/code/AI%20buildathon/backend/app/services/rag_document_processor.py#L168-L176): Bổ sung `extract_file_type_label()` và kiểm tra chữ ký nhị phân giả mạo (`_SPOOFED_BINARY_SIGNATURES`) cho tệp `.txt`/`.md` (song song kiểm tra `%PDF-` và `PK\x03\x04` + `word/document.xml` đã có).
- [backend/app/services/ai_rag_service.py](file:///c:/Users/DEll/OneDrive/Dokumen/code/AI%20buildathon/backend/app/services/ai_rag_service.py#L479-L685): Bổ sung `toggle_rag_document_status()`, `delete_rag_document_safe()`, `_sanitize_public_doc_metadata()`, và `get_rag_document_detail()`.
- [backend/app/api/system_admin.py](file:///c:/Users/DEll/OneDrive/Dokumen/code/AI%20buildathon/backend/app/api/system_admin.py#L455-L678): Nâng cấp `GET /rag/documents`, `POST /rag/documents/upload`, `DELETE /rag/documents/{doc_id}`; bổ sung `GET /rag/documents/{doc_id}` và `PATCH /rag/documents/{doc_id}/status`.
- [backend/tests/test_sprint4_rag_knowledge.py](file:///c:/Users/DEll/OneDrive/Dokumen/code/AI%20buildathon/backend/tests/test_sprint4_rag_knowledge.py) *(tạo mới)*: Bộ kiểm thử 4 tổ hợp bao phủ đầy đủ upload 4 định dạng, kiểm tra nội dung/chunks, không rò rỉ đường dẫn nội bộ, chặn file giả mạo/quá dung lượng/lỗi trích xuất, cô lập lỗi indexing, bật/tắt trạng thái hoạt động, tải lại phiên bản mới, xóa đồng bộ metadata + chunks và RBAC 5 vai trò + thu hồi quyền.

### Frontend
- [frontend/src/pages/RagKnowledgePage.tsx](file:///c:/Users/DEll/OneDrive/Dokumen/code/AI%20buildathon/frontend/src/pages/RagKnowledgePage.tsx): Nâng cấp hoàn chỉnh giao diện quản trị Kho tri thức RAG tiếng Việt, responsive Desktop/Tablet/Mobile.
- [frontend/src/__tests__/RagKnowledgePage.test.tsx](file:///c:/Users/DEll/OneDrive/Dokumen/code/AI%20buildathon/frontend/src/__tests__/RagKnowledgePage.test.tsx) *(tạo mới)*: Bộ kiểm thử 4 test case UI bằng Vitest + React Testing Library.

### Xác nhận bảo toàn hệ thống
- Không sửa Hybrid AI (`ai_router.py`, `ai_orchestrator.py`, `ai_llm_client.py`, `AssistantPage.tsx`), SQL Guard (`sql_guard.py`), Notification Center (`notification_service.py`, `notifications.py`, `NotificationBell.tsx`), `EmployeesPage.tsx` hay Webcam/InsightFace.
- Không xóa hoặc làm biến đổi 3 tài liệu RAG production hiện hữu trên Supabase (`3` tài liệu / `29` chunks nguyên vẹn).

---

## 3. Chức năng đã hoàn thành

1. **Upload tài liệu đa định dạng & Kéo thả (Drag-and-Drop):**
   - Hỗ trợ tải tệp **PDF, DOCX, TXT, MD** qua khu vực kéo thả trực quan hoặc chọn tệp (`FormData` -> `POST /api/rag/documents/upload`), kèm tab phụ dán văn bản/Markdown (`POST /api/rag/documents`).
   - Tự điền tiêu đề từ tên tệp, kiểm tra trước định dạng & giới hạn `10 MB` ở client đồng thời xác thực magic bytes & streaming byte limit ở Backend, hiển thị trạng thái đang xử lý (`Đang xử lý & Index...`) và thông báo lỗi/thành công rõ ràng.
2. **Danh sách tài liệu, KPI & Tìm kiếm / Lọc:**
   - 4 thẻ KPI tổng quan (`Tổng tài liệu RAG`, `Đang hoạt động`, `Tổng đoạn tri thức (Chunks)`, `Lưu trữ / Lỗi xử lý`).
   - Thanh tìm kiếm từ khóa và 3 bộ lọc độc lập theo **Trạng thái**, **Định dạng file (`PDF`/`DOCX`/`TXT`/`MD`)**, và **Phân loại tài liệu**.
   - Bảng hiển thị đủ 7 cột yêu cầu: **Tên tài liệu** (+ phiên bản & tóm tắt lỗi nếu có), **Loại file**, **Ngày tải lên** (+ thời điểm index), **Người tải lên**, **Số chunks** (+ số chiều vector), **Trạng thái xử lý**, **Trạng thái hoạt động** và cụm **Thao tác**.
3. **Chi tiết tài liệu & Danh sách Chunks:**
   - Modal chi tiết (`GET /api/rag/documents/{doc_id}`) hiển thị metadata tổng quan, cảnh báo lỗi xử lý (`processing_error`) và cảnh báo Prompt Injection (nếu có), chuyển đổi 2 tab:
     - **Danh sách Chunks:** hiển thị từng đoạn `#1..#N`, tiêu đề mục, badge vector embedding (`Vector 256d`) và nội dung plain-text an toàn (không thực thi HTML/script).
     - **Nội dung trích xuất:** hiển thị toàn văn `source_content` đã chuẩn hóa cùng số ký tự.
4. **Quản lý vòng đời tài liệu an toàn:**
   - **Kích hoạt / Vô hiệu hóa:** bật/tắt trạng thái tra cứu AI (`PATCH /rag/documents/{id}/status`) ngay trên bảng hoặc trong modal chi tiết.
   - **Re-index:** đánh chỉ mục lại thực sự từ `source_content`.
   - **Tải lại (Upload phiên bản mới):** điền sẵn `supersedes_document_id` và tăng số phiên bản (`v1.0 -> v1.1`), tự động lưu trữ bản cũ sau khi bản mới index thành công.
   - **Xóa an toàn:** bắt buộc xác nhận qua `ConfirmModal` (`isDanger`) nêu rõ tên tài liệu và số chunks trước khi gọi `DELETE /rag/documents/{id}` xóa đồng bộ cả metadata và chunks.

---

## 4. Kết quả kiểm thử (Automated + Live Supabase API)

### 4.1. Kiểm thử Backend Sprint 4 (`test_sprint4_rag_knowledge.py`) — `4 / 4 PASS`
- `test_upload_all_four_formats_detail_chunks_and_no_storage_path_leak`: **PASS** (upload thực tế cả `PDF`, `DOCX`, `TXT`, `MD`, tạo chunks + vector embedding, kiểm tra `GET /rag/documents`, `GET /rag/documents/{id}`, lọc `file_type`/`search`, xác nhận `storage_path` và `storage_bucket` không bị lộ).
- `test_invalid_files_spoofed_signatures_oversize_and_error_isolation`: **PASS** (chặn `.exe` `400`, chặn giả mạo `.pdf`/`.docx`/`.txt` `400`, chặn tệp `> 10 MB` `413`, lỗi trích xuất PDF hỏng `400` không ảnh hưởng tài liệu khác, giả lập lỗi embedding lưu trạng thái `failed` + `processing_error`, chặn kích hoạt tài liệu lỗi `400` và không làm lỗi tài liệu đang hoạt động).
- `test_toggle_active_reupload_versioning_and_synchronized_delete`: **PASS** (vô hiệu hóa loại khỏi `/rag/search`, kích hoạt lại tra cứu bình thường, upload phiên bản mới tự lưu trữ phiên bản cũ, xóa đồng bộ xóa sạch cả `company_documents` lẫn `document_chunks` -> `0` chunk mồ côi).
- `test_five_role_rag_management_authorization_and_permission_revocation`: **PASS** (`employee`, `manager`, `executive` nhận `403` trên toàn bộ endpoint quản trị RAG; `admin` và `hr` có `rag.manage` hoạt động đúng; thu hồi `rag.manage` khỏi `hr` lập tức trả `403`).

### 4.2. Kiểm thử Frontend Sprint 4 (`RagKnowledgePage.test.tsx`) — `4 / 4 PASS`
- Hiển thị bảng đầy đủ cột metadata, tìm kiếm từ khóa và lọc theo loại file/trạng thái: **PASS**.
- Chặn định dạng không hợp lệ phía client + kéo thả tệp `.pdf` tự điền tiêu đề và gửi `FormData` tới `POST /rag/documents/upload`: **PASS**.
- Mở modal chi tiết hiển thị banner lỗi, danh sách chunks (`Chunk #1`, mục văn bản) và chuyển sang tab `Nội dung trích xuất`: **PASS**.
- Bật/tắt trạng thái gọi `PATCH /rag/documents/{id}/status` và bắt buộc qua `ConfirmModal` trước khi gọi `DELETE /rag/documents/{id}`: **PASS**.

### 4.3. Kiểm thử Live API trên Supabase PostgreSQL (`verify_sprint4_live_api.py`) — `4 / 4 PASS` (`23.63s`)
- `GET /api/health`: `200 OK`, `"database": "postgresql (supabase)"`.
- `GET /openapi.json`: đăng ký đầy đủ 7 đường dẫn quản trị RAG (`total_paths: 61`).
- **RBAC 5 vai trò & chống rò rỉ đường dẫn trên dữ liệu thật:**
  - `employee`, `manager`, `executive`: **`403`** trên list, detail, status và delete.
  - `admin` và `hr`: **`200`**, trả về `3` tài liệu production (`29` chunks), `GET /api/rag/documents/1` trả về đủ `7` chunks & `source_content`, **`storage_path_exposed: false`**.
- **Probe bảo mật bị từ chối (0 thay đổi dữ liệu production):** upload `.exe` -> `400`, giả mạo `.pdf` -> `400`, giả mạo `.txt` chứa header `%PDF-` -> `400`, `GET /api/rag/documents/999999` -> `404`; kho tri thức production giữ nguyên `3` tài liệu / `29` chunks.

---

## 5. Ảnh Browser E2E

- **Trạng thái:** **BLOCKED (lỗi hạ tầng host `webview_browser`, không phải lỗi ứng dụng).**
- **Chi tiết xác minh trung thực:** Hai lượt gọi browser subagent (`6fa59fa4-a7c6-4926-a182-8499c55f007a` và `a8fa257d-2b42-4e79-9f6c-6caebccd0216`) đều gặp `webview_browser script request failed: OP_TIMEOUT` ngay cả trên lệnh no-op `return 1;` trước khi nạp bất kỳ trang nào (`BROWSER_HOST_FACTS`: `visited_origins: none`, `latest_screenshot: none`), trong khi cả Vite (`5173`) và FastAPI (`8000`) đều đang chạy ổn định và đã vượt qua Live API test.
- **Kế hoạch khắc phục:** Không suy đoán hay gắn nhãn PASS giả cho Browser E2E; sau khi browser pane phía host được khởi động lại, bước **Final QA** sẽ chụp đầy đủ ảnh Desktop (`1440×900`), Detail/Chunks Modal, Tablet (`768×1024`), Mobile (`390×844`) và màn hình `403` của Employee cho `/admin/rag`.

---

## 6. Kết quả Regression toàn hệ thống

| Hạng mục | Kết quả | Chi tiết |
| :--- | :--- | :--- |
| **Backend Pytest toàn hệ thống** | **136 / 136 PASS** | `113` nền tảng (bao gồm Hybrid AI Phase 2/3/4) + `6` Sprint 1 RBAC + `6` Sprint 2 Employee Form + `7` Sprint 3 Notification Center + `4` Sprint 4 RAG Knowledge Management (`0` lỗi, `0` regression). |
| **Frontend Vitest toàn hệ thống** | **59 / 59 PASS** | `9 / 9` file test (`AppShell`, `LoginPage`, `Bugfixes`, `BusinessEvidence`, `RbacCompletion`, `AssistantPage`, `EmployeesPage`, `NotificationBell`, `RagKnowledgePage`). |
| **TypeScript & Production Build (`tsc -b && vite build`)** | **PASS** | Biên dịch sạch `0` lỗi (`6.68s`, chunk `RagKnowledgePage`: `31.67 kB`, gzip `8.68 kB`; `frontend/tsconfig.tsbuildinfo` sạch). |

---

## 7. Các lỗi / hạng mục còn tồn tại

1. **Live Browser E2E cho `/admin/rag` đang `BLOCKED` bởi `webview_browser` `OP_TIMEOUT`:** Cần khôi phục trình duyệt tích hợp phía host và chạy chụp ảnh E2E trong đợt **Final QA toàn hệ thống**.
2. **Lưu trữ nhị phân tệp gốc dài hạn:** Hiện hệ thống trích xuất sạch văn bản (`source_content`) và lưu chunks + vector embedding vào DB (hỗ trợ cả SQLite và Supabase `pgvector`) mà không cần đẩy tệp nhị phân ra ổ đĩa cục bộ (giảm rủi ro rò rỉ file/path); nếu về sau cần tải lại tệp PDF/DOCX gốc nguyên bản, có thể nối thêm Supabase Storage bucket riêng tư `hr-documents` ở pha mở rộng.
3. **Các hạng mục backlog P2/P3 còn lại từ `FINAL_GAP_AUDIT.md`:** Chuẩn hóa phần phụ còn lại ở `/api/reports/summary` (`BUG-03`), danh mục phụ trợ (`BUG-05`), thanh filter `/anomalies` ở tablet `768px`, và tối ưu hiệu năng (`OPT-01`, `OPT-02`).
