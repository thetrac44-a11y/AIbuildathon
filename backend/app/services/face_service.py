"""InsightFace (buffalo_l) Face Recognition & Multi-Frame Liveness Engine for HR Attendance Copilot.

Reuses the exact InsightFace model pack & preprocessing validated in
`experiments/face_webcam_demo/backend/face_engine.py` and `experiments/insightface_test/model_utils.py`:
- Model pack: `buffalo_l` (`allowed_modules=["detection", "recognition", "landmark_2d_106"]`)
- ONNX Runtime provider: `CPUExecutionProvider` (configurable via `FACE_ONNX_PROVIDER`)
- Detection input size: `(640, 640)`
- Embedding dimension: `512` float32, L2-normalized (`v / ||v||`) from `w600k_r50.onnx` (100% invariant)
- Facial landmarks: `106` 2D points from `2d106det.onnx` for multi-frame EAR blink & 3D pose parallax liveness
- Similarity metric: cosine similarity (`float(np.dot(a, b))`) with best/second-best margin check

Privacy & Honesty guarantees:
- Models are loaded ONCE per worker (never per request) from local cache without forced Internet downloads.
- Raw frames are decoded in RAM only, NEVER written to disk, NEVER logged, NEVER sent to any external LLM/API.
- Liveness detection NEVER fakes `status="live"` on a single static frame, missing landmarks, or system error.
"""

from __future__ import annotations

import base64
import binascii
from dataclasses import dataclass
import hashlib
import io
import logging
from pathlib import Path
import threading
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from app.core.config import settings
from app.services.liveness_service import LivenessResult, MultiFrameLivenessChecker

LivenessChecker = MultiFrameLivenessChecker

logger = logging.getLogger(__name__)

try:
    import cv2  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover - optional when running lightweight unit tests
    cv2 = None  # type: ignore[assignment]

try:
    from PIL import Image as PILImage  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover
    PILImage = None  # type: ignore[assignment]

try:
    from insightface.app import FaceAnalysis  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover
    FaceAnalysis = None  # type: ignore[assignment]


class FaceInputError(ValueError):
    """Raised when an uploaded/captured frame fails size, format, count, or quality checks."""

    def __init__(self, message: str, code: str = "input_rejected") -> None:
        super().__init__(message)
        self.code = code


class FaceEngineUnavailableError(RuntimeError):
    """Raised when InsightFace engine is not initialized or model weights are missing."""


@dataclass(frozen=True)
class FaceObservation:
    bbox: List[int]
    detection_score: float
    embedding: np.ndarray
    brightness: float
    face_size: int
    quality_ok: bool
    quality_message: str
    landmark_2d_106: Optional[np.ndarray] = None

    def public(self) -> Dict[str, Any]:
        return {
            "bbox": self.bbox,
            "detection_score": round(self.detection_score, 4),
            "brightness": round(self.brightness, 1),
            "face_size": self.face_size,
            "quality_ok": self.quality_ok,
            "quality_message": self.quality_message,
            "has_landmarks": self.landmark_2d_106 is not None,
        }


@dataclass(frozen=True)
class MatchCandidate:
    employee_id: str
    full_name: str
    department_id: str
    department_name: str
    position: str
    embedding: np.ndarray
    model_name: str
    model_version: str
    embedding_dimension: int


@dataclass(frozen=True)
class MatchResult:
    matched: bool
    status: str  # "matched" | "unrecognized" | "ambiguous" | "no_profiles"
    employee_id: Optional[str] = None
    full_name: Optional[str] = None
    department_id: Optional[str] = None
    department_name: Optional[str] = None
    position: Optional[str] = None
    best_score: Optional[float] = None
    second_best_score: Optional[float] = None
    margin: Optional[float] = None
    threshold_used: float = 0.50
    margin_required: float = 0.06
    message: str = ""


def resolve_model_root() -> Path:
    """Locate local pre-downloaded InsightFace buffalo_l cache cleanly without Internet downloads."""
    if settings.face_model_root.strip():
        return Path(settings.face_model_root).expanduser().resolve()

    repo_root = Path(__file__).resolve().parents[3]
    candidates = [
        repo_root / "experiments" / "face_webcam_demo" / "models",
        repo_root / "experiments" / "insightface_test" / ".cache" / "insightface",
        Path.home() / ".insightface",
    ]
    for root in candidates:
        pack_dir = root / "models" / settings.face_model_name
        if pack_dir.is_dir() and len(list(pack_dir.glob("*.onnx"))) >= 2:
            return root
    return candidates[0]


def compute_model_checksum(model_root: Path, model_name: str) -> Optional[str]:
    """Compute deterministic SHA-256 checksum over detection & recognition ONNX files."""
    pack_dir = model_root / "models" / model_name
    if not pack_dir.is_dir():
        return None
    onnx_files = sorted(pack_dir.glob("*.onnx"))
    if not onnx_files:
        return None
    hasher = hashlib.sha256()
    for path in onnx_files:
        hasher.update(path.name.encode("utf-8"))
        # Hash file size + first/last 64KB chunks for fast deterministic startup fingerprint
        size = path.stat().st_size
        hasher.update(str(size).encode("ascii"))
        with path.open("rb") as fh:
            hasher.update(fh.read(65536))
            if size > 65536:
                fh.seek(max(0, size - 65536))
                hasher.update(fh.read(65536))
    return hasher.hexdigest()[:32]


def decode_image_frame(data: str | bytes, max_bytes: Optional[int] = None) -> np.ndarray:
    """Decode base64 data URL or raw JPEG/PNG/WebP bytes into BGR uint8 ndarray safely."""
    limit_bytes = max_bytes if max_bytes is not None else settings.face_max_image_bytes

    if isinstance(data, str):
        if not data.strip():
            raise FaceInputError("Thiếu dữ liệu ảnh từ camera.", code="empty_frame")
        header, sep, payload = data.partition(",")
        if not sep or header not in {
            "data:image/jpeg;base64",
            "data:image/jpg;base64",
            "data:image/png;base64",
            "data:image/webp;base64",
        }:
            raise FaceInputError(
                "Định dạng ảnh không hợp lệ (chỉ chấp nhận JPEG, PNG hoặc WebP base64).",
                code="invalid_image_format",
            )
        if len(payload) > (limit_bytes * 4 // 3) + 16:
            raise FaceInputError(
                f"Kích thước ảnh vượt quá giới hạn tối đa ({limit_bytes // (1024 * 1024)} MB).",
                code="image_too_large",
            )
        try:
            raw = base64.b64decode(payload, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise FaceInputError("Dữ liệu ảnh base64 bị lỗi.", code="invalid_base64") from exc
    elif isinstance(data, (bytes, bytearray)):
        raw = bytes(data)
    else:
        raise FaceInputError("Thiếu dữ liệu ảnh từ camera.", code="empty_frame")

    if len(raw) == 0:
        raise FaceInputError("Ảnh từ camera rỗng.", code="empty_frame")
    if len(raw) > limit_bytes:
        raise FaceInputError(
            f"Kích thước ảnh vượt quá giới hạn tối đa ({limit_bytes // (1024 * 1024)} MB).",
            code="image_too_large",
        )

    image: Optional[np.ndarray] = None
    if cv2 is not None:
        buf = np.frombuffer(raw, dtype=np.uint8)
        image = cv2.imdecode(buf, cv2.IMREAD_COLOR)
    elif PILImage is not None:
        try:
            with PILImage.open(io.BytesIO(raw)) as pil_img:
                rgb = np.asarray(pil_img.convert("RGB"), dtype=np.uint8)
                image = rgb[:, :, ::-1].copy()  # Convert RGB -> BGR to match OpenCV/InsightFace convention
        except Exception as exc:
            raise FaceInputError("Không thể giải mã ảnh từ camera.", code="corrupt_image") from exc
    else:
        raise FaceEngineUnavailableError("Thiếu thư viện giải mã ảnh (OpenCV hoặc Pillow).")

    if image is None or image.size == 0 or image.ndim != 3 or image.shape[2] != 3:
        raise FaceInputError("Không thể đọc được ảnh hợp lệ từ camera.", code="corrupt_image")

    pixels = int(image.shape[0]) * int(image.shape[1])
    if pixels > settings.face_max_image_pixels:
        raise FaceInputError("Độ phân giải ảnh quá lớn (giới hạn 12 megapixel).", code="image_too_large")
    return image


def normalize_embedding(raw_vector: Any, expected_dim: Optional[int] = None) -> np.ndarray:
    """Validate and L2-normalize an embedding vector to unit float32 ndarray."""
    dim = expected_dim or settings.face_embedding_dim
    if raw_vector is None:
        raise FaceInputError("Khuôn mặt không có vector đặc trưng (embedding).", code="invalid_embedding")
    vec = np.asarray(raw_vector, dtype=np.float32).reshape(-1)
    if vec.size != dim or not np.isfinite(vec).all():
        raise FaceInputError(
            f"Embedding không hợp lệ (kỳ vọng {dim} chiều hữu hạn, nhận {vec.size}).",
            code="invalid_embedding",
        )
    norm = float(np.linalg.norm(vec))
    if norm <= 0.0:
        raise FaceInputError("Embedding có độ dài bằng 0.", code="invalid_embedding")
    return (vec / norm).astype(np.float32)


def compare_embeddings(emb_a: np.ndarray, emb_b: np.ndarray) -> float:
    """Compute cosine similarity in [-1.0, 1.0] between two embeddings."""
    a = normalize_embedding(emb_a, expected_dim=int(np.asarray(emb_a).size))
    b = normalize_embedding(emb_b, expected_dim=int(np.asarray(emb_b).size))
    if a.size != b.size:
        raise ValueError(f"Không thể so sánh embedding khác chiều ({a.size} vs {b.size}).")
    score = float(np.dot(a, b))
    return max(-1.0, min(1.0, score))


def find_best_match(
    query_embedding: np.ndarray,
    candidates: Sequence[MatchCandidate],
    threshold: Optional[float] = None,
    margin: Optional[float] = None,
    expected_model_name: Optional[str] = None,
    expected_model_version: Optional[str] = None,
) -> MatchResult:
    """Match normalized query embedding against active compatible profiles using best & second-best cosine similarity."""
    thresh = settings.face_match_threshold if threshold is None else float(threshold)
    min_margin = settings.face_second_best_margin if margin is None else float(margin)
    target_model = expected_model_name or settings.face_model_name
    target_version = expected_model_version or settings.face_model_version
    query = normalize_embedding(query_embedding, expected_dim=settings.face_embedding_dim)

    scored: List[Tuple[float, MatchCandidate]] = []
    for cand in candidates:
        # Strict model compatibility guard: NEVER compare legacy/SFace/other-model embeddings!
        if (
            cand.model_name != target_model
            or cand.model_version != target_version
            or cand.embedding_dimension != query.size
        ):
            continue
        sim = compare_embeddings(query, cand.embedding)
        scored.append((sim, cand))

    if not scored:
        return MatchResult(
            matched=False,
            status="no_profiles",
            threshold_used=thresh,
            margin_required=min_margin,
            message="Chưa có hồ sơ khuôn mặt tương thích nào được đăng ký trong hệ thống.",
        )

    scored.sort(key=lambda item: item[0], reverse=True)
    best_score, best_cand = scored[0]
    second_score = scored[1][0] if len(scored) > 1 else None
    gap = (best_score - second_score) if second_score is not None else None

    if best_score < thresh:
        return MatchResult(
            matched=False,
            status="unrecognized",
            best_score=round(best_score, 4),
            second_best_score=round(second_score, 4) if second_score is not None else None,
            margin=round(gap, 4) if gap is not None else None,
            threshold_used=thresh,
            margin_required=min_margin,
            message="Không nhận diện được khuôn mặt hoặc bạn chưa đăng ký khuôn mặt.",
        )

    if gap is not None and gap < min_margin:
        return MatchResult(
            matched=False,
            status="ambiguous",
            best_score=round(best_score, 4),
            second_best_score=round(second_score, 4),
            margin=round(gap, 4),
            threshold_used=thresh,
            margin_required=min_margin,
            message="Kết quả nhận diện chưa đủ rõ ràng (gần trùng giữa nhiều hồ sơ). Vui lòng thử lại.",
        )

    return MatchResult(
        matched=True,
        status="matched",
        employee_id=best_cand.employee_id,
        full_name=best_cand.full_name,
        department_id=best_cand.department_id,
        department_name=best_cand.department_name,
        position=best_cand.position,
        best_score=round(best_score, 4),
        second_best_score=round(second_score, 4) if second_score is not None else None,
        margin=round(gap, 4) if gap is not None else None,
        threshold_used=thresh,
        margin_required=min_margin,
        message="Nhận diện khuôn mặt thành công.",
    )


def _compute_crop_brightness(crop_bgr: np.ndarray) -> float:
    if crop_bgr.size == 0:
        return 0.0
    if cv2 is not None:
        return float(cv2.cvtColor(crop_bgr, cv2.COLOR_BGR2GRAY).mean())
    # Pure numpy ITU-R BT.601 luma from BGR
    b = crop_bgr[:, :, 0].astype(np.float32)
    g = crop_bgr[:, :, 1].astype(np.float32)
    r = crop_bgr[:, :, 2].astype(np.float32)
    return float((0.114 * b + 0.587 * g + 0.299 * r).mean())


class InsightFaceEngine:
    """Thread-safe singleton wrapper around InsightFace `buffalo_l` (CPUExecutionProvider)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._app: Any = None
        self.error: Optional[str] = None
        self.liveness_error: Optional[str] = None
        self._landmarks_ready: bool = False
        self.model_name: str = settings.face_model_name
        self.model_version: str = settings.face_model_version
        self.provider: str = settings.face_onnx_provider
        self.embedding_dimension: int = settings.face_embedding_dim
        self.model_root: Path = resolve_model_root()
        self.model_checksum: Optional[str] = compute_model_checksum(self.model_root, self.model_name)
        self.initialized: bool = False
        self.liveness = MultiFrameLivenessChecker(landmarks_ready=False)

    @property
    def ready(self) -> bool:
        return self._app is not None

    @property
    def landmarks_ready(self) -> bool:
        return self._landmarks_ready

    def initialize(self, force_reload: bool = False) -> bool:
        """Load InsightFace buffalo_l once from local cache (detection + recognition + landmark_2d_106)."""
        with self._lock:
            if self._app is not None and not force_reload:
                return True
            self.model_root = resolve_model_root()
            pack_dir = self.model_root / "models" / self.model_name
            onnx_files = sorted(pack_dir.glob("*.onnx")) if pack_dir.is_dir() else []
            self.model_checksum = compute_model_checksum(self.model_root, self.model_name)
            self._landmarks_ready = False
            self.liveness.set_landmarks_ready(False)
            self.liveness_error = None

            if FaceAnalysis is None:
                self._app = None
                self.initialized = True
                self.error = (
                    "Thư viện insightface chưa được cài đặt trong môi trường Python hiện tại. "
                    "Hãy chạy từ venv đã cài insightface hoặc cài đặt gói insightface + opencv-python-headless."
                )
                logger.warning("InsightFace unavailable: package not installed.")
                return False

            if len(onnx_files) < 2:
                self._app = None
                self.initialized = True
                self.error = (
                    f"Không tìm thấy bộ file ONNX của mô hình {self.model_name} trong thư mục cache local."
                )
                logger.warning("InsightFace weights missing for pack=%s", self.model_name)
                return False

            try:
                if self.provider == "CUDAExecutionProvider":
                    import onnxruntime as ort

                    ort.preload_dlls(directory="")
                app_inst = FaceAnalysis(
                    name=self.model_name,
                    root=str(self.model_root),
                    allowed_modules=["detection", "recognition", "landmark_2d_106"],
                    providers=[self.provider],
                )
                app_inst.prepare(
                    ctx_id=0 if self.provider == "CUDAExecutionProvider" else -1,
                    det_size=(640, 640),
                )
                for mod_name in ("detection", "recognition"):
                    mod = app_inst.models.get(mod_name)
                    if mod is None:
                        raise RuntimeError(f"Thiếu module {mod_name} trong gói {self.model_name}.")
                    sess = getattr(mod, "session", None)
                    if sess is None or self.provider not in sess.get_providers():
                        raise RuntimeError(f"Module {mod_name} không chạy được trên {self.provider}.")

                lm_mod = app_inst.models.get("landmark_2d_106")
                lm_sess = getattr(lm_mod, "session", None) if lm_mod is not None else None
                if lm_mod is not None and lm_sess is not None and self.provider in lm_sess.get_providers():
                    self._landmarks_ready = True
                    self.liveness.set_landmarks_ready(True)
                    self.liveness_error = None
                else:
                    self._landmarks_ready = False
                    self.liveness.set_landmarks_ready(False)
                    self.liveness_error = (
                        f"Không nạp được module landmark_2d_106 (2d106det.onnx) trong gói {self.model_name}."
                    )
                    logger.warning("InsightFace loaded without landmark_2d_106; liveness landmarks unavailable.")

                self._app = app_inst
                self.error = None
                self.initialized = True
                logger.info(
                    "InsightFace initialized cleanly: model=%s version=%s dim=%d provider=%s landmarks=%s pad=%s checksum=%s",
                    self.model_name,
                    self.model_version,
                    self.embedding_dimension,
                    self.provider,
                    self._landmarks_ready,
                    self.liveness.pad_model_loaded,
                    self.model_checksum,
                )
                return True
            except Exception as exc:
                self._app = None
                self._landmarks_ready = False
                self.liveness.set_landmarks_ready(False)
                self.initialized = True
                self.error = f"Không thể khởi tạo mô hình InsightFace ({self.model_name}): {exc}"
                logger.exception("Failed initializing InsightFace engine")
                return False

    def detect_faces(self, image: np.ndarray) -> List[FaceObservation]:
        if not self.ready:
            if not self.initialized:
                self.initialize()
            if not self.ready:
                raise FaceEngineUnavailableError(
                    self.error or "Mô hình nhận diện khuôn mặt InsightFace chưa sẵn sàng."
                )
        with self._lock:
            faces = self._app.get(image)

        height, width = image.shape[:2]
        observations: List[FaceObservation] = []
        for face in faces:
            bbox = [int(v) for v in face.bbox]
            x1, y1, x2, y2 = bbox
            x1, x2 = max(0, x1), min(width, x2)
            y1, y2 = max(0, y1), min(height, y2)
            face_size = min(x2 - x1, y2 - y1)
            if face_size <= 0:
                continue
            crop = image[y1:y2, x1:x2]
            brightness = _compute_crop_brightness(crop)
            if face_size < settings.face_min_face_size:
                q_ok = False
                q_msg = "Vui lòng đứng gần camera hơn."
            elif brightness < settings.face_min_brightness:
                q_ok = False
                q_msg = "Ảnh thiếu sáng; vui lòng tăng ánh sáng và thử lại."
            else:
                q_ok = True
                q_msg = "Đạt kiểm tra chất lượng cơ bản."

            raw_lm = getattr(face, "landmark_2d_106", None)
            lm_arr: Optional[np.ndarray] = None
            if raw_lm is not None:
                cand_lm = np.asarray(raw_lm, dtype=np.float32)
                if cand_lm.shape == (106, 2) and np.isfinite(cand_lm).all():
                    lm_arr = cand_lm.copy()

            observations.append(
                FaceObservation(
                    bbox=[x1, y1, x2, y2],
                    detection_score=float(getattr(face, "det_score", 0.0)),
                    embedding=normalize_embedding(getattr(face, "embedding", None), self.embedding_dimension),
                    brightness=brightness,
                    face_size=face_size,
                    quality_ok=q_ok,
                    quality_message=q_msg,
                    landmark_2d_106=lm_arr,
                )
            )
        return observations

    def extract_embedding(self, image: np.ndarray) -> FaceObservation:
        """Require exactly ONE quality face in the image and return its FaceObservation."""
        faces = self.detect_faces(image)
        if len(faces) == 0:
            raise FaceInputError(
                "Không phát hiện khuôn mặt. Vui lòng đứng trước camera và nhìn thẳng.",
                code="face_not_found",
            )
        if len(faces) > 1:
            raise FaceInputError(
                "Có nhiều khuôn mặt trong khung hình. Chỉ để một người trước camera.",
                code="multiple_faces",
            )
        obs = faces[0]
        if not obs.quality_ok:
            raise FaceInputError(obs.quality_message, code="poor_quality")
        return obs

    def status(self) -> Dict[str, Any]:
        return {
            "ready": self.ready,
            "initialized": self.initialized,
            "provider": "insightface",
            "onnx_provider": self.provider,
            "model_name": self.model_name,
            "model_version": self.model_version,
            "model_checksum": self.model_checksum,
            "embedding_dimension": self.embedding_dimension,
            "landmarks_ready": self._landmarks_ready,
            "liveness_implemented": self.liveness.implemented,
            "pad_model_loaded": self.liveness.pad_model_loaded,
            "liveness_note": self.liveness.assurance_note(),
            "liveness_error": self.liveness_error,
            "error": None if self.ready else self.error,
        }


# Process-wide singleton engine (can be swapped cleanly with a mock in unit tests)
_ENGINE = InsightFaceEngine()


def get_face_engine() -> InsightFaceEngine:
    return _ENGINE


def set_face_engine(engine: InsightFaceEngine) -> None:
    global _ENGINE
    _ENGINE = engine


def initialize_face_engine(force_reload: bool = False) -> bool:
    return _ENGINE.initialize(force_reload=force_reload)


def detect_faces(image: np.ndarray) -> List[FaceObservation]:
    return _ENGINE.detect_faces(image)


def extract_embedding(image: np.ndarray) -> FaceObservation:
    return _ENGINE.extract_embedding(image)


def get_face_engine_status() -> Dict[str, Any]:
    return _ENGINE.status()
