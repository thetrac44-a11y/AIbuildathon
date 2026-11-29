# Kế hoạch tích hợp FaceFlow vào HR Attendance Copilot

**Trạng thái:** Đề xuất để xem xét, chưa triển khai.  
**Ngày phân tích:** 28/11/2026 (Asia/Bangkok).  
**Phạm vi đọc:** 164 tệp mã nguồn/cấu hình ứng dụng (khoảng 2,1 triệu ký tự) dưới `backend`, `frontend` và `experiments/face_webcam_demo`, gồm source HR, test, schema và frontend FaceFlow; đối chiếu kỹ các đường đi nghiệp vụ liên quan. Không tính thư viện bên thứ ba, môi trường ảo, file model và dữ liệu mẫu là mã ứng dụng cần tích hợp.

**Tài liệu đi kèm:** [Review](INTEGRATION_REVIEW.md), [SQL xác minh chỉ đọc](DATABASE_VERIFICATION.sql), [lộ trình](IMPLEMENTATION_ROADMAP.md), [kế hoạch nghiệm thu](ACCEPTANCE_TEST_PLAN.md). Các mô tả “đã có” dưới đây phân biệt **source** và **endpoint Supabase được cấu hình trong workspace**; chưa có chứng cứ độc lập rằng endpoint này chính là môi trường production đang triển khai.

## 1. Kết luận kiến trúc

HR đã chuẩn bị **schema PostgreSQL cho nhận diện khuôn mặt** và permission tương ứng, nhưng chưa có API đăng ký/nhận diện/chấm công, dịch vụ suy luận hay giao diện webcam tích hợp. FaceFlow chứng minh được luồng webcam và InsightFace độc lập; backend SQLite, cơ chế đăng nhập, trạng thái chấm công và token nhận diện của demo không tương thích HR. Cách tích hợp là đưa thuật toán nhận diện và trải nghiệm camera vào các module mới của HR, dùng PostgreSQL/Supabase hiện có và giữ nguyên các API chấm công đang chạy.

**Xác minh database:** kết nối chỉ đọc từ cấu hình backend trong workspace tới Supabase đã thành công ngày 28/11/2026. Đã đọc catalog cột, PK/FK/UNIQUE/CHECK, index, RLS, policy và quyền bảng của sáu bảng chính, cùng sự tồn tại của `users`, `leave_requests`, `attendance_policies`, `holidays`, `v_attendance_daily`. Không đọc dữ liệu nhân viên, không ghi DB. **Chưa xác minh** endpoint này là production deployment, migration history, trigger/default của toàn bộ schema hay số liệu nhân viên. Chạy lại [SQL chỉ đọc](DATABASE_VERIFICATION.sql) trên đúng project production trước migration.

## 2. Kiến trúc hiện tại của HR

| Lớp | Hiện trạng xác nhận từ source |
| --- | --- |
| Backend | FastAPI ở `backend/app/main.py`; router nghiệp vụ trong `backend/app/api`; JWT và permission DB trong `core/security.py`; dịch vụ trong `services`. `db/connection.py` hỗ trợ SQLite phát triển và PostgreSQL qua `DATABASE_URL`. |
| Frontend | React/TypeScript/Vite ở `frontend/src`; `App.tsx` khai báo route, `config/navigation.ts` kiểm soát hiển thị, `AuthContext` giữ phiên và `lib/api.ts` gửi Bearer token. `AttendancePage.tsx` hiển thị lịch sử; HR sửa bản ghi trong giao diện hiện tại. `KioskDevicesPage.tsx` chỉ quản lý thiết bị/cấu hình. |
| Database | **Source:** `schema_postgres.sql` định nghĩa `employees`, `users`, `attendance`, `leave_requests`, `attendance_policies`, `holidays`, `kiosk_devices`, `face_consent_records`, `face_profiles`, `face_scan_logs`. **Supabase endpoint đã kiểm tra:** cả mười đối tượng trên hiện diện (cùng view `v_attendance_daily`); `face_punch_events` chưa tồn tại. `schema.sql` SQLite **không có** ba bảng face và `attendance_policies`; không dùng SQLite FaceFlow cho production. |
| Phân quyền | Năm vai trò `employee`, `manager`, `hr`, `executive`, `admin`; quyền `attendance.face_checkin`, `face.manage`, `kiosk.manage` đã định nghĩa. Scope thực tế do backend tính từ vai trò, permission và phòng ban; ẩn menu không đủ để bảo vệ API. |

### Bảng và quan hệ cần giữ nguyên

**Metadata Supabase đã đọc (endpoint trong cấu hình workspace):**

| Bảng | PK/FK/unique xác minh | Index bổ sung xác minh | RLS/quyền |
| --- | --- | --- | --- |
| `employees` | PK `employee_id`; FK phòng ban, manager, position; UNIQUE email | department, manager, role | RLS bật |
| `attendance` | PK `id`; FK employee; UNIQUE `(employee_id,work_date)` | employee/date, date, status | RLS bật |
| `face_profiles` | PK/FK `employee_id`; FK consent gần nhất và user enroll | `(is_active,consent_given)` | RLS bật |
| `face_consent_records` | PK `consent_id`; FK employee và user ghi nhận | Chỉ index PK | RLS bật |
| `face_scan_logs` | PK `id`; FK actor user, device, employee | created, employee/created, device/created | RLS bật |
| `kiosk_devices` | PK `kiosk_device_id`; FK assigned user | Chỉ index PK | RLS bật |

Sáu bảng trên **không có RLS policy riêng** trong catalog; `anon`/`authenticated` không có SELECT/INSERT/UPDATE/DELETE, còn `service_role` có. Kết nối backend hiện tại dùng role `postgres` có `BYPASSRLS` và quyền CRUD trên sáu bảng, nên RLS không bảo vệ khỏi lỗi phân quyền trong FastAPI ở cấu hình này. Chưa xác nhận role của backend **đang triển khai**; cần đối chiếu secret/runtime deployment và cân nhắc role DB tối thiểu. View `v_attendance_daily` trên endpoint có `security_invoker=true`.

- `employees.employee_id` là khóa TEXT; trạng thái lao động và quan hệ `users` phải được kiểm tra lại lúc quét. Không nhận `employee_id` từ trình duyệt làm kết quả nhận diện.
- `attendance` có `UNIQUE(employee_id, work_date)`, `status` thuộc `present/absent/on_leave/holiday/weekend`, `source` là TEXT. `check_in`, `check_out` là giờ địa phương không kèm múi giờ theo chú thích schema; `v_attendance_daily` tính đi muộn và giờ làm qua policy. Một ngày một dòng, không thể sao chép bảng attendance độc lập của FaceFlow.
- `leave_requests` khi duyệt có thể tạo dòng `attendance` với `status=on_leave`, `source=leave_system`; API face phải phát hiện xung đột và không ghi đè. `holidays` và `attendance_policies` quyết định ngày, giờ làm; **không tìm thấy bảng `shifts`** trong schema HR hiện tại. Ca qua đêm và nhiều ca/ngày nằm ngoài thiết kế pha đầu.
- `face_profiles` có ciphertext embedding, metadata model, consent và trạng thái hoạt động; `face_consent_records` lưu lịch sử đồng ý/rút lại; `face_scan_logs` lưu kết quả quét; `kiosk_devices` lưu thiết bị và người được gán. Chúng **đã được xác nhận tồn tại trên endpoint được cấu hình**, với các cột/constraint/index trọng yếu nêu trên. Không tạo bảng trùng; vẫn phải đối chiếu đúng production trước migration.
- RLS/grants ở endpoint đã được kiểm tra như bảng trên; chúng không thay cho phân quyền FastAPI, đặc biệt khi role backend `postgres` bỏ qua RLS.

### API và luồng chấm công đang hoạt động

- `GET /api/attendance`, `GET /api/attendance/{id}` đọc `v_attendance_daily` theo scope self/department/all.
- `PATCH /api/attendance/{id}` dành cho HR có `attendance.adjust`, khóa giao dịch, kiểm tra giờ/ngày/trạng thái, ghi audit; không cho tự sửa. Đây là luồng chỉnh sửa thủ công, **không dùng làm endpoint chấm công face**.
- Chưa có endpoint POST check-in/check-out trong HR. Luồng face sẽ ghi cùng bảng `attendance` qua dịch vụ nghiệp vụ mới, sau đó danh sách và báo cáo hiện tại đọc được bản ghi.
- API duyệt nghỉ phép có khóa và đồng bộ `on_leave`. Các trường hợp quét trùng ngày nghỉ cần trả xung đột để HR xử lý, không tự đảo quyết định nghỉ phép.
- HR có luồng import attendance `template → preview → confirm`, có thể **tạo** dòng mới; `PATCH` chỉ sửa dòng đã có. Đây là cơ sở kỹ thuật cho fallback có đối soát khi nhận diện lỗi, không phải tính năng nhân viên tự khai công hiện có.

## 3. FaceFlow: phần tái sử dụng và phần viết lại

| Thành phần FaceFlow | Quyết định |
| --- | --- |
| `backend/face_engine.py`: giải mã frame, giới hạn kích thước, kiểm tra một mặt, chất lượng sáng/kích thước, embedding chuẩn hóa 512 chiều; InsightFace `buffalo_l`/ONNX CPU | **Tái sử dụng thuật toán** sau khi đóng gói thành dịch vụ HR, thêm quản lý model/checksum, lỗi, giới hạn tài nguyên và lifecycle mỗi worker. Không copy nguyên ứng dụng. |
| `backend/face_service.py`: lấy nhiều mẫu, kiểm tra cùng người, trung bình embedding, cosine best/second-best, chặn hồ sơ trùng | **Tái sử dụng logic tham khảo**, viết lại truy cập dữ liệu, consent, mã hóa, kiểm tra active user/employee và đồng bộ giao dịch PostgreSQL. `0.45`/margin `0.06` của demo và `0.62` trong setting HR đều **chưa được hiệu chuẩn cho production**; không mặc định sử dụng giá trị nào. |
| `frontend/app.js`: `getUserMedia`, chọn camera, canvas overlay, lấy bốn frame mẫu, giải phóng stream | **Tái sử dụng ý tưởng giao diện**, viết thành hook/component React và xử lý lỗi quyền camera, HTTPS, unmount. Không nhúng HTML/JS standalone vào HR. |
| `backend/attendance_service.py` và `backend/database.py` | **Viết lại**: FaceFlow dùng ID số, SQLite/Fernet key file, trạng thái `checked_in/completed`, múi giờ cố định. HR dùng ID TEXT, PostgreSQL, status `present` và policy/leave hiện có. Không chuyển SQLite hoặc key file vào production. |
| `backend/main.py`, token nhận diện và cooldown trong RAM | **Viết lại** trên router FastAPI HR. Demo không có JWT/RBAC HR; token và cooldown theo process không an toàn/ổn định khi nhiều worker hoặc restart. Thiết kế đề xuất không cần token nhận diện giữa hai request. |

FaceFlow hiện không triển khai liveness (FaceAnalysis chỉ tải `detection` và `recognition`), dù HR đặt `kiosk.liveness_required=true`. Bản tích hợp chỉ được ghi attendance production khi có liveness được chọn, đạt test chống ảnh/video giả trong phạm vi nghiệm thu và hoạt động đúng cấu hình; trước đó chỉ thử nghiệm nhận diện không ghi công. Tính năng RGB liveness của upstream có thể được đánh giá riêng nhưng không mặc nhiên coi là đáp ứng yêu cầu.

## 4. Kiến trúc đề xuất

```mermaid
flowchart LR
    C[HR React<br/>WebRTC, HTTPS] -->|JWT, capture mới| A[FastAPI HR<br/>auth, RBAC, rate limit]
    A --> F[Face API<br/>feature flag]
    F --> E[Detection + quality<br/>InsightFace adapter]
    E --> M[Matching<br/>best/second-best]
    E --> V[Liveness adapter<br/>độc lập, fail closed]
    M --> G{Tất cả gate đạt?}
    V --> G
    G -->|có| T[Attendance service<br/>transaction, idempotency]
    G -->|không| X[Reject + audit tối thiểu]
    M --> P[(PostgreSQL hiện có<br/>face profiles/consent)]
    T --> D[(PostgreSQL hiện có<br/>attendance/leave/policy/log)]
    T --> L[(face_punch_events<br/>đề xuất)]
    A --> K[(users/kiosk_devices)]
```

Camera chỉ truy cập trong trình duyệt; frame truyền qua HTTPS tới backend để suy luận rồi loại khỏi bộ nhớ theo vòng đời request. Không gửi ảnh/embedding trực tiếp từ browser tới Supabase và không lưu frame thô trong database/log. Tách model worker nếu đo tải cho thấy inference làm chậm API HR; khi tách phải giữ cùng hợp đồng auth và không để dịch vụ suy luận trực tiếp quyết định attendance.

### Quyết định về request nhận diện

`/api/face/preview` chỉ làm detection/chất lượng để căn camera; kết quả **không phải bằng chứng chấm công**. Khi bấm check-in/out, `/api/face/attendance` nhận **capture mới** (frame hoặc chuỗi frame theo adapter liveness được duyệt), thực hiện cả ba gate rồi ghi công. Không tin tên/ID do frontend gửi, không dùng token một lần nằm trong RAM. Nếu adapter cần challenge nhiều request, thêm thiết kế challenge có nonce, hạn dùng, ràng buộc actor/device/action và trạng thái chống replay dùng chung trước khi triển khai; không giả định một frame tĩnh đủ chống video phát lại.

### Ba trạng thái nhận diện tách biệt

| Gate | Đầu ra và điều kiện pass | Khi fail |
| --- | --- | --- |
| Detection | Đúng một khuôn mặt, bounding box/score hợp lệ, chất lượng đủ theo kích thước, sáng, độ rõ; không lấy embedding làm bằng chứng “người thật”. | `no_face`, `multiple_faces`, `poor_quality` → yêu cầu chụp lại. |
| Matching | Embedding 512 chiều hữu hạn/chuẩn hóa; profile active, consent mới nhất `given`, model name/version/checksum/preprocessing/dimension tương thích; best score đạt threshold **và** cách second-best ít nhất margin đã hiệu chuẩn. | `unrecognized`, `ambiguous`, `model_mismatch`; không tiết lộ danh sách ứng viên. Trường hợp nghi nhận nhầm đi qua HR review, không tự ghi công. |
| Liveness | Adapter độc lập trả `live` với score/challenge hợp lệ, phiên bản và chính sách đã kiểm thử. | `spoof`, `not_checked`, `input_rejected`, `error`, timeout → không ghi công production. |

Điều kiện production là **cả ba gate pass**, tài khoản/nhân viên active, permission/scope đúng và feature flag bật. Model metadata lưu cùng profile và scan log; checksum phải đối chiếu artifact thật trước khi load. `threshold_version` gắn với bộ tham số threshold/margin đã hiệu chuẩn. Tập hiệu chuẩn tách tập nghiệm thu, đo FAR/FRR theo camera/ánh sáng, khóa phiên bản sau duyệt; không lấy `0.45` hoặc `0.62` làm mặc định vận hành. Khi đổi model/checksum hoặc dimension, không so sánh lẫn embedding; re-enroll có consent hợp lệ và audit, thay profile nguyên tử, cho phép rollback cấu hình khi chưa chuyển hồ sơ.

## 5. Database migration đề xuất trên Supabase

**Chỉ sau khi duyệt kế hoạch và xác minh catalog live.** Migration phải cộng thêm, lặp lại an toàn và có bước kiểm tra trước/sau. Không thay thế DB, xóa bảng, đổi kiểu cột hay sửa bảng `employees`, `attendance`, `leave_requests` hiện có.

1. Đã chạy truy vấn catalog **chỉ đọc** trên endpoint Supabase cấu hình trong workspace: sáu bảng chính hiện diện và có metadata trọng yếu như mục 2; `face_punch_events` vắng mặt. Chạy [DATABASE_VERIFICATION.sql](DATABASE_VERIFICATION.sql) trên **đúng project production** và lưu biên bản cột, PK/FK/UNIQUE/CHECK, index, RLS, policy, grants, role backend và view trước khi viết/chạy migration. Không chạy migration chỉ dựa vào `CREATE TABLE IF NOT EXISTS`: lệnh đó không phát hiện sai lệch cột/constraint. Nếu production thiếu bảng face hoặc khác endpoint đã xem, lập diff riêng và duyệt SQL cụ thể.
2. **Đề xuất một bảng mới cho punch đã commit** `face_punch_events`: `event_id BIGINT IDENTITY PK`, `scan_log_id BIGINT UNIQUE NOT NULL FK face_scan_logs(id)`, `attendance_id BIGINT NOT NULL FK attendance(id)`, `employee_id TEXT NOT NULL FK employees(employee_id)`, `action TEXT CHECK (check_in/check_out)`, `idempotency_key_hash TEXT NOT NULL`, `actor_user_id TEXT NOT NULL FK users(user_id)`, `kiosk_device_id TEXT NULL FK kiosk_devices(kiosk_device_id)`, `work_date DATE NOT NULL`, `committed_at TIMESTAMPTZ NOT NULL`. UNIQUE `(actor_user_id, idempotency_key_hash)`; index theo attendance và employee/work_date. Một event thành công gắn đúng một scan log success và một attendance row; nhiều event check-in/check-out được phép tham chiếu cùng attendance row. Thất bại chỉ vào `face_scan_logs`, không tạo event thành công. Không lưu frame/embedding hoặc hash của frame.
3. Trình duyệt sinh UUID ngẫu nhiên 128 bit **mỗi ý định bấm**; giữ cùng key và capture trong bộ nhớ chỉ để retry sau timeout, không lưu localStorage. Backend lưu SHA-256 key; **tra event trước inference và kiểm lại trong transaction**. Cùng actor+key+action+device trả biên nhận commit trước đó, không suy luận hay ghi lại; UI tải lại trạng thái attendance hiện tại vì HR có thể đã chỉnh sau lần commit. Cùng key nhưng action/device khác trả 409. Nếu chưa có event, thực hiện mới; hai worker dùng khóa hàng `employees` của matched employee và unique DB để tuần tự hóa, không dựa RAM. Nếu request cũ còn chạy, request retry chờ khóa/unique rồi đọc kết quả; đặt timeout hữu hạn. Key không chứng minh danh tính, chỉ chống gửi lặp. Một key không được dùng cho lần punch khác.
4. Ghi attendance, `face_scan_logs` success và `face_punch_events` **trong một transaction PostgreSQL**, commit một lần. Lỗi trước commit rollback cả ba; timeout client sau commit được giải quyết bằng truy vấn event theo key. Nếu lỗi trước khi nhận diện/DB không sẵn sàng, không xác nhận chấm công. Log thất bại khi DB hoạt động bằng transaction riêng, không tạo log success giả. Cần test race với luồng leave/import/HR adjustment cũ: leave hiện khóa request chứ chưa có khóa chung trên nhân viên/ngày; nếu test cho thấy xung đột hoặc unique error, đồng bộ giao dịch nội bộ các writer sau duyệt, **không đổi API**.
5. Bật RLS và thu hồi quyền `anon, authenticated` cho bảng mới; chỉ cấp quyền tối thiểu cho role backend thực tế. Thêm bảng mới vào danh sách chặn AI SQL. Không đưa bảng face vào Data API cho frontend. Nếu adapter liveness cần challenge nhiều request, cần **thiết kế và duyệt thêm** kho nonce/challenge bền vững; migration bảng thứ hai chưa được giả định khi chưa chọn adapter.
6. `face_profiles.embedding_ciphertext` là TEXT trong cả **schema nguồn** và endpoint đã kiểm tra, đủ chứa ciphertext có tiền tố phiên bản khóa; khóa giữ ngoài DB qua secret manager/KMS, không dùng file `face.key` của demo. `face_consent_records` ghi bản thông báo và hành động; rút consent phải vô hiệu hồ sơ ngay trong cùng giao dịch. Không thay cột hiện có khi chưa có diff đúng production và duyệt.
7. Không tạo `shifts`, không đưa FaceFlow SQLite lên Supabase, không sao chép dữ liệu nhân viên thử nghiệm. SQLite của HR chỉ dùng để chạy phần HR cũ; face trên SQLite phải trả “chưa hỗ trợ” hoặc có schema dev riêng được duyệt.

## 6. API bổ sung (đề xuất, chưa có trong code)

| API | Mục đích và ràng buộc |
| --- | --- |
| `GET /api/face/status` | Trạng thái model/liveness/feature flag cho người đã đăng nhập; không lộ đường dẫn model, key hay danh sách hồ sơ. |
| `POST /api/face/preview` | **Detection + quality** một khuôn mặt, giới hạn tốc độ/kích thước; không matching, không liveness pass, không quyền chấm công. |
| `GET /api/face/profiles/me` và `GET /api/face/profiles/{employee_id}` | Employee chỉ xem trạng thái/consent của mình; HR có `face.manage` xem trạng thái nhân viên trong scope; không trả embedding/ciphertext. |
| `POST /api/face/profiles/me/consent` | Employee tự xác nhận phiên bản thông báo, mục đích và bằng chứng; HR chỉ ghi hộ qua quy trình có chứng cứ được duyệt, không tự khai nhân viên đã đồng ý. |
| `POST /api/face/profiles/{employee_id}/enroll` | HR có `face.manage`, nhân viên active, consent mới nhất còn hiệu lực; 3–4 frame chất lượng; phát hiện trùng; mã hóa embedding; audit. |
| `POST /api/face/profiles/{employee_id}/re-enroll` | HR có `face.manage`, lý do/bằng chứng và consent hợp lệ; thay embedding nguyên tử, khóa model version/checksum, audit; không tự cập nhật vì một lần match lỗi. |
| `POST /api/face/profiles/me/withdraw` và `POST /api/face/profiles/{employee_id}/disable` | Employee tự rút consent; HR có `face.manage` vô hiệu theo quy trình. Withdrawal ghi consent `withdrawn` và ngừng match ngay; xóa ciphertext theo lịch đã duyệt. |
| `GET /api/face/scans/me` và `GET /api/face/scans` | Employee xem kết quả quét của mình ở mức tối thiểu; HR cần cả `face.manage` và `audit.read.business` để xem log nghiệp vụ trong scope. Không trả score/ứng viên/embedding cho employee. |
| `POST /api/face/attendance` | `{action: check_in|check_out, capture, idempotency_key}`; capture mới theo adapter liveness; server detection + matching + liveness + actor/thiết bị, ghi `face_scan_logs`, `attendance`, `face_punch_events` trong một transaction, trả kết quả/409 có mã lỗi. |

Không đổi hợp đồng của `/api/attendance` và `/api/leaves`. Thiết bị kiosk dùng chung cần bước xác thực riêng (secret đã hash/rotate hoặc chứng chỉ), được gán trong `kiosk_devices`, kèm actor có trách nhiệm; hiện màn quản trị thiết bị chưa cấp/kiểm tra secret nên **không bật shared kiosk** ở pha đầu. Pha đầu có thể triển khai luồng tự chấm công trên tài khoản cá nhân, sau khi qua cổng liveness.

## 7. Luồng nghiệp vụ và xung đột

### Đăng ký khuôn mặt

1. Nhân viên xem thông báo mục đích, thời hạn lưu giữ và quyền rút lại; hệ thống ghi consent với phiên bản và bằng chứng. Nếu HR hỗ trợ đăng ký, cần nhân viên xác nhận hiện diện theo quy trình được duyệt.
2. HR `face.manage` chọn đúng nhân viên đang làm việc; backend kiểm tra account/employee active và consent mới nhất là `given`.
3. Camera lấy nhiều frame; engine yêu cầu đúng một mặt, đủ chất lượng, các mẫu cùng người và không trùng hồ sơ active khác. Từ chối an toàn nếu dữ liệu không đủ, không tự chọn người trong ảnh nhiều mặt.
4. Backend mã hóa embedding, lưu metadata model/checksum/preprocessing/threshold, dimension=512, sample_count và consent ID; audit actor, không lưu ảnh thô. Consent, profile và audit phải cùng giao dịch; khóa nhân viên/hồ sơ để không enroll đồng thời với withdrawal. Cập nhật hồ sơ chỉ qua luồng re-enroll có lý do và kiểm soát trùng.
5. Khi rút đồng ý hoặc nghỉ việc: khóa nhân viên/hồ sơ, ghi consent `withdrawn` (nếu chủ thể rút), vô hiệu hồ sơ trong cùng giao dịch và ngừng match ngay ở mọi worker. Xóa ciphertext theo lịch đã duyệt, giữ audit tối thiểu không chứa sinh trắc học. Nếu khóa giải mã bị mất hoặc model đổi không tương thích, không suy đoán embedding cũ; làm re-enroll theo consent mới khi phù hợp.

### Nhận diện và chấm công

1. Người dùng đăng nhập HR, mở camera qua HTTPS, xem hướng dẫn chất lượng; chỉ gửi frame khi chủ động quét. Giao diện không đưa toàn bộ danh sách nhân viên về client.
2. Backend xác thực JWT, permission, scope và feature flag. Với self check-in, `matched_employee_id` phải bằng `current_user.employee_id`; shared kiosk chỉ khi có cơ chế thiết bị riêng. Từ chối tài khoản/nhân viên inactive, consent rút lại, model/profile lệch phiên bản, kết quả mơ hồ hoặc liveness không đạt.
3. Lấy thời điểm **server UTC** sau khi suy luận, chuyển sang timezone công ty đã xác nhận (`Asia/Ho_Chi_Minh` theo schema nguồn mặc định) rồi tính `work_date`/timestamp local đúng dạng cột HR. `attendance_policies.timezone_name` phải được đối chiếu live: view `v_attendance_daily` hiện tính giờ theo `work_start` và không thực hiện chuyển timezone. Nếu có nhiều timezone hoặc policy lệch, dừng punch cho phạm vi đó đến khi thiết kế lại; không âm thầm ghi sai ngày. Kiểm tra holiday/weekend và leave đã duyệt **lại trong transaction**.
4. Transaction khóa hàng `employees` của người nhận diện (kể cả lúc chưa có attendance row), đọc lại consent, account/employee status, leave và attendance; kiểm tra unique và idempotency; ghi scan log success, attendance, event rồi commit. Retry cùng key sau commit trả cùng kết quả; request song song khác key được tuần tự hóa ở cùng nhân viên. Cần kiểm thử tương tác với các writer cũ trước khi khẳng định race đã xử lý hết.
5. Không có dòng ngày: check-in tạo `present`, `source=face_kiosk`, `check_in=giờ server`. Check-out chỉ khi đã check-in bằng face, chưa check-out và `check_out >= check_in`. Chấm công từ nguồn khác, dòng `absent/on_leave/holiday/weekend`, ngày không hợp lệ, checkout trước checkin hoặc ca qua đêm: trả `409` và hướng dẫn HR xử lý; **không ghi đè dữ liệu cũ**. Nhật ký quét thất bại vẫn ghi kết quả an toàn nếu DB sẵn sàng; lỗi DB không được báo thành công.
6. `v_attendance_daily`, báo cáo và anomaly hiện có đọc dòng `attendance` sau commit. HR vẫn dùng API điều chỉnh hiện tại cho ngoại lệ; bất kỳ điều chỉnh nào phải để audit nguồn gốc.

### Ma trận kết quả punch pha đầu

| Tình huống | Kết quả đề xuất |
| --- | --- |
| Check-in đầu tiên, ngày làm việc, chưa có row | Tạo một row `present/face_kiosk` và event success. |
| Check-in trùng key sau timeout | Trả kết quả đã commit; không quét/ghi thêm. |
| Check-in khác key khi đã có row | `409 duplicate`; giữ nguyên giờ đầu. |
| Check-out hợp lệ sau check-in face | Cập nhật cùng row, `check_out >= check_in`, thêm event riêng. |
| Check-out trước check-in hoặc lần hai | `409`; không tạo/sửa row. |
| Approved leave, holiday, weekend, row `absent/on_leave/holiday/weekend` | `409`; HR đối soát ngoại lệ, không tự đảo trạng thái. |
| Employee/account inactive, consent withdrawn, model mismatch, matching mơ hồ, liveness fail | Chặn trước ghi; không xác nhận công. |
| Hai thiết bị/worker cùng quét | Khóa hàng nhân viên + unique DB; một thao tác hợp lệ, thao tác còn lại retry idempotent hoặc `409`. |
| HR đã sửa row (`hr_adjusted`) hoặc dữ liệu import/manual | `409`; không ghi đè. HR quyết định qua luồng điều chỉnh hiện có. |
| DB lỗi trước commit | Rollback success log/attendance/event; nếu client timeout, retry cùng key kiểm tra event; không tuyên bố thành công khi chưa biết commit. |

### Fallback không dùng sinh trắc học

Đây là **quy trình vận hành đề xuất**, chưa phải màn hình self-service có sẵn. Khi webcam hỏng, người chưa đăng ký, nhận diện không ra, liveness fail, mất mạng hoặc backend không chạy, UI báo “chưa ghi công” và hướng dẫn nhân viên nộp chứng từ giờ đến/về theo kênh HR được duyệt (ví dụ biểu mẫu giấy/kênh nội bộ). Khi hệ thống phục hồi, HR đối soát: nếu chưa có row, dùng **import attendance template/preview/confirm hiện có** để tạo; nếu đã có row, dùng `PATCH /api/attendance/{id}` với lý do và audit. Không ghi công offline rồi tự đồng bộ một cách mù quáng; không bắt buộc sinh trắc học để được xét công hợp lệ. HR phải duyệt mẫu chứng từ, người phê duyệt và SLA trước pilot.

## 8. Bảo vệ dữ liệu sinh trắc học

- **Mã hóa:** embedding float32 chuẩn hóa được serialize có version/dimension/checksum, mã hóa xác thực ở backend (AEAD/envelope). Ciphertext có key ID/version; khóa dữ liệu do KMS/secret manager cấp, không lưu cùng DB hay frontend, không dùng file `face.key` của FaceFlow. Rotation: khóa mới cho enrollment mới, đọc khóa cũ tạm thời, re-encrypt theo batch có kiểm tra, audit và phương án khôi phục; không đổi model/embedding khi chỉ xoay khóa.
- **Tối thiểu hóa:** không lưu frame webcam gốc theo mặc định; không đưa ảnh, embedding, ciphertext, khóa, full payload hoặc danh sách ứng viên vào log/tracing/analytics. `face_scan_logs` chỉ giữ mã kết quả, actor, matched ID khi phù hợp, model version và score theo quyền tối thiểu; thời hạn lưu do HR/pháp chế nội bộ phê duyệt.
- **Consent và xóa:** luôn kiểm tra hành động consent mới nhất, không chỉ cờ `consent_given`. Withdrawal vô hiệu profile ngay, sau đó xóa ciphertext theo lịch được duyệt; lưu chứng cứ consent/withdraw và audit tối thiểu. Nhân viên có thể xem trạng thái hồ sơ của mình; không nhận embedding.
- **Giới hạn truy cập:** backend kiểm tra role ∩ permission ∩ scope; DB chỉ backend truy cập, rà RLS/grant/role bypass trên Supabase live. Rate limit dùng kho dùng chung giữa worker theo actor/IP/thiết bị, giới hạn frame và megapixel, timeout inference; không dựa cooldown RAM demo.
- **Phản ứng sự cố:** nếu lộ key/model hoặc phát hiện false accept, tắt feature flag punch, khóa/rotate key khi cần, điều tra event và cho HR đối soát chấm công; không xóa audit hợp lệ để che sự cố.

## 9. Phân quyền

| Vai trò | Consent/hồ sơ | Enroll/re-enroll/disable | Chấm công face | Lịch sử scan và attendance |
| --- | --- | --- | --- | --- |
| Employee | Xem trạng thái và tự đồng ý/rút của **mình**; không đọc embedding | Không tự enroll/disable qua HR API | Chỉ mình với `attendance.face_checkin` | Scan outcome tối thiểu và attendance của mình |
| Manager | Như employee cho chính mình | Không quản lý hồ sơ nhân viên, kể cả trong phòng; ngoài phòng càng không | Chỉ mình | Scan của mình; attendance phòng ban theo permission/scope hiện có |
| HR | Xem trạng thái theo `face.manage`; không tự khai consent thay nhân viên nếu thiếu chứng cứ | Có `face.manage` và quy trình chứng từ; re-enroll có lý do, disable có audit | Chỉ mình với `attendance.face_checkin` | Log nghiệp vụ với `face.manage` **và** `audit.read.business`; attendance theo quyền HR; chỉnh sửa chỉ bằng `attendance.adjust`, role HR, không tự sửa |
| Executive | Không mặc định | Không | Không mặc định | Attendance đọc theo quyền hiện có; không xem scan/biometrics |
| Admin | Không mặc định | Không; `kiosk.manage` chỉ quản lý thiết bị | Không mặc định | Không đọc scan/biometrics hoặc chỉnh attendance mặc định |

Mỗi API kiểm tra cả permission **và** vai trò/scope/quan hệ sở hữu ở backend, không suy từ menu. `face.manage` không tự mở quyền xem log toàn công ty nếu role bị cấp nhầm; `audit.read.business` cũng không tự mở embedding. Quyền kiosk không tự cấp quyền đọc hoặc giải mã face profile. Tài khoản HR bị hạ quyền, khóa tài khoản hoặc nhân viên nghỉ việc phải mất quyền ở request tiếp theo. Manager tuyệt đối không quản lý người ngoài phòng; trong pha đầu manager cũng không được enroll nhân viên cùng phòng.

## 10. Danh sách file dự kiến sau khi kế hoạch được duyệt

| Tạo mới | Vai trò |
| --- | --- |
| `backend/app/api/face.py` | Endpoint và dependency auth/validation cho face. |
| `backend/app/services/face_engine.py` | Adapter InsightFace, model lifecycle, detection/embedding và kiểm tra chất lượng. |
| `backend/app/services/face_liveness.py` | Adapter liveness độc lập, fail closed và challenge nếu nhà cung cấp yêu cầu. |
| `backend/app/services/face_profile_service.py` | Consent, enroll, match, crypto và quản lý hồ sơ. |
| `backend/app/services/face_attendance_service.py` | Quy tắc attendance, giao dịch, idempotency, audit. |
| `backend/app/schemas/face.py` | Request/response riêng, giới hạn payload. |
| `backend/app/db/face_integration_migration.sql` hoặc migration tương đương trong hệ thống hiện có | Bảng event và quyền DB sau khi xác minh schema live; thêm challenge store nếu adapter yêu cầu và được duyệt riêng. |
| `frontend/src/hooks/useFaceCamera.ts`, `frontend/src/components/FaceCamera.tsx` | Camera, overlay, cleanup, trạng thái chất lượng. |
| `frontend/src/pages/FaceEnrollmentPage.tsx`, `frontend/src/pages/FaceCheckinPage.tsx` | Giao diện HR enrollment và self check-in. |
| `backend/tests/test_face_*.py`, kiểm thử frontend tương ứng | Kiểm thử nghiệp vụ, bảo mật, race và UI. |

| Sửa có giới hạn | Lý do |
| --- | --- |
| `backend/app/main.py`, `frontend/src/App.tsx`, `frontend/src/config/navigation.ts` | Gắn router/route và guard theo quyền hiện có. |
| `backend/app/core/config.py` | Cấu hình model, feature flag, secret manager, giới hạn request. |
| `backend/app/db/migrations.py`, `backend/app/db/schema_postgres.sql` | Đăng ký migration cộng thêm và đồng bộ schema khai báo, không sửa bảng HR cũ. |
| `backend/app/services/sql_guard.py` | Chặn bảng face mới khỏi truy vấn AI. |
| `frontend/src/pages/AttendancePage.tsx` | Chỉ thêm lối vào hoặc trạng thái nguồn face nếu cần; không đổi luồng điều chỉnh HR. |
| Tệp dependency/backend deployment | Khóa phiên bản InsightFace/ONNX và cung cấp model hợp lệ có checksum; không tự tải model khi khởi động production. |

`core/permissions.py` đã có quyền cần thiết; chỉ sửa nếu sau review quyết định tạo quyền riêng cho consent hoặc vận hành kiosk. `KioskDevicesPage.tsx` giữ vai trò quản trị thiết bị, không biến thành trang enrollment.

## 11. Kế hoạch kiểm thử và phát hành

1. **Kiểm chứng trước migration:** dump schema metadata chỉ đọc trên Supabase, đối chiếu bảng/index/RLS/grant với source; rà dữ liệu trùng/thiếu consent. Backup và quy trình rollback migration cộng thêm được phê duyệt riêng.
2. **Unit:** giải mã frame lỗi/quá lớn, nhiều hoặc không có mặt, quality, embedding dimension, cosine threshold/margin, duplicate enrollment, consent rút lại, model mismatch, mã hóa/rotation. Dùng embedding giả, không dùng ảnh nhân viên thật trong CI.
3. **API/RBAC:** ma trận 5 vai trò; tự chấm công người khác, HR không có `face.manage`, admin chỉ `kiosk.manage`, account inactive, token bị thu hồi, device giả mạo, rate limit, hình ảnh lỗi, không lộ ciphertext/ID người khác.
4. **PostgreSQL integration:** test trên project/schema thử nghiệm với schema gần production; transaction rollback, unique một ngày, retry cùng key, hai request đồng thời, leave đã duyệt, ngày lễ/cuối tuần, nguồn import/manual, HR adjustment, scan log và link event. Xác nhận RLS/grants bằng role thực tế. SQLite HR test cũ vẫn phải xanh; face trên SQLite trả trạng thái rõ ràng hoặc có schema dev riêng được duyệt.
5. **Frontend/E2E:** Chrome/Edge camera permission, không có camera, camera mất giữa chừng, đổi camera, cleanup khi đổi trang, HTTPS, kết quả lỗi/409 và accessibility cơ bản; không lưu frame trong localStorage/console/network log.
6. **Đánh giá mô hình:** tập ảnh có đồng ý và đại diện điều kiện ánh sáng/thiết bị thực tế; đo false accept/false reject, ambiguity, latency và tải CPU/GPU. Hiệu chuẩn threshold/margin độc lập; **không chọn sẵn** `0.45` demo hay `0.62` HR. Kiểm thử liveness chống ảnh in, màn hình và video phát lại trước khi bật ghi attendance.
7. **Phát hành theo cổng:** migration → API/React tắt bằng feature flag → thử enrollment/recognition không ghi attendance ở môi trường thử → kiểm thử liveness/bảo mật/vận hành → pilot giới hạn → bật production có giám sát và nút tắt nhanh. Chạy regression backend/frontend HR, đặc biệt attendance, leave, import, anomaly, report.

Danh sách ca, kết quả mong đợi và ngưỡng nghiệm thu đề xuất nằm trong [ACCEPTANCE_TEST_PLAN.md](ACCEPTANCE_TEST_PLAN.md); thứ tự triển khai và rollback trong [IMPLEMENTATION_ROADMAP.md](IMPLEMENTATION_ROADMAP.md). Chưa có kết quả đo thực tế nên không tuyên bố độ chính xác hay khả năng chống giả mạo.

## 12. Rủi ro và cách xử lý

| Rủi ro | Xử lý/gate |
| --- | --- |
| Model `buffalo_l` dùng cho thương mại | Code InsightFace và model có điều kiện giấy phép khác nhau. Xác minh quyền dùng model hoặc chọn model có giấy phép phù hợp **trước triển khai production**; xem [thông báo chính thức của InsightFace](https://github.com/deepinsight/insightface#license). |
| Ảnh/video giả mạo, liveness chưa có trong FaceFlow | Feature flag khóa ghi attendance nếu `liveness_required=true` mà chưa có pipeline đạt yêu cầu; đánh giá addon/giải pháp riêng và kiểm thử tấn công. |
| Lộ dữ liệu sinh trắc học hoặc khóa mã hóa | Mã hóa ứng dụng với khóa versioned trong KMS/secret manager, TLS, RBAC, RLS/grant, giới hạn người giải mã, không lưu ảnh, audit truy cập, lịch xóa và quy trình rút consent. [Supabase RLS](https://supabase.com/docs/guides/database/postgres/row-level-security) và [Vault](https://supabase.com/docs/guides/database/vault) là tài liệu tham khảo; dùng Vault chỉ sau khi đánh giá ranh giới quyền truy cập/giải mã. |
| Kết nối backend hiện dùng `postgres`/`BYPASSRLS` | Xác minh role runtime production; API phải kiểm tra quyền ở server, không dựa RLS của role này. Đánh giá role DB tối thiểu trước pilot, thử thực tế quyền `anon`/`authenticated` và role backend. |
| Sai nhận diện/ngưỡng khác giữa demo và HR | Đo FAR/FRR trên dữ liệu được phép dùng, khóa phiên bản model/threshold với profile, từ chối kết quả sát ngưỡng hoặc nhiều ứng viên. |
| Race condition hoặc ghi đè attendance/leave | Transaction + khóa, unique/index, idempotency, kiểm tra lại leave/status ngay trước ghi; trả 409 và chuyển HR xử lý ngoại lệ. |
| Timezone, ca qua đêm, nhiều ca | Lấy giờ server theo policy, kiểm thử DST/biên ngày; pha đầu giới hạn một ngày một dòng và ca trong ngày; trường hợp chưa hỗ trợ trả 409 rõ ràng. |
| Tải model trên nhiều worker làm chậm HR | Đo memory/latency, giới hạn concurrent inference và request size; tách worker inference sau khi có số liệu, không để lỗi model làm sập API HR cũ. |
| Schema live khác source | Kiểm tra catalog chỉ đọc trước migration; dừng nếu khác biệt, không chạy SQL suy đoán. |

## 13. Quyết định cần duyệt trước khi viết code

1. Pha đầu **self check-in có JWT**; shared kiosk chờ thiết kế xác thực thiết bị và trách nhiệm người vận hành.
2. Chỉ bật chấm công production khi **liveness đạt kiểm thử** và giấy phép model được giải quyết; có thể thử giao diện/nhận diện không ghi attendance trước.
3. Giữ nguyên bảng HR; đối chiếu ba bảng face trong schema nguồn với Supabase live, rồi mới quyết định migration `face_punch_events` và challenge store (nếu adapter liveness cần).
4. Chọn quy trình consent, thời hạn lưu embedding/scan log, chứng từ fallback và người xử lý ngoại lệ trước khi thu thập dữ liệu thật.
5. Phê duyệt loại liveness, bộ dữ liệu/ngưỡng nghiệm thu, ngân sách hiệu suất và phạm vi pilot. Không đặt sẵn threshold nhận diện production khi chưa có đo lường.

Tài liệu này **không phải migration chạy được** và không có thay đổi code/schema đi kèm. Mọi triển khai chờ duyệt kế hoạch.
