# Kiểm tra trước khi demo

Từ thư mục gốc chạy `python backend/scripts/doctor.py` với đúng Python environment dùng cho backend. Lệnh chỉ đọc cấu hình và kiểm tra thư viện, model, khóa cùng hai bộ dependency frontend. Dòng `MISSING` là việc cần xử lý trước demo. Không chạy seed `--reset` trên dữ liệu muốn giữ.

`backend/requirements.txt` cài API/RAG/test, nhưng **chưa cài InsightFace và OpenCV**. Với kiosk nhận diện thật, chạy `pip install -r backend/requirements-face.txt` trong cùng environment backend, rồi `python backend/scripts/download_face_model.py` để tải `buffalo_l` từ bản phát hành chính thức vào cache local (không đưa lên Git). Có thể đặt model đã tải sẵn trong `FACE_MODEL_ROOT/models/buffalo_l/` để không cần tải. Mỗi máy cần khóa `FACE_ENCRYPTION_KEY` hợp lệ; lưu khóa ngoài Git và sao lưu an toàn. Không thay khóa khi đã có embedding vì hồ sơ cũ sẽ không giải mã được.

Cài frontend bằng `npm ci` riêng trong `frontend/` và `kiosk-frontend/`. Nếu Windows báo `EPERM` trên `node_modules`, đóng Vite/Node và terminal đang dùng thư mục đó rồi cài lại. Chạy migration bằng `python -m app.db.migrations` khi đã cấu hình database. Kiosk trên điện thoại hoặc máy khác cần HTTPS để trình duyệt cấp quyền camera.

Nếu nâng cấp từ prototype YuNet/SFace cũ, migration giữ hai bảng cũ dưới tên `face_profiles_legacy_yunet` và `face_scan_logs_legacy_yunet`, rồi tạo schema InsightFace mới. Embedding 128 chiều cũ không dùng trực tiếp với model 512 chiều; HR cần đăng ký lại có sự đồng ý của nhân viên. Sao lưu database trước khi chạy migration trên dữ liệu quan trọng.

**Phạm vi hiện tại:** HR Portal quản lý nhân sự, công, phép, cảnh báo, báo cáo, AI và đăng ký khuôn mặt; kiosk độc lập thực hiện quét và ghi công qua chung backend/database. Liveness đa khung hình chỉ hoạt động khi model landmark được nạp và chính sách bật; PAD ONNX là tùy chọn. Cần thử ảnh in, ảnh điện thoại, video phát lại và đo độ chính xác/tốc độ trên thiết bị thật trước khi kết luận chất lượng.

Để demo tập trung, nên trình bày 1 luồng xuyên suốt: HR đăng ký có đồng ý → kiosk nhận diện → attendance cập nhật → cảnh báo/báo cáo truy vấn lại. Các màn hình RAG, quản trị hệ thống và import là phần mở rộng, có thể giới thiệu sau luồng chính.
