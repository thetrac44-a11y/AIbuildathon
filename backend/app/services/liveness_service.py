"""Multi-Frame Liveness Detection & Pluggable Presentation Attack Detection (PAD) Service.

Architecture & Honesty Contract:
- Uses InsightFace `2d106det.onnx` (106 facial landmarks, bundled inside `buffalo_l`) + OpenCV
  passive anti-spoof signals to evaluate a multi-frame webcam burst (3-6 frames) BEFORE
  Face Recognition & Attendance persistence.
- Signals evaluated:
  1. Sequence validity & frame quality (min/max frame count, no corrupt/empty frames).
  2. Anti-replay duplicate checks (exact payload SHA-256 uniqueness + face-crop pixel MAD).
  3. Same-person embedding consistency across all frames (anti face-swap).
  4. Non-rigid biological movement from 106 landmarks:
     - Eye Aspect Ratio (EAR) blink / eyelid variation (verified 2d106det indices).
     - 3D perspective parallax via 2D yaw projection & pitch ratio (invariant under flat photo translation/scale).
     - Rigid-plane photo-shake rejection (detects moving a flat printed photo where bbox shifts
       while internal 3D geometry ratios & EAR remain flat).
  5. Passive image cues (Laplacian sharpness, HSV screen glare ratio, YCrCb chrominance depth,
     2D FFT periodic screen moire energy).
  6. Optional dedicated ONNX PAD model adapter (`FACE_PAD_MODEL_PATH`), ready for MiniFASNet/CDCN.

Transparency guarantee:
- NEVER fakes `status="live"` when landmarks are unavailable, frames are missing, or exceptions occur.
- NEVER treats arbitrary bbox translation alone as proof of a live human.
- Explicitly reports `pad_model_loaded` in `LivenessResult` so operators know the exact assurance level.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

import numpy as np

from app.core.config import settings

logger = logging.getLogger(__name__)

try:
    import cv2  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover - lightweight unit test fallback
    cv2 = None  # type: ignore[assignment]

try:
    import onnxruntime as ort  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover
    ort = None  # type: ignore[assignment]


# Verified InsightFace `2d106det.onnx` landmark indices (confirmed directly on `t1.jpg` with buffalo_l)
_LEFT_EYE_OUTER = 35
_LEFT_EYE_INNER = 39
_LEFT_EYE_UPPER = (41, 40, 42)
_LEFT_EYE_LOWER = (36, 33, 37)
_LEFT_EYE_CENTER = 38

_RIGHT_EYE_INNER = 89
_RIGHT_EYE_OUTER = 93
_RIGHT_EYE_UPPER = (95, 94, 96)
_RIGHT_EYE_LOWER = (90, 87, 91)
_RIGHT_EYE_CENTER = 88

_NOSE_TIP = 86
_CHIN_BOTTOM = 0


@dataclass(frozen=True)
class LivenessResult:
    """Structured liveness evaluation outcome aligned with `face_scan_logs` constraints."""

    implemented: bool
    status: str  # "live" | "spoof" | "input_rejected" | "not_checked" | "error"
    score: Optional[float]
    note: str
    failure_code: Optional[str] = None
    pad_model_loaded: bool = False
    signals: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "implemented": self.implemented,
            "status": self.status,
            "score": round(float(self.score), 4) if self.score is not None else None,
            "note": self.note,
            "failure_code": self.failure_code,
            "pad_model_loaded": self.pad_model_loaded,
            "signals": self.signals,
        }


class OptionalOnnxPADAdapter:
    """Optional pluggable ONNX Presentation Attack Detection (PAD) model adapter.

    Loads a dedicated anti-spoofing ONNX model (e.g., MiniFASNet) ONLY when
    `FACE_PAD_MODEL_PATH` points to an existing local `.onnx` file.
    NEVER fabricates a PAD score when no real PAD weights are present.
    """

    def __init__(self, model_path: str = "", provider: str = "CPUExecutionProvider") -> None:
        self.model_path = model_path.strip()
        self.provider = provider
        self._session: Any = None
        self._input_name: Optional[str] = None
        self._input_hw: tuple[int, int] = (80, 80)
        self.error: Optional[str] = None
        if self.model_path:
            self._load()

    @property
    def loaded(self) -> bool:
        return self._session is not None

    def _load(self) -> None:
        path = Path(self.model_path).expanduser()
        if not path.is_file():
            self.error = f"Không tìm thấy file model PAD ONNX tại: {path}"
            logger.warning("PAD model path configured but file missing: %s", path)
            return
        if ort is None:
            self.error = "onnxruntime chưa sẵn sàng để nạp model PAD."
            return
        try:
            sess = ort.InferenceSession(str(path), providers=[self.provider])
            inp = sess.get_inputs()[0]
            shape = inp.shape
            h = int(shape[2]) if len(shape) >= 4 and isinstance(shape[2], int) and shape[2] > 0 else 80
            w = int(shape[3]) if len(shape) >= 4 and isinstance(shape[3], int) and shape[3] > 0 else 80
            self._session = sess
            self._input_name = inp.name
            self._input_hw = (h, w)
            self.error = None
            logger.info("Loaded dedicated PAD ONNX model: %s (%dx%d)", path.name, w, h)
        except Exception as exc:
            self._session = None
            self.error = f"Lỗi nạp model PAD ONNX: {exc}"
            logger.exception("Failed loading PAD ONNX model")

    def score_face_crop(self, crop_bgr: np.ndarray) -> Optional[float]:
        """Return live probability in [0.0, 1.0] if a real PAD ONNX model is loaded, else None."""
        if not self.loaded or crop_bgr.size == 0:
            return None
        h, w = self._input_hw
        if cv2 is not None:
            resized = cv2.resize(crop_bgr, (w, h), interpolation=cv2.INTER_LINEAR)
        else:
            ys = np.linspace(0, crop_bgr.shape[0] - 1, h).astype(np.int32)
            xs = np.linspace(0, crop_bgr.shape[1] - 1, w).astype(np.int32)
            resized = crop_bgr[np.ix_(ys, xs)]
        tensor = resized.astype(np.float32).transpose(2, 0, 1)[None, ...]
        outputs = self._session.run(None, {self._input_name: tensor})
        logits = np.asarray(outputs[0], dtype=np.float32).reshape(-1)
        if logits.size == 1:
            prob = float(1.0 / (1.0 + np.exp(-np.clip(logits[0], -20.0, 20.0))))
        else:
            shifted = logits - float(np.max(logits))
            exps = np.exp(shifted)
            probs = exps / float(np.sum(exps))
            # MiniFASNet convention: index 1 = real/live class (2-class or 3-class [spoof, live, spoof2])
            prob = float(probs[1])
        return max(0.0, min(1.0, prob))


def _dist(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.linalg.norm(a - b))


def compute_eye_aspect_ratio(landmarks_106: np.ndarray) -> Dict[str, float]:
    """Compute left, right, and mean Eye Aspect Ratio (EAR) from InsightFace 106 landmarks."""
    lm = np.asarray(landmarks_106, dtype=np.float32)
    if lm.shape != (106, 2) or not np.isfinite(lm).all():
        raise ValueError("Landmarks 2d106 không hợp lệ.")

    left_w = max(1e-4, _dist(lm[_LEFT_EYE_INNER], lm[_LEFT_EYE_OUTER]))
    left_v = sum(_dist(lm[u], lm[l]) for u, l in zip(_LEFT_EYE_UPPER, _LEFT_EYE_LOWER)) / 3.0
    ear_left = left_v / left_w

    right_w = max(1e-4, _dist(lm[_RIGHT_EYE_OUTER], lm[_RIGHT_EYE_INNER]))
    right_v = sum(_dist(lm[u], lm[l]) for u, l in zip(_RIGHT_EYE_UPPER, _RIGHT_EYE_LOWER)) / 3.0
    ear_right = right_v / right_w

    return {
        "ear_left": float(ear_left),
        "ear_right": float(ear_right),
        "ear_mean": float(0.5 * (ear_left + ear_right)),
    }


def compute_head_pose_2d(landmarks_106: np.ndarray) -> Dict[str, float]:
    """Compute translation- & scale-invariant 2D head-pose perspective ratios (yaw_proj & pitch_ratio).

    A rigid flat photo translated or zoomed in front of the camera preserves both ratios (~0 delta),
    whereas a real 3D human head turning or nodding produces measurable perspective parallax.
    """
    lm = np.asarray(landmarks_106, dtype=np.float32)
    if lm.shape != (106, 2) or not np.isfinite(lm).all():
        raise ValueError("Landmarks 2d106 không hợp lệ.")

    left_eye = lm[_LEFT_EYE_CENTER]
    right_eye = lm[_RIGHT_EYE_CENTER]
    nose = lm[_NOSE_TIP]
    chin = lm[_CHIN_BOTTOM]

    eye_vec = right_eye - left_eye
    eye_dist = max(1e-4, float(np.linalg.norm(eye_vec)))
    eye_unit = eye_vec / eye_dist
    eye_mid = 0.5 * (left_eye + right_eye)

    # Normalized projection of nose tip along left->right eye axis (~0.5 when frontal)
    yaw_proj = float(np.dot(nose - left_eye, eye_unit) / eye_dist)

    # Vertical perspective ratio of nose tip between eye midpoint and chin
    chin_dist = max(1e-4, _dist(chin, eye_mid))
    nose_drop = _dist(nose, eye_mid)
    pitch_ratio = float(nose_drop / chin_dist)

    # Roll angle in degrees (in-plane rotation; logged for diagnostics, NOT counted as 3D depth)
    roll_deg = float(np.degrees(np.arctan2(float(eye_vec[1]), float(eye_vec[0]))))

    return {
        "yaw_proj": yaw_proj,
        "pitch_ratio": pitch_ratio,
        "roll_deg": roll_deg,
    }


def compute_passive_quality_cues(image_bgr: np.ndarray, bbox: Sequence[int]) -> Dict[str, float]:
    """Extract passive image-quality & screen/print artifact cues from the face crop."""
    h, w = image_bgr.shape[:2]
    x1, y1, x2, y2 = [int(v) for v in bbox]
    x1, x2 = max(0, x1), min(w, x2)
    y1, y2 = max(0, y1), min(h, y2)
    crop = image_bgr[y1:y2, x1:x2]
    if crop.size == 0 or crop.shape[0] < 16 or crop.shape[1] < 16:
        return {
            "laplacian_var": 0.0,
            "glare_ratio": 1.0,
            "chroma_std": 0.0,
            "hf_moire_ratio": 1.0,
            "passive_score": 0.0,
        }

    # Normalize crop to 128x128 for resolution-independent sharpness/frequency metrics
    if cv2 is not None:
        norm_crop = cv2.resize(crop, (128, 128), interpolation=cv2.INTER_AREA)
        gray = cv2.cvtColor(norm_crop, cv2.COLOR_BGR2GRAY)
        lap_var = float(cv2.Laplacian(gray, cv2.CV_64F).var())
        hsv = cv2.cvtColor(norm_crop, cv2.COLOR_BGR2HSV)
        glare_mask = (hsv[:, :, 2] >= 245) & (hsv[:, :, 1] <= 28)
        glare_ratio = float(np.mean(glare_mask))
        ycrcb = cv2.cvtColor(norm_crop, cv2.COLOR_BGR2YCrCb)
        chroma_std = float(0.5 * (np.std(ycrcb[:, :, 1]) + np.std(ycrcb[:, :, 2])))
    else:
        ys = np.linspace(0, crop.shape[0] - 1, 128).astype(np.int32)
        xs = np.linspace(0, crop.shape[1] - 1, 128).astype(np.int32)
        norm_crop = crop[np.ix_(ys, xs)]
        b = norm_crop[:, :, 0].astype(np.float32)
        g = norm_crop[:, :, 1].astype(np.float32)
        r = norm_crop[:, :, 2].astype(np.float32)
        gray = (0.114 * b + 0.587 * g + 0.299 * r).astype(np.float32)
        # Discrete 4-neighbor Laplacian approximation
        lap = (
            -4.0 * gray[1:-1, 1:-1]
            + gray[:-2, 1:-1]
            + gray[2:, 1:-1]
            + gray[1:-1, :-2]
            + gray[1:-1, 2:]
        )
        lap_var = float(np.var(lap))
        max_c = np.maximum(np.maximum(r, g), b)
        min_c = np.minimum(np.minimum(r, g), b)
        sat = np.where(max_c > 0, (max_c - min_c) / np.maximum(max_c, 1.0) * 255.0, 0.0)
        glare_ratio = float(np.mean((max_c >= 245.0) & (sat <= 28.0)))
        cr = 0.5 * r - 0.4187 * g - 0.0813 * b + 128.0
        cb = -0.1687 * r - 0.3313 * g + 0.5 * b + 128.0
        chroma_std = float(0.5 * (np.std(cr) + np.std(cb)))

    # 2D FFT high-frequency energy concentration (screen pixel-grid / moire cue)
    f_gray = gray.astype(np.float32) - float(np.mean(gray))
    spectrum = np.abs(np.fft.fftshift(np.fft.fft2(f_gray)))
    yy, xx = np.ogrid[:128, :128]
    dist_sq = (yy - 64) ** 2 + (xx - 64) ** 2
    outer_energy = float(np.mean(spectrum[dist_sq >= 36**2])) if np.any(dist_sq >= 36**2) else 0.0
    total_energy = max(1e-5, float(np.mean(spectrum)))
    hf_moire_ratio = float(outer_energy / total_energy)

    # Combine supporting passive score in [0, 1]
    sharpness_score = min(1.0, max(0.0, (lap_var - 10.0) / 70.0))
    glare_score = max(0.0, 1.0 - (glare_ratio / 0.22))
    chroma_score = min(1.0, max(0.0, (chroma_std - 2.5) / 9.0))
    moire_score = max(0.0, min(1.0, 1.0 - max(0.0, hf_moire_ratio - 0.48) / 0.35))

    passive_score = 0.35 * sharpness_score + 0.30 * glare_score + 0.20 * chroma_score + 0.15 * moire_score
    return {
        "laplacian_var": round(lap_var, 2),
        "glare_ratio": round(glare_ratio, 4),
        "chroma_std": round(chroma_std, 2),
        "hf_moire_ratio": round(hf_moire_ratio, 4),
        "passive_score": round(max(0.0, min(1.0, passive_score)), 4),
    }


def _face_crop_mad(img_a: np.ndarray, bbox_a: Sequence[int], img_b: np.ndarray, bbox_b: Sequence[int]) -> float:
    """Mean absolute grayscale difference between two aligned 64x64 face crops."""
    def _crop64(img: np.ndarray, bb: Sequence[int]) -> np.ndarray:
        h, w = img.shape[:2]
        x1, y1, x2, y2 = [int(v) for v in bb]
        x1, x2 = max(0, x1), min(w, x2)
        y1, y2 = max(0, y1), min(h, y2)
        c = img[y1:y2, x1:x2]
        if c.size == 0:
            return np.zeros((64, 64), dtype=np.float32)
        if cv2 is not None:
            g = cv2.cvtColor(cv2.resize(c, (64, 64), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)
            return g.astype(np.float32)
        ys = np.linspace(0, c.shape[0] - 1, 64).astype(np.int32)
        xs = np.linspace(0, c.shape[1] - 1, 64).astype(np.int32)
        sub = c[np.ix_(ys, xs)].astype(np.float32)
        return 0.114 * sub[:, :, 0] + 0.587 * sub[:, :, 1] + 0.299 * sub[:, :, 2]

    return float(np.mean(np.abs(_crop64(img_a, bbox_a) - _crop64(img_b, bbox_b))))


class MultiFrameLivenessChecker:
    """Multi-frame liveness verifier built on InsightFace `2d106det` landmarks + passive cues + optional PAD ONNX.

    Design guarantees:
    - `implemented` is True ONLY when the engine has loaded `landmark_2d_106` (or a dedicated PAD model).
    - Never passes a single static frame when multi-frame verification is invoked.
    - Rejects rigid-plane photo shaking (bbox moves while 3D yaw/pitch & EAR stay flat).
    - Transparently communicates whether a dedicated CNN PAD model is loaded.
    """

    def __init__(self, landmarks_ready: bool = False) -> None:
        self._landmarks_ready: bool = landmarks_ready
        self.pad_adapter = OptionalOnnxPADAdapter(
            model_path=settings.face_pad_model_path,
            provider=settings.face_onnx_provider,
        )

    def set_landmarks_ready(self, ready: bool) -> None:
        self._landmarks_ready = bool(ready)

    @property
    def implemented(self) -> bool:
        return self._landmarks_ready or self.pad_adapter.loaded

    @property
    def pad_model_loaded(self) -> bool:
        return self.pad_adapter.loaded

    def assurance_note(self) -> str:
        if not self.implemented:
            return (
                "Module Liveness chưa sẵn sàng (chưa nạp được 2d106det.onnx và chưa cấu hình model PAD chuyên dụng)."
            )
        if self.pad_adapter.loaded:
            return (
                "Đã kích hoạt Liveness Detection đa khung hình (InsightFace 2d106det Landmarks + Passive Cues + Model PAD ONNX)."
            )
        return (
            "Đã kích hoạt Liveness Detection đa khung hình (InsightFace 2d106det Landmarks: EAR chớp mắt, "
            "biến thiên góc đầu 2D, chống ảnh tĩnh/lắc ảnh phẳng & tín hiệu thụ động). "
            "Lưu ý: chưa nạp model CNN PAD chuyên dụng nên không tuyên bố chống giả mạo video replay độ phân giải cao."
        )

    def evaluate(
        self,
        image: np.ndarray,
        observation: Any = None,
        *,
        sequence_images: Optional[Sequence[np.ndarray]] = None,
        sequence_observations: Optional[Sequence[Any]] = None,
        frame_hashes: Optional[Sequence[str]] = None,
    ) -> LivenessResult:
        """Evaluate liveness over a multi-frame burst.

        If `sequence_images` / `sequence_observations` are omitted or too short, returns
        `input_rejected` (NEVER fakes `live` on a single static frame).
        """
        if not self.implemented:
            return LivenessResult(
                implemented=False,
                status="error",
                score=None,
                failure_code="liveness_landmarks_unavailable",
                pad_model_loaded=self.pad_adapter.loaded,
                note=self.assurance_note(),
            )

        if sequence_images is None or sequence_observations is None:
            return LivenessResult(
                implemented=True,
                status="input_rejected",
                score=0.0,
                failure_code="liveness_frames_required",
                pad_model_loaded=self.pad_adapter.loaded,
                note=(
                    f"Cần chuỗi tối thiểu {settings.face_liveness_min_frames} khung hình liên tiếp "
                    "để xác minh người thật trước camera."
                ),
            )

        imgs = list(sequence_images)
        obs_list = list(sequence_observations)
        min_frames = max(3, int(settings.face_liveness_min_frames))
        max_frames = max(min_frames, int(settings.face_liveness_max_frames))

        if len(imgs) < min_frames or len(obs_list) < min_frames or len(imgs) != len(obs_list):
            return LivenessResult(
                implemented=True,
                status="input_rejected",
                score=0.0,
                failure_code="liveness_frames_required",
                pad_model_loaded=self.pad_adapter.loaded,
                note=f"Số khung hình xác minh không đủ (yêu cầu tối thiểu {min_frames} frame hợp lệ).",
            )

        if len(imgs) > max_frames:
            return LivenessResult(
                implemented=True,
                status="input_rejected",
                score=0.0,
                failure_code="liveness_too_many_frames",
                pad_model_loaded=self.pad_adapter.loaded,
                note=f"Vượt quá số khung hình xác minh tối đa ({max_frames} frame).",
            )

        # 1. Exact duplicate payload check
        hashes = list(frame_hashes) if frame_hashes else [
            hashlib.sha256(im.tobytes()).hexdigest() for im in imgs
        ]
        if len(set(hashes)) < len(hashes):
            return LivenessResult(
                implemented=True,
                status="input_rejected",
                score=0.0,
                failure_code="duplicate_liveness_frames",
                pad_model_loaded=self.pad_adapter.loaded,
                note="Phát hiện khung hình bị gửi trùng lặp trong chuỗi xác minh người thật.",
            )

        # 2. Validate landmarks availability & frame quality across sequence
        ears: List[float] = []
        yaws: List[float] = []
        pitches: List[float] = []
        centers_norm: List[np.ndarray] = []
        scales_norm: List[float] = []

        for im, obs in zip(imgs, obs_list):
            if not getattr(obs, "quality_ok", False):
                return LivenessResult(
                    implemented=True,
                    status="input_rejected",
                    score=0.0,
                    failure_code="liveness_poor_frame_quality",
                    pad_model_loaded=self.pad_adapter.loaded,
                    note=getattr(obs, "quality_message", "Khung hình không đạt chất lượng xác minh."),
                )
            lm = getattr(obs, "landmark_2d_106", None)
            if lm is None:
                return LivenessResult(
                    implemented=True,
                    status="error",
                    score=None,
                    failure_code="liveness_landmarks_unavailable",
                    pad_model_loaded=self.pad_adapter.loaded,
                    note="Không trích xuất được 106 điểm mốc khuôn mặt (2d106det) để xác minh người thật.",
                )
            ear_info = compute_eye_aspect_ratio(lm)
            pose_info = compute_head_pose_2d(lm)
            ears.append(ear_info["ear_mean"])
            yaws.append(pose_info["yaw_proj"])
            pitches.append(pose_info["pitch_ratio"])

            ih, iw = im.shape[:2]
            x1, y1, x2, y2 = obs.bbox
            cx = 0.5 * (x1 + x2) / max(1, iw)
            cy = 0.5 * (y1 + y2) / max(1, ih)
            centers_norm.append(np.array([cx, cy], dtype=np.float32))
            scales_norm.append(float(obs.face_size) / float(max(1, min(ih, iw))))

        # 3. Same-person face embedding consistency across all frames (and primary observation, anti face-swap)
        embeddings = [np.asarray(obs.embedding, dtype=np.float32) for obs in obs_list]
        if observation is not None and getattr(observation, "embedding", None) is not None:
            primary_emb = np.asarray(observation.embedding, dtype=np.float32)
            consistency_pool = [*embeddings, primary_emb]
        else:
            consistency_pool = embeddings

        min_pair_sim = 1.0
        for i in range(len(consistency_pool)):
            for j in range(i + 1, len(consistency_pool)):
                sim = float(np.dot(consistency_pool[i], consistency_pool[j]))
                if sim < min_pair_sim:
                    min_pair_sim = sim

        if min_pair_sim < settings.face_liveness_consistency_threshold:
            return LivenessResult(
                implemented=True,
                status="spoof",
                score=round(max(0.0, min_pair_sim * 0.4), 4),
                failure_code="inconsistent_face_sequence",
                pad_model_loaded=self.pad_adapter.loaded,
                note="Khuôn mặt không nhất quán giữa các khung hình xác minh (nghi ngờ đánh tráo khuôn mặt).",
                signals={"min_sequence_similarity": round(min_pair_sim, 4)},
            )

        # 4. Pixel temporal difference check across aligned face crops (anti frozen/static frame)
        crop_mads = [
            _face_crop_mad(imgs[i], obs_list[i].bbox, imgs[i + 1], obs_list[i + 1].bbox)
            for i in range(len(imgs) - 1)
        ]
        max_crop_mad = max(crop_mads) if crop_mads else 0.0
        if max_crop_mad < 1.2:
            return LivenessResult(
                implemented=True,
                status="spoof",
                score=0.05,
                failure_code="static_image_detected",
                pad_model_loaded=self.pad_adapter.loaded,
                note="Phát hiện ảnh tĩnh không có biến đổi sinh học tự nhiên trước camera.",
                signals={"max_crop_mad": round(max_crop_mad, 3)},
            )

        # 5. Passive texture / glare / blur / moire analysis across frames (median-robust)
        passive_list = [compute_passive_quality_cues(im, obs.bbox) for im, obs in zip(imgs, obs_list)]
        median_lap = float(np.median([p["laplacian_var"] for p in passive_list]))
        max_glare = float(np.max([p["glare_ratio"] for p in passive_list]))
        median_chroma = float(np.median([p["chroma_std"] for p in passive_list]))
        median_moire = float(np.median([p["hf_moire_ratio"] for p in passive_list]))
        median_passive = float(np.median([p["passive_score"] for p in passive_list]))

        # 6. Biological non-rigid movement vs rigid-plane photo-shake detection
        ear_max = max(ears)
        ear_min = min(ears)
        ear_delta = float(ear_max - ear_min)
        ear_rel_drop = float(ear_delta / max(1e-4, ear_max))

        yaw_delta = float(max(yaws) - min(yaws))
        pitch_delta = float(max(pitches) - min(pitches))

        bbox_motion = 0.0
        for i in range(len(centers_norm)):
            for j in range(i + 1, len(centers_norm)):
                d = float(np.linalg.norm(centers_norm[i] - centers_norm[j]))
                if d > bbox_motion:
                    bbox_motion = d
        scale_delta = float(max(scales_norm) - min(scales_norm))

        has_blink_signal = ear_delta >= 0.042 or (ear_delta >= 0.028 and ear_rel_drop >= 0.16)
        has_3d_pose_signal = yaw_delta >= 0.036 or pitch_delta >= 0.028
        has_non_rigid_signal = has_blink_signal or has_3d_pose_signal

        # Optional dedicated PAD ONNX model inference (if configured)
        pad_score: Optional[float] = None
        if self.pad_adapter.loaded:
            ih, iw = imgs[-1].shape[:2]
            x1, y1, x2, y2 = obs_list[-1].bbox
            crop = imgs[-1][max(0, y1):min(ih, y2), max(0, x1):min(iw, x2)]
            pad_score = self.pad_adapter.score_face_crop(crop)

        signals: Dict[str, Any] = {
            "frame_count": len(imgs),
            "min_sequence_similarity": round(min_pair_sim, 4),
            "max_crop_mad": round(max_crop_mad, 3),
            "ear_delta": round(ear_delta, 4),
            "ear_rel_drop": round(ear_rel_drop, 4),
            "yaw_delta": round(yaw_delta, 4),
            "pitch_delta": round(pitch_delta, 4),
            "bbox_motion": round(bbox_motion, 4),
            "scale_delta": round(scale_delta, 4),
            "blink_detected": has_blink_signal,
            "pose_3d_variation": has_3d_pose_signal,
            "laplacian_var": round(median_lap, 2),
            "max_glare_ratio": round(max_glare, 4),
            "chroma_std": round(median_chroma, 2),
            "hf_moire_ratio": round(median_moire, 4),
            "passive_score": round(median_passive, 4),
            "pad_score": round(pad_score, 4) if pad_score is not None else None,
        }

        # Reject strong screen glare / blurry print / flat chromatic spoof cues
        if max_glare > 0.22 or median_lap < 10.0 or median_passive < 0.30:
            return LivenessResult(
                implemented=True,
                status="spoof",
                score=round(min(0.35, median_passive), 4),
                failure_code="passive_spoof_detected",
                pad_model_loaded=self.pad_adapter.loaded,
                note=(
                    "Phát hiện bất thường bề mặt ảnh (lóa màn hình, ảnh mờ hoặc thiếu sắc độ tự nhiên). "
                    "Vui lòng nhìn trực tiếp vào camera."
                ),
                signals=signals,
            )

        # Reject dedicated PAD failure if PAD model is loaded
        if pad_score is not None and pad_score < settings.face_pad_threshold:
            return LivenessResult(
                implemented=True,
                status="spoof",
                score=round(pad_score, 4),
                failure_code="pad_model_rejected",
                pad_model_loaded=True,
                note="Mô hình chống giả mạo (PAD) phát hiện dấu hiệu giả mạo khuôn mặt.",
                signals=signals,
            )

        # Reject rigid-plane photo shaking: bbox translated/scaled without internal 3D parallax or blink
        if (bbox_motion >= 0.035 or scale_delta >= 0.035) and not has_non_rigid_signal:
            return LivenessResult(
                implemented=True,
                status="spoof",
                score=round(min(0.32, 0.25 * median_passive + 0.08), 4),
                failure_code="rigid_plane_motion",
                pad_model_loaded=self.pad_adapter.loaded,
                note=(
                    "Phát hiện chuyển động phẳng bất thường (nghi ngờ di chuyển ảnh tĩnh trước camera). "
                    "Vui lòng nhìn trực tiếp, chớp mắt hoặc xoay đầu nhẹ."
                ),
                signals=signals,
            )

        # Reject static / lifeless sequence lacking natural eye blink or 3D head-pose variation
        if not has_non_rigid_signal:
            return LivenessResult(
                implemented=True,
                status="spoof",
                score=round(min(0.38, 0.30 * median_passive + 0.08), 4),
                failure_code="insufficient_liveness_motion",
                pad_model_loaded=self.pad_adapter.loaded,
                note=(
                    "Không thể xác minh người thật (chưa phát hiện chớp mắt hoặc thay đổi góc nhìn 3D tự nhiên). "
                    "Vui lòng nhìn trực tiếp vào camera và thử lại."
                ),
                signals=signals,
            )

        # Compute calibrated composite score in [0.0, 1.0]
        blink_strength = min(1.0, max(ear_delta / 0.075, ear_rel_drop / 0.25))
        pose_strength = min(1.0, max(yaw_delta / 0.065, pitch_delta / 0.050))
        motion_score = max(blink_strength, pose_strength)
        if has_blink_signal and has_3d_pose_signal:
            motion_score = min(1.0, 0.65 * max(blink_strength, pose_strength) + 0.35 * min(blink_strength, pose_strength) + 0.12)

        consistency_score = min(1.0, max(0.0, (min_pair_sim - 0.50) / 0.40))
        if pad_score is not None:
            final_score = 0.40 * pad_score + 0.30 * motion_score + 0.20 * median_passive + 0.10 * consistency_score
        else:
            final_score = 0.45 * motion_score + 0.35 * median_passive + 0.20 * consistency_score

        final_score = round(max(0.0, min(1.0, final_score)), 4)

        if final_score < settings.face_liveness_min_score:
            return LivenessResult(
                implemented=True,
                status="spoof",
                score=final_score,
                failure_code="liveness_score_too_low",
                pad_model_loaded=self.pad_adapter.loaded,
                note="Điểm xác minh người thật chưa đạt ngưỡng an toàn. Vui lòng cải thiện ánh sáng và thử lại.",
                signals=signals,
            )

        return LivenessResult(
            implemented=True,
            status="live",
            score=final_score,
            failure_code=None,
            pad_model_loaded=self.pad_adapter.loaded,
            note=self.assurance_note(),
            signals=signals,
        )
