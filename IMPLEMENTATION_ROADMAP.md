# Lộ trình triển khai FaceFlow vào HR (chỉ là kế hoạch)

**Điều kiện đầu tiên:** chủ dự án duyệt `INTEGRATION_PLAN.md` và các quyết định còn mở. Chưa có code/migration trong đợt này. FaceFlow tiếp tục tồn tại độc lập ở `experiments/face_webcam_demo`.

| Giai đoạn | Công việc sau khi được duyệt | Bàn giao và gate để đi tiếp | Rollback/giới hạn ảnh hưởng |
| --- | --- | --- | --- |
| 0. Xác minh | Metadata đã đọc trên Supabase endpoint cấu hình trong workspace. Chạy lại `DATABASE_VERIFICATION.sql` trên **đúng project production**, xác nhận role backend runtime, so sánh catalog với schema nguồn; chốt consent, model license, liveness, timezone, ngưỡng nghiệm thu. | Biên bản diff DB, role/grants/RLS, quyết định bảo mật và giấy phép. **Dừng** nếu catalog khác hoặc model chưa hợp lệ. | Không ghi database; không tác động HR. |
| 1. Nền tảng | Viết migration cộng thêm cho bảng liên kết event và, nếu liveness cần, kho challenge bền vững; review SQL, backup, test trên DB thử. Khóa dependency/model checksum và feature flag mặc định off. | Migration idempotent trên DB thử, kiểm tra trước/sau/rollback, regression HR xanh. | Không chạy production migration trong giai đoạn chuẩn bị; có script rollback được review riêng. |
| 2. Hồ sơ/consent | Đưa Face Engine qua adapter HR; API consent, enroll, re-enroll, withdraw; mã hóa key versioned; giao diện HR enrollment và nhân viên xem trạng thái. | Test RBAC, consent rút lại, duplicate, key rotation, model mismatch; không lưu ảnh thô. | Feature flag off; giữ API attendance cũ. |
| 3. Nhận diện thử | Detection và matching ở môi trường thử hoặc nhóm pilot đã đồng ý, **không ghi attendance**. Thu thập số liệu có kiểm soát để hiệu chuẩn threshold/margin và khảo sát CPU/RAM. | Báo cáo FAR/FRR, unknown/ambiguous, latency, cấu hình model/threshold được phê duyệt. | Tắt endpoint thử; xóa dữ liệu thử theo chính sách. |
| 4. Liveness và nghiệp vụ punch | Tích hợp liveness được chọn, kiểm thử ảnh/video giả. Viết giao dịch chấm công PostgreSQL, idempotency, link event/log; kiểm thử race với leave/import/HR adjustment. | Toàn bộ test P0/P1 và security gate trong `ACCEPTANCE_TEST_PLAN.md` đạt trên DB thử; fallback HR được duyệt. | Endpoint ghi công vẫn off; không thay thế GET/PATCH attendance hiện tại. |
| 5. Pilot có kiểm soát | Bật theo nhóm/thiết bị đã duyệt trên production sau migration và backup được phê duyệt; giám sát lỗi, xung đột, false match, CPU/RAM, quy trình fallback. | Biên bản pilot và quyết định mở rộng; không có sự cố bảo mật/chấm công nghiêm trọng chưa xử lý. | Kill switch tắt face punch ngay, HR import/adjust xử lý chứng từ; dữ liệu đã commit giữ audit. |
| 6. Mở rộng | Mở rộng từng nhóm, vận hành key rotation, retention/withdrawal, rà soát quyền định kỳ. Shared kiosk chỉ là dự án sau khi có xác thực thiết bị và quy trình vận hành. | Dashboard vận hành, runbook, đào tạo HR và kênh xử lý ngoại lệ. | Tắt feature flag mà không rollback attendance hợp lệ. |

## Thứ tự thay đổi dự kiến

1. Xác minh database live và quyết định bảo mật/pháp lý nội bộ.
2. Thiết kế migration cộng thêm và chiến lược rollback trên bản sao DB thử.
3. Face Engine + mã hóa + consent/enrollment, giữ chấm công off.
4. Đo nhận diện và chọn threshold, liveness.
5. Dịch vụ punch và UI; tích hợp với dữ liệu HR, regression và test bảo mật.
6. Pilot, nghiệm thu, sau đó mới cân nhắc production rộng và shared kiosk.

## Phụ thuộc phải giải quyết

- **Dữ liệu live:** kết nối read-only đã xác nhận metadata trên endpoint cấu hình workspace; vẫn phải xác nhận đúng project/role runtime production trước migration.
- **Model:** quyền dùng model và checksum/version được chốt trước khi sử dụng dữ liệu thật.
- **Liveness:** chọn giải pháp có thể kiểm thử; nếu cần challenge nhiều request thì thiết kế kho trạng thái/replay ở PostgreSQL hoặc kho dùng chung trước khi triển khai.
- **Con người/quy trình:** HR duyệt consent, fallback và thời hạn lưu; không ép nhân viên dùng sinh trắc học khi có ngoại lệ hợp lệ.
