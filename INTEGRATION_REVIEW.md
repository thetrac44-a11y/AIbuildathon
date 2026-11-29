# Review kế hoạch tích hợp FaceFlow → HR Attendance Copilot

**Ngày:** 28/11/2026. **Phạm vi:** review tài liệu `INTEGRATION_PLAN.md` và source HR/FaceFlow. Đây là phát hiện để sửa **tài liệu**, chưa phải lỗi đã sửa trong ứng dụng.

| ID | Mức độ | Phát hiện có chứng cứ | Cách xử lý trong kế hoạch |
| --- | --- | --- | --- |
| R01 | **High** | Lúc review ban đầu chưa xác minh DB. Sau đó kết nối chỉ đọc thành công tới **Supabase endpoint cấu hình trong workspace**: sáu bảng chính tồn tại, cùng PK/FK/unique/index/RLS/grants được kiểm tra. Chưa có chứng cứ endpoint này chính là production deployment. | Tách source, endpoint đã kiểm tra và production chưa xác nhận; cung cấp `DATABASE_VERIFICATION.sql`; chạy lại trên đúng project trước migration. |
| R02 | **Blocker** | FaceFlow `face_engine.py` chỉ tải `detection`/`recognition`, không có liveness; HR đặt `kiosk.liveness_required=true`. | Tách detection, matching, liveness thành ba trạng thái; khóa endpoint ghi công production khi liveness chưa được chọn, kiểm thử và bật đúng cấu hình. |
| R03 | **High** | FaceFlow dùng cosine threshold `0.45`, margin `0.06`; HR có setting mặc định `0.62`. Không có số liệu hiệu chuẩn chứng minh ngưỡng nào đúng. | Coi cả hai là giá trị cấu hình chưa được duyệt; quy định tập kiểm thử, FAR/FRR, ngưỡng/margin phiên bản hóa và cách rollback. |
| R04 | **High** | Kế hoạch cũ chỉ ghi `face_punch_events` cho lần thành công, chưa nói rõ key sinh ở đâu, cùng key khác action, timeout sau commit và hai worker. | Định nghĩa UUID ngẫu nhiên theo ý định chấm công, hash key, unique actor+key, kiểm tra action/device, đọc lại event sau timeout, khóa `employees` theo nhân viên và transaction chung. |
| R05 | **High** | `attendance` chỉ một dòng `(employee_id, work_date)`; face, duyệt nghỉ phép, HR import và HR adjustment cùng ghi bảng. Duyệt nghỉ phép hiện khóa request, không chia sẻ khóa nhân viên/ngày với face. | Ma trận xung đột; face fail closed và không ghi đè; kiểm thử race giữa mọi writer; nếu cần, thay đổi nội bộ giao dịch hiện có sau duyệt, không đổi API. |
| R06 | **High** | Kế hoạch fallback trước đây thiếu cách tạo dòng mới nếu face hỏng: HR `PATCH /api/attendance/{id}` chỉ sửa dòng đã có. | Quy trình chứng từ ngoại lệ, HR dùng import attendance hiện có để tạo dòng mới (preview/confirm); PATCH chỉ cho dòng đã có. Đánh dấu đây là **quy trình đề xuất**, cần HR phê duyệt. |
| R07 | **High** | Hồ sơ `face_profiles` chỉ được phép active khi `consent_given`; bản ghi consent ở bảng riêng có thể bị cập nhật lệch nếu không cùng transaction. | Consent/enroll/withdraw/re-enroll kiểm tra bản ghi consent mới nhất, khóa hồ sơ/nhân viên, commit đồng thời; withdrawal vô hiệu match ngay, xóa ciphertext theo lịch đã duyệt. |
| R08 | **High** | `buffalo_l` model có điều kiện sử dụng khác mã InsightFace. | Gate giấy phép cho môi trường thương mại; lưu checksum/version của model; nếu không có quyền dùng, chọn model thay thế và re-enroll/đánh giá lại. [Nguồn chính thức](https://github.com/deepinsight/insightface#license). |
| R09 | **Medium** | Role `admin` có `kiosk.manage` nhưng không có scope nghiệp vụ HR; `manager` chỉ tối đa phòng ban. `face.manage` hiện nằm ở HR. | Ma trận riêng cho consent, enroll, re-enroll, disable, scan history, adjustment; backend kiểm tra role ∩ permission ∩ scope. |
| R10 | **Medium** | `attendance_policies.timezone_name` có trong schema nhưng `v_attendance_daily` dùng `work_start` theo ngày địa phương, không chuyển múi giờ; FaceFlow dùng UTC+7 cố định. | Pha đầu khóa timezone công ty được xác nhận, dùng UTC server → local `work_date`; kiểm thử ngày/giờ biên; không hỗ trợ ca qua đêm/đa múi giờ trước khi thiết kế thêm. |
| R11 | **Medium** | FaceFlow giữ grant/cooldown trong RAM và key Fernet trong file, SQLite ID số; không bền qua nhiều worker. | Không copy grant/SQLite/key file; idempotency qua PostgreSQL; khóa qua KMS/secret manager; rate limit qua kho dùng chung. |
| R12 | **Medium** | Kế hoạch cũ nói test nhưng chưa có danh sách ca và ngưỡng nghiệm thu đo được. | Tạo `ACCEPTANCE_TEST_PLAN.md` có ID, điều kiện, kết quả mong đợi và gate định lượng. |
| R13 | **High** | Kết nối backend trong workspace vào Supabase dùng role `postgres` có `BYPASSRLS`; sáu bảng bật RLS nhưng không có policy riêng, `anon`/`authenticated` không có CRUD, `service_role` có CRUD. RLS không chặn lỗi phân quyền trong API nếu backend dùng role này. | Nêu ranh giới bảo mật thực; API bắt buộc kiểm role ∩ permission ∩ scope; xác minh role runtime production và đánh giá role DB tối thiểu trước pilot. |

## Nội dung chưa xác minh

- Endpoint Supabase đã kiểm tra có phải đúng project production đang triển khai hay không; catalog/migration history/trigger/default toàn bộ schema và dữ liệu thực tế chưa được kiểm toán đầy đủ.
- Role DB của **backend runtime production**; role `postgres` có `BYPASSRLS` chỉ được xác nhận cho kết nối cấu hình trong workspace.
- Giấy phép dùng `buffalo_l` trong bối cảnh triển khai của đơn vị.
- Nhà cung cấp/thuật toán liveness, mức chống ảnh in/video và cấu hình thiết bị thực tế.
- Chất lượng nhận diện theo tập dữ liệu nhân viên đã đồng ý, ngưỡng cosine/margin phù hợp, CPU/RAM và độ trễ production.
- Quy định nội bộ về consent, thời hạn lưu embedding/scan log và quy trình chứng từ công khi camera/mạng hỏng.

Không có kết luận nào trong review này xác nhận độ chính xác hoặc khả năng chống giả mạo của hệ thống.
