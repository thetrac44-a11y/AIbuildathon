"""One CPU InsightFace instance, image validation, and face observations."""

from __future__ import annotations

import base64
import binascii
import threading
from dataclasses import dataclass

import cv2
import numpy as np
from insightface.app import FaceAnalysis

from config import MAX_IMAGE_BYTES, MAX_IMAGE_PIXELS, MIN_BRIGHTNESS, MIN_FACE_SIZE, MODEL_NAME, MODEL_ROOT, PROVIDER


class FaceInputError(ValueError):
    pass


@dataclass(frozen=True)
class Observation:
    bbox: list[int]
    detection_score: float
    embedding: np.ndarray
    brightness: float
    face_size: int
    quality_ok: bool
    quality_message: str

    def public(self) -> dict:
        return {
            "bbox": self.bbox,
            "detection_score": round(self.detection_score, 4),
            "brightness": round(self.brightness, 1),
            "face_size": self.face_size,
            "quality_ok": self.quality_ok,
            "quality_message": self.quality_message,
        }


def decode_frame(data_url: str) -> np.ndarray:
    if not isinstance(data_url, str):
        raise FaceInputError("Thiếu ảnh từ camera.")
    header, separator, payload = data_url.partition(",")
    if not separator or header not in {"data:image/jpeg;base64", "data:image/png;base64", "data:image/webp;base64"}:
        raise FaceInputError("Ảnh phải là JPEG, PNG hoặc WebP dạng base64.")
    if len(payload) > MAX_IMAGE_BYTES * 4 // 3 + 4:
        raise FaceInputError("Ảnh vượt quá 8 MB.")
    try:
        raw = base64.b64decode(payload, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise FaceInputError("Dữ liệu ảnh không hợp lệ.") from exc
    if len(raw) > MAX_IMAGE_BYTES:
        raise FaceInputError("Ảnh vượt quá 8 MB.")
    image = cv2.imdecode(np.frombuffer(raw, dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None or image.size == 0:
        raise FaceInputError("Không đọc được ảnh từ camera.")
    if image.shape[0] * image.shape[1] > MAX_IMAGE_PIXELS:
        raise FaceInputError("Ảnh quá lớn; giới hạn 12 megapixel.")
    return image


def normalized_embedding(face: object) -> np.ndarray:
    raw = getattr(face, "embedding", None)
    if raw is None:
        raise FaceInputError("Khuôn mặt không có embedding.")
    vector = np.asarray(raw, dtype=np.float32).reshape(-1)
    if vector.size != 512 or not np.isfinite(vector).all():
        raise FaceInputError("Embedding khuôn mặt không hợp lệ.")
    norm = float(np.linalg.norm(vector))
    if norm == 0:
        raise FaceInputError("Embedding khuôn mặt rỗng.")
    return vector / norm


class FaceEngine:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._app: FaceAnalysis | None = None
        self.error: str | None = None

    def load(self) -> None:
        try:
            MODEL_ROOT.mkdir(parents=True, exist_ok=True)
            app = FaceAnalysis(
                name=MODEL_NAME,
                root=str(MODEL_ROOT),
                allowed_modules=["detection", "recognition"],
                providers=[PROVIDER],
            )
            app.prepare(ctx_id=-1, det_size=(640, 640))
            for module in ("detection", "recognition"):
                model = app.models.get(module)
                if model is None or model.session.get_providers() != [PROVIDER]:
                    raise RuntimeError(f"Module {module} chưa sẵn sàng trên CPU.")
            if len(list((MODEL_ROOT / "models" / MODEL_NAME).glob("*.onnx"))) < 2:
                raise RuntimeError("Thiếu file ONNX của buffalo_l.")
            self._app = app
            self.error = None
        except Exception as exc:
            self._app = None
            self.error = str(exc)

    @property
    def ready(self) -> bool:
        return self._app is not None

    def observe(self, image: np.ndarray) -> list[Observation]:
        if self._app is None:
            raise RuntimeError(self.error or "Model InsightFace chưa tải.")
        with self._lock:
            faces = self._app.get(image)
        results = []
        height, width = image.shape[:2]
        for face in faces:
            bbox = [int(v) for v in face.bbox]
            x1, y1, x2, y2 = bbox
            x1, x2 = max(0, x1), min(width, x2)
            y1, y2 = max(0, y1), min(height, y2)
            face_size = min(x2 - x1, y2 - y1)
            if face_size <= 0:
                continue
            crop = image[y1:y2, x1:x2]
            brightness = float(cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY).mean())
            if face_size < MIN_FACE_SIZE:
                message = "Mặt quá nhỏ; hãy đến gần camera hơn."
            elif brightness < MIN_BRIGHTNESS:
                message = "Ảnh thiếu sáng; hãy tăng ánh sáng."
            else:
                message = "Đạt kiểm tra chất lượng cơ bản."
            results.append(Observation(
                bbox=[x1, y1, x2, y2],
                detection_score=float(face.det_score),
                embedding=normalized_embedding(face),
                brightness=brightness,
                face_size=face_size,
                quality_ok=face_size >= MIN_FACE_SIZE and brightness >= MIN_BRIGHTNESS,
                quality_message=message,
            ))
        return results


def require_one(observations: list[Observation]) -> Observation:
    if len(observations) == 0:
        raise FaceInputError("Không phát hiện khuôn mặt. Hãy nhìn thẳng camera và thử lại.")
    if len(observations) > 1:
        raise FaceInputError("Có nhiều khuôn mặt trong khung hình. Chỉ để một người trước camera.")
    face = observations[0]
    if not face.quality_ok:
        raise FaceInputError(face.quality_message)
    return face

