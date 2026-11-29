# FaceFlow — demo chấm công webcam bằng InsightFace

Ứng dụng độc lập trong `experiments/face_webcam_demo/`. Webcam lấy hình thật qua WebRTC trong trình duyệt; FastAPI xử lý frame bằng InsightFace `buffalo_l` trên CPU. Demo có đăng ký khuôn mặt, nhận diện, check-in/check-out và SQLite riêng. Không kết nối ứng dụng hoặc database khác.

## Chạy trên Windows

Yêu cầu Python 3.12, trình duyệt Chrome/Edge có webcam và bản clone InsightFace tại `../../third_party/insightface`. Tại **thư mục gốc demo**:

```powershell
cd experiments/face_webcam_demo
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
.\.venv\Scripts\python.exe backend\main.py
```

Mở **http://127.0.0.1:8766/**. Nếu đang ở thư mục gốc repository và chưa có InsightFace clone:

```powershell
git clone --depth 1 https://github.com/deepinsight/insightface.git third_party/insightface
```

Model `buffalo_l` được InsightFace tự tải khi chạy lần đầu nếu chưa có tại `models/models/buffalo_l/`. Máy đang phát triển đã có 5 file ONNX trong thư mục này; chúng không được đưa vào Git. Cần internet cho lần tải model đầu tiên trên máy khác. Backend chỉ nghe `127.0.0.1:8766`; không mở ra mạng LAN.

Khóa mã hóa embedding được tạo tự động tại `data/face.key` lần đầu khởi động. Có thể thay bằng biến môi trường `FACE_DEMO_KEY` dạng Fernet. **Giữ khóa riêng và sao lưu cùng database**; mất khóa thì không đọc được các embedding đã lưu. File khóa, `data/demo.db`, model, ảnh thử nghiệm và `.venv` đều được `.gitignore` bỏ qua.

## Thử quy trình

1. Vào **Đăng ký nhân viên**, nhập mã, tên, phòng ban, chức vụ rồi bấm **Tạo hồ sơ nhân viên**. Chỉ dùng người đã đồng ý tham gia thử nghiệm.
2. Bấm **Bật camera**, cấp quyền camera trong trình duyệt. Chọn thiết bị trong danh sách nếu có nhiều webcam.
3. Đánh dấu xác nhận đồng ý, bấm **Bắt đầu đăng ký khuôn mặt**. Hệ thống thu 4 frame khác nhau, mỗi frame cần đúng một mặt rõ và đủ sáng. Ảnh gốc không được lưu.
4. Vào **Face Kiosk**, bật camera, đứng một mình trước camera rồi bấm **Nhận diện khuôn mặt**. Nếu đủ ngưỡng thử nghiệm, tên và mã nhân viên hiện bên phải.
5. Bấm **CHECK-IN**. Để thử **CHECK-OUT**, bấm nhận diện lại rồi bấm CHECK-OUT. Mỗi token nhận diện chỉ dùng một lần trong 45 giây.
6. Xem **Tổng quan**, **Danh sách nhân viên** và **Lịch sử chấm công**. Tắt/mở lại server, dữ liệu SQLite vẫn còn.

Camera hiển thị video trực tiếp. Bản xem trước gửi tối đa 2 frame/giây đến backend, có thể chỉnh 1–3 frame/giây trong **Cài đặt**. Nhận diện và ghi chấm công chỉ diễn ra khi bấm nút tương ứng, không tự tạo lượt chấm công từ bản xem trước. Nếu không có webcam, ứng dụng vẫn mở được nhưng sẽ báo lỗi thiết bị/quyền. Trình duyệt yêu cầu `localhost` hoặc `127.0.0.1` để cho phép camera trên HTTP.

## Cấu trúc

```text
backend/main.py                FastAPI và các endpoint
backend/face_engine.py         Một instance InsightFace CPU, kiểm tra frame/chất lượng
backend/face_service.py        Đăng ký, cosine similarity, token nhận diện ngắn hạn
backend/attendance_service.py  Giao dịch check-in/check-out một phiên mỗi ngày
backend/database.py            SQLite, schema và mã hóa Fernet
backend/config.py              Đường dẫn và ngưỡng thử nghiệm
backend/tests/                 Test logic và API với model giả, database tạm
frontend/                      Giao diện HTML/CSS/JS dùng webcam thật
data/demo.db                   Database demo riêng (tạo lúc chạy)
data/face.key                  Khóa mã hóa riêng (tạo lúc chạy)
models/models/buffalo_l/       Model ONNX (không đưa vào Git)
```

Các API chính: `GET /api/health`, `GET /api/face/status`, `POST /api/face/preview`, `POST /api/employees`, `GET /api/employees`, `POST /api/face/enroll`, `POST /api/face/recognize`, `POST /api/attendance/check-in`, `POST /api/attendance/check-out`, `GET /api/attendance`, `GET /api/scan-logs`, `DELETE /api/face/profiles/{employee_id}`. Swagger: **http://127.0.0.1:8766/api/docs**.

Frontend không gửi `employee_id` khi chấm công. Sau khi InsightFace nhận diện, backend cấp token ngẫu nhiên ngắn hạn gắn với nhân viên trong bộ nhớ. Nút chấm công chỉ gửi token; backend dùng token một lần, kiểm tra hồ sơ còn tồn tại và ghi SQLite trong giao dịch. Không có ảnh gốc hoặc embedding thô trong phản hồi API.

## Kiểm thử

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s backend\tests -v
.\.venv\Scripts\python.exe -m pip check
node --check frontend\app.js
```

Đã kiểm tra: 10 test logic/API với database tạm qua; model `buffalo_l` nạp được trên CPU; API `/api/face/preview` phát hiện 6 khuôn mặt trong ảnh mẫu công khai `t1.jpg`. **Chưa xác nhận webcam vật lý, đăng ký và nhận diện người thật trên máy này** cho đến khi người dùng cấp quyền camera và thử trực tiếp. Test dùng ảnh/model giả trong bộ test không ghi dữ liệu nhân viên vào `data/demo.db`.

## Giới hạn và xóa dữ liệu

- Đây là demo cục bộ, **không có đăng nhập quản trị**. Không đưa máy chủ lên LAN/Internet hoặc dùng dữ liệu khuôn mặt thật nếu chưa có sự đồng ý.
- Ngưỡng cosine mặc định `0.45`, khoảng cách với kết quả thứ hai `0.06` chỉ là giá trị thử nghiệm. Có thể chỉnh bằng `FACE_DEMO_MATCH_THRESHOLD` và `FACE_DEMO_SECOND_BEST_MARGIN`; cần hiệu chuẩn bằng dữ liệu thử riêng trước khi tin cậy.
- Kiểm tra số mặt, kích thước và độ sáng **không phải liveness detection**. Ảnh/video giả có thể đánh lừa demo. Không dùng để quyết định chấm công thật.
- Mỗi nhân viên có tối đa một phiên check-in/check-out mỗi ngày theo giờ UTC+07. Chưa xử lý ca qua đêm và nhiều ca.
- Vào **Danh sách nhân viên** để xóa embedding của một người. Để xóa toàn bộ dữ liệu demo, tắt server (`Ctrl+C`) rồi xóa `data/demo.db` và `data/face.key`. Thao tác này không thể khôi phục nếu không có bản sao lưu.
- Mã nguồn InsightFace có giấy phép riêng với pretrained model. `buffalo_l` công khai được nêu là dùng cho nghiên cứu phi thương mại trong [README chính thức](https://github.com/deepinsight/insightface#license); cần quyền sử dụng phù hợp trước khi triển khai thương mại.
