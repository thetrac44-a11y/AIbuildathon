# Chạy FaceFlow bằng GPU NVIDIA

Máy demo được kiểm tra có **GTX 1650 4 GB**, driver `621.01` và CUDA UMD `13.5`. Chạy bằng Python của backend:

```powershell
cd backend
uv pip uninstall --python .audit-venv/Scripts/python.exe onnxruntime
uv pip install --python .audit-venv/Scripts/python.exe -r requirements-gpu.txt
$env:FACE_ONNX_PROVIDER = 'CUDAExecutionProvider'
$env:FACE_AUTO_LOAD_ON_STARTUP = 'true'
$env:DATABASE_URL = 'sqlite:///./demo_runtime.db'
$env:APP_ENV = 'development'
$env:SUPABASE_AUTH_ENABLED = 'false'
.\.audit-venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Trên máy khác, thay `.audit-venv` bằng virtualenv thực tế. Cài `requirements.txt` và `requirements-face.txt` trước. Model `buffalo_l` phải có trong cache hoặc tải bằng `python scripts/download_face_model.py`. Kiosk và HR Portal vẫn chạy ở cổng 5174 và 5173.

Kiểm tra sau khi cài:

```powershell
.\.audit-venv\Scripts\python.exe -c "import onnxruntime as ort; print(ort.get_available_providers())"
```

Phải thấy `CUDAExecutionProvider`. Sau đó kiểm tra trạng thái engine từ backend; không kết luận dùng GPU chỉ từ danh sách provider. Nếu model báo lỗi CUDA/cuDNN, xem log backend và kiểm tra tương thích driver/runtime. Với GPU 4 GB, cần đo thời gian và bộ nhớ khi quét thực tế.
