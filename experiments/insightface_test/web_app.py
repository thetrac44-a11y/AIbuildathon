"""Local-only web interface for the isolated InsightFace experiment."""

from __future__ import annotations

import argparse
import base64
import binascii
import json
import sys
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import cv2
import numpy as np

from model_utils import EXPERIMENT_DIR, MODEL_NAME, PROVIDER, load_analysis, valid_embedding


MAX_REQUEST_BYTES = 16 * 1024 * 1024
MAX_IMAGE_BYTES = 10 * 1024 * 1024
MAX_IMAGE_PIXELS = 12_000_000
SAMPLES = {
    "t1": EXPERIMENT_DIR / "../../third_party/insightface/python-package/insightface/data/images/t1.jpg",
    "teresa": EXPERIMENT_DIR / "../../third_party/insightface/cpp-package/inspireface/test_res/data/search/Teresa_Williams_0001_1k.jpg",
    "mary": EXPERIMENT_DIR / "../../third_party/insightface/cpp-package/inspireface/test_res/data/search/Mary_Katherine_Smart_0001_5k.jpg",
}


def decode_image(data_url: object) -> np.ndarray:
    if not isinstance(data_url, str) or not data_url.startswith("data:image/"):
        raise ValueError("Vui lòng chọn hoặc chụp một ảnh hợp lệ.")
    header, separator, payload = data_url.partition(",")
    if not separator or header not in {
        "data:image/jpeg;base64",
        "data:image/png;base64",
        "data:image/webp;base64",
    }:
        raise ValueError("Chỉ hỗ trợ ảnh JPEG, PNG hoặc WebP.")
    if len(payload) > MAX_IMAGE_BYTES * 4 // 3 + 4:
        raise ValueError("Ảnh vượt quá 10 MB.")
    try:
        raw = base64.b64decode(payload, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("Dữ liệu ảnh không hợp lệ.") from exc
    if len(raw) > MAX_IMAGE_BYTES:
        raise ValueError("Ảnh vượt quá 10 MB.")
    image = cv2.imdecode(np.frombuffer(raw, dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None or image.size == 0:
        raise ValueError("Không đọc được ảnh này.")
    if image.shape[0] * image.shape[1] > MAX_IMAGE_PIXELS:
        raise ValueError("Ảnh quá lớn; vui lòng chọn ảnh nhỏ hơn 12 megapixel.")
    return image


def annotated_result(image: np.ndarray, faces: list[object]) -> dict[str, object]:
    annotated = image.copy()
    details: list[dict[str, object]] = []
    for index, face in enumerate(faces, start=1):
        box = [int(value) for value in face.bbox]
        embedding = valid_embedding(face)
        score = float(face.det_score)
        if not np.isfinite(score):
            raise ValueError("Điểm phát hiện khuôn mặt không hợp lệ.")
        details.append({
            "number": index,
            "bbox": box,
            "score": round(score, 6),
            "embedding_dimension": int(embedding.size),
        })
        x1, y1, x2, y2 = box
        cv2.rectangle(annotated, (x1, y1), (x2, y2), (91, 220, 119), 3)
        cv2.putText(
            annotated,
            f"#{index}  {score:.3f}",
            (x1, max(24, y1 - 10)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.7,
            (91, 220, 119),
            2,
        )
    ok, encoded = cv2.imencode(".jpg", annotated, [cv2.IMWRITE_JPEG_QUALITY, 88])
    if not ok:
        raise RuntimeError("Không tạo được ảnh kết quả.")
    return {
        "count": len(faces),
        "faces": details,
        "annotated_image": "data:image/jpeg;base64," + base64.b64encode(encoded).decode("ascii"),
    }


def make_handler(analysis: object, model_file_count: int) -> type[BaseHTTPRequestHandler]:
    inference_lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def send_bytes(self, data: bytes, content_type: str, status: HTTPStatus = HTTPStatus.OK) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(data)

        def send_json(self, value: dict[str, object], status: HTTPStatus = HTTPStatus.OK) -> None:
            self.send_bytes(json.dumps(value, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8", status)

        def allowed_origin(self) -> bool:
            host = self.headers.get("Host", "")
            if host != f"127.0.0.1:{self.server.server_port}" and host != f"localhost:{self.server.server_port}":
                return False
            origin = self.headers.get("Origin")
            return origin is None or origin in {
                f"http://127.0.0.1:{self.server.server_port}",
                f"http://localhost:{self.server.server_port}",
            }

        def do_GET(self) -> None:
            if not self.allowed_origin():
                self.send_json({"error": "Nguồn truy cập không hợp lệ."}, HTTPStatus.FORBIDDEN)
                return
            if self.path in ("/", "/index.html"):
                self.send_bytes((EXPERIMENT_DIR / "web" / "index.html").read_bytes(), "text/html; charset=utf-8")
            elif self.path == "/api/status":
                self.send_json({"ready": True, "model": MODEL_NAME, "provider": PROVIDER, "onnx_files": model_file_count})
            elif self.path.startswith("/sample/"):
                name = self.path.removeprefix("/sample/").removesuffix(".jpg")
                sample_path = SAMPLES.get(name)
                if sample_path is None or not sample_path.is_file():
                    self.send_json({"error": "Không tìm thấy ảnh mẫu."}, HTTPStatus.NOT_FOUND)
                else:
                    self.send_bytes(sample_path.read_bytes(), "image/jpeg")
            else:
                self.send_json({"error": "Không tìm thấy trang."}, HTTPStatus.NOT_FOUND)

        def do_POST(self) -> None:
            if not self.allowed_origin():
                self.send_json({"error": "Nguồn truy cập không hợp lệ."}, HTTPStatus.FORBIDDEN)
                return
            if self.path not in ("/api/analyze", "/api/compare"):
                self.send_json({"error": "Không tìm thấy API."}, HTTPStatus.NOT_FOUND)
                return
            if self.headers.get("Content-Type", "").split(";", 1)[0] != "application/json":
                self.send_json({"error": "Yêu cầu phải là JSON."}, HTTPStatus.UNSUPPORTED_MEDIA_TYPE)
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if length < 1 or length > MAX_REQUEST_BYTES:
                    raise ValueError("Yêu cầu trống hoặc vượt quá 16 MB.")
                body = json.loads(self.rfile.read(length))
                if not isinstance(body, dict):
                    raise ValueError("Dữ liệu gửi lên không hợp lệ.")
                if self.path == "/api/analyze":
                    image = decode_image(body.get("image"))
                    with inference_lock:
                        faces = analysis.get(image)
                    self.send_json(annotated_result(image, faces))
                else:
                    image1 = decode_image(body.get("image1"))
                    image2 = decode_image(body.get("image2"))
                    with inference_lock:
                        faces1 = analysis.get(image1)
                        faces2 = analysis.get(image2)
                    if len(faces1) != 1 or len(faces2) != 1:
                        raise ValueError(
                            f"Mỗi ảnh cần đúng một khuôn mặt; hiện có {len(faces1)} và {len(faces2)}."
                        )
                    embedding1 = valid_embedding(faces1[0])
                    embedding2 = valid_embedding(faces2[0])
                    if embedding1.shape != embedding2.shape:
                        raise ValueError("Kích thước embedding giữa hai ảnh không khớp.")
                    similarity = float(np.clip(
                        np.dot(embedding1 / np.linalg.norm(embedding1), embedding2 / np.linalg.norm(embedding2)),
                        -1.0, 1.0,
                    ))
                    self.send_json({
                        "similarity": round(similarity, 6),
                        "first": annotated_result(image1, faces1),
                        "second": annotated_result(image2, faces2),
                    })
            except (ValueError, json.JSONDecodeError) as exc:
                self.send_json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
            except Exception as exc:
                print(f"Lỗi xử lý: {exc}", flush=True)
                self.send_json({"error": "Không xử lý được ảnh; kiểm tra cửa sổ máy chủ."}, HTTPStatus.INTERNAL_SERVER_ERROR)

    return Handler


def main() -> None:
    parser = argparse.ArgumentParser(description="Giao diện kiểm thử InsightFace trên máy này.")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    analysis, model_files = load_analysis()
    server = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(analysis, len(model_files)))
    print(f"InsightFace READY | {MODEL_NAME} | {PROVIDER} | {len(model_files)} ONNX files", flush=True)
    print(f"Mở trình duyệt: http://127.0.0.1:{server.server_port}/", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    main()
