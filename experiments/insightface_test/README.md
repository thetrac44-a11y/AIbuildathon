# Thử nghiệm InsightFace độc lập

Thư mục này kiểm tra phát hiện khuôn mặt, trích xuất embedding và tính cosine similarity. Có giao diện web **chạy cục bộ** để chụp webcam hoặc chọn ảnh; không kết nối database hay tích hợp với ứng dụng khác.

## InsightFace và cấu trúc thư mục

InsightFace là bộ công cụ nhận diện/phân tích khuôn mặt. Thử nghiệm này dùng `FaceAnalysis` với model pack `buffalo_l`, chỉ nạp hai module **detection** và **recognition**, chạy bằng ONNX Runtime CPU.

```text
third_party/insightface/             Repository chính thức, clone riêng, không đưa vào Git dự án HR
experiments/insightface_test/
  .venv/                             Môi trường Python riêng (Git bỏ qua)
  .cache/insightface/models/buffalo_l/ Model ONNX và ZIP tải về (Git bỏ qua)
  images/                            Đặt ảnh cá nhân thử nghiệm tại đây (Git bỏ qua)
  outputs/                           Ảnh vẽ bounding box (Git bỏ qua)
  model_utils.py                     Đọc ảnh và khởi tạo model dùng chung
  test_image.py                      Kiểm tra một ảnh
  compare_images.py                  So sánh hai ảnh có đúng một khuôn mặt mỗi ảnh
  web_app.py                         Máy chủ web kiểm thử, chỉ nghe 127.0.0.1
  web/index.html                     Giao diện chụp webcam, tải ảnh và xem kết quả
  requirements.txt                   Cài package từ bản clone và ONNX Runtime CPU
```

Repository được clone ở commit `c6c3af7bd2d0a0bf4b78c78437357f3521aa5d52` (bản Python package 2.1). Bản clone là checkout riêng được bỏ qua trong Git dự án chính; không tạo submodule để giữ thử nghiệm tách khỏi metadata của dự án HR.

## Cài đặt trên Windows PowerShell

Tại thư mục gốc dự án:

```powershell
git clone --depth 1 https://github.com/deepinsight/insightface.git third_party/insightface
Set-Location experiments/insightface_test
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

Nếu PowerShell chặn `Activate.ps1`, dùng trực tiếp `.\.venv\Scripts\python.exe` thay cho `python` trong các lệnh dưới đây. Môi trường ảo này không cài gì vào Python của backend.

## Tải và kiểm tra model

Lần chạy `test_image.py` đầu tiên tự tải `buffalo_l.zip` từ GitHub Release chính thức vào `.cache/insightface/models/`, rồi giải nén thành `.cache/insightface/models/buffalo_l/`. Model pack tương đối lớn; cần kết nối mạng và đủ dung lượng cho cả ZIP lẫn các file đã giải nén. Các file này được Git bỏ qua.

Có thể kiểm tra phiên bản và các provider mà ONNX Runtime hỗ trợ:

```powershell
python -c "import insightface, onnxruntime as ort; print(insightface.__version__, ort.__version__, ort.get_available_providers())"
```

Danh sách provider *có thể* có thêm provider khác, nhưng hai script truyền tường minh `providers=['CPUExecutionProvider']` và kiểm tra session detection/recognition thực sự chỉ dùng `CPUExecutionProvider`. Dòng `Model Status: READY` chỉ xuất hiện sau khi nạp đủ model ONNX và khởi tạo thành công.

## Giao diện web kiểm thử

Từ thư mục `experiments/insightface_test`, chạy:

```powershell
.\.venv\Scripts\python.exe .\web_app.py
```

Mở **http://127.0.0.1:8765/**. Giao diện có hai chế độ:

- **Phát hiện khuôn mặt:** chọn ảnh, kéo thả, dùng ảnh mẫu 6 mặt hoặc chụp bằng webcam; nhấn **Phân tích ảnh** để xem khung mặt, điểm phát hiện và kích thước embedding.
- **So sánh hai ảnh:** chọn/chụp hai ảnh, mỗi ảnh đúng một khuôn mặt; nhấn **So sánh hai ảnh** để xem cosine similarity. Điểm này không tự kết luận danh tính.

Trình duyệt sẽ xin quyền camera khi bạn nhấn **Chụp bằng webcam**. Camera chỉ hoạt động trên `127.0.0.1`/`localhost` hoặc ngữ cảnh bảo mật được trình duyệt hỗ trợ. Máy chủ chỉ nghe loopback, không đưa ảnh lên dịch vụ đám mây. Ảnh chụp/tải lên và embedding được xử lý trong bộ nhớ, không lưu vào `images/` hoặc `outputs/`. Nhấn `Ctrl+C` trong cửa sổ PowerShell để tắt máy chủ.

## Chạy thử một ảnh

Đặt ảnh của bạn vào `images/`, rồi chạy:

```powershell
python test_image.py --image images/person.jpg
```

Ảnh kết quả được lưu tại `outputs/person_result.jpg`. Script in số khuôn mặt, bounding box, detection score, kích thước và tính hợp lệ của embedding. Nếu không phát hiện khuôn mặt, script báo `Detected faces: 0` và trả exit code `2`; đây không phải kết quả nhận diện thành công.

Thử ngay bằng ảnh mẫu công khai có sẵn trong repository (không cần chép vào `images/`):

```powershell
python test_image.py --image ../../third_party/insightface/python-package/insightface/data/images/t1.jpg
```

## So sánh hai ảnh

Mỗi ảnh phải chứa **đúng một khuôn mặt**:

```powershell
python compare_images.py --image1 images/person1.jpg --image2 images/person2.jpg
```

Script chuẩn hóa hai embedding rồi in cosine similarity, không gán nhãn “cùng người” hoặc “khác người”. Nếu một ảnh có 0 hoặc nhiều hơn 1 khuôn mặt, script dừng và yêu cầu chọn ảnh rõ ràng.

Ví dụ với hai ảnh công khai của repository:

```powershell
python compare_images.py --image1 ../../third_party/insightface/cpp-package/inspireface/test_res/data/search/Teresa_Williams_0001_1k.jpg --image2 ../../third_party/insightface/cpp-package/inspireface/test_res/data/search/Mary_Katherine_Smart_0001_5k.jpg
```

## Kết quả đã xác minh trên máy này

| Mục | Kết quả |
|---|---|
| Windows / Python | Windows NT 10.0.26300, Python 3.12.10 |
| InsightFace từ clone | 2.1 |
| ONNX Runtime CPU | 1.32.0 |
| Model pack | `buffalo_l`, 5 file ONNX, khởi tạo thành công |
| Ảnh `t1.jpg` | 6 khuôn mặt, mỗi embedding 512 chiều hợp lệ; ảnh kết quả trong `outputs/t1_result.jpg` |
| Hai ảnh mẫu một mặt | Cosine similarity `0.076434`; chỉ là phép đo thử nghiệm, không phải kết luận danh tính |

## Xử lý lỗi thường gặp

- **`ModuleNotFoundError`**: kiểm tra đã kích hoạt `.venv` hoặc gọi trực tiếp `.\.venv\Scripts\python.exe`; cài lại `requirements.txt` từ thư mục thử nghiệm.
- **Không tải được model**: kiểm tra kết nối GitHub Release; có thể tải thủ công `buffalo_l.zip` từ [model-zoo release](https://github.com/deepinsight/insightface/releases/tag/model-zoo) và giải nén vào `.cache/insightface/models/buffalo_l/`.
- **Lỗi DLL của ONNX Runtime trên Windows**: kiểm tra Microsoft Visual C++ 2019 runtime và kiến trúc Python 64-bit.
- **`Detected faces: 0`**: thử ảnh sáng hơn, mặt lớn hơn, ít che khuất hơn. Một ảnh trong repository (`Tom_Hanks_54745.png`) cũng cho kết quả 0 với model/thiết lập hiện tại.
- **Ảnh nhiều mặt khi so sánh**: dùng ảnh khác chỉ có một mặt. Script cố ý không chọn một mặt bất kỳ.
- **`FutureWarning` từ `face_align.py`**: cảnh báo API của thư viện phụ thuộc; không làm sai kết quả chạy thử hiện tại.

## Giấy phép

Mã nguồn InsightFace dùng MIT License, còn pretrained models công khai như `buffalo_l` chỉ dành cho nghiên cứu **phi thương mại** theo [README chính thức](https://github.com/deepinsight/insightface#license). Việc thử nghiệm này không cấp quyền dùng model trong sản phẩm HR thương mại.
