"""Shared setup for the isolated, still-image InsightFace experiment."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
from insightface.app import FaceAnalysis


MODEL_NAME = "buffalo_l"
PROVIDER = "CPUExecutionProvider"
EXPERIMENT_DIR = Path(__file__).resolve().parent
MODEL_ROOT = EXPERIMENT_DIR / ".cache" / "insightface"


def read_image(path: Path) -> np.ndarray:
    """Decode with OpenCV, including Windows paths containing Unicode characters."""
    image_path = path.expanduser().resolve()
    if not image_path.is_file():
        raise FileNotFoundError(f"Không tìm thấy ảnh: {image_path}")
    encoded = np.fromfile(image_path, dtype=np.uint8)
    image = cv2.imdecode(encoded, cv2.IMREAD_COLOR)
    if image is None or image.size == 0:
        raise ValueError(f"Ảnh không đọc được hoặc không hợp lệ: {image_path}")
    return image


def load_analysis() -> tuple[FaceAnalysis, list[Path]]:
    """Load detection and recognition from the complete buffalo_l pack on CPU."""
    MODEL_ROOT.mkdir(parents=True, exist_ok=True)
    app = FaceAnalysis(
        name=MODEL_NAME,
        root=str(MODEL_ROOT),
        allowed_modules=["detection", "recognition"],
        providers=[PROVIDER],
    )
    app.prepare(ctx_id=-1, det_size=(640, 640))

    missing = {"detection", "recognition"} - set(app.models)
    if missing:
        raise RuntimeError(f"Model pack thiếu module: {', '.join(sorted(missing))}")
    for task_name in ("detection", "recognition"):
        session = getattr(app.models[task_name], "session", None)
        if session is None or session.get_providers() != [PROVIDER]:
            raise RuntimeError(f"Module {task_name} không chạy riêng trên {PROVIDER}.")

    model_files = sorted((MODEL_ROOT / "models" / MODEL_NAME).glob("*.onnx"))
    if len(model_files) < 2:
        raise RuntimeError("Không tìm thấy đủ ONNX model cho detection và recognition.")
    return app, model_files


def valid_embedding(face: object) -> np.ndarray:
    """Return a finite, nonzero one-dimensional embedding or raise an error."""
    raw = getattr(face, "embedding", None)
    if raw is None:
        raise ValueError("Khuôn mặt không có embedding.")
    embedding = np.asarray(raw, dtype=np.float64).reshape(-1)
    if embedding.size == 0 or not np.isfinite(embedding).all():
        raise ValueError("Embedding rỗng hoặc chứa giá trị không hợp lệ.")
    if np.linalg.norm(embedding) == 0:
        raise ValueError("Embedding có norm bằng 0.")
    return embedding
