"""Comprehensive Liveness Detection Test Suite (Groups A, B, C, D).

Covers:
- Group A: Real human multi-frame signals (blink EAR, slight head turn yaw, nod pitch, varied lighting).
- Group B: Spoof attacks (static printed photo, high-glare phone screen, blurry spoof,
  rigid-plane photo shaking, mid-burst face swap, optional PAD ONNX rejection) -> ZERO attendance!
- Group C: System & input error handling (missing frames, too few frames, duplicate frames,
  corrupt frame, landmarks model failed to load, unexpected liveness service crash) -> ZERO attendance!
- Group D: Full HR integration with `liveness_required=true` & `similarity_threshold=0.62`,
  NV081-compatible 512-d profile check-in / duplicate guard / check-out / `face_scan_logs` persistence,
  and real `buffalo_l` + `2d106det` 512-d embedding invariance verification.
"""

from __future__ import annotations

import base64
import datetime
import io
from pathlib import Path
from typing import List, Optional, Tuple

import numpy as np
from fastapi.testclient import TestClient
from PIL import Image, ImageFilter
import pytest

from app.core.face_crypto import encrypt_embedding
from app.core.security import REVOKED_JTIS, get_db_dependency
from app.db.connection import get_connection
from app.db.seed import DEV_DEFAULT_PASSWORD, seed_database
from app.main import app
from app.services import face_service
from app.services.face_attendance_service import process_kiosk_scan, reset_kiosk_cooldowns
from app.services.face_service import (
    FaceObservation,
    InsightFaceEngine,
    normalize_embedding,
)
from app.services.kiosk_auth_service import AuthenticatedKioskDevice
from app.services.liveness_service import (
    MultiFrameLivenessChecker,
    compute_eye_aspect_ratio,
    compute_head_pose_2d,
)


def _unit_vec(seed: int, dim: int = 512) -> np.ndarray:
    rng = np.random.default_rng(seed)
    v = rng.standard_normal(dim).astype(np.float32)
    return v / np.linalg.norm(v)


def _make_landmarks_106(
    bbox: Tuple[int, int, int, int] = (80, 40, 240, 200),
    *,
    ear_scale: float = 1.0,
    yaw_shift: float = 0.0,
    pitch_shift: float = 0.0,
) -> np.ndarray:
    """Build synthetic 106-point landmarks matching verified InsightFace `2d106det.onnx` indices."""
    x1, y1, x2, y2 = bbox
    w = float(x2 - x1)
    h = float(y2 - y1)
    lm = np.zeros((106, 2), dtype=np.float32)
    # Fill neutral interior points within bbox
    for idx in range(106):
        lm[idx] = [x1 + w * 0.5, y1 + h * 0.5]

    # Left eye: outer=35, inner=39, upper=(41,40,42), lower=(36,33,37), center=38
    le_cx = x1 + w * 0.34
    le_cy = y1 + h * 0.38
    eye_half_w = w * 0.095
    eye_half_h = w * 0.025 * max(0.08, ear_scale)
    lm[35] = [le_cx - eye_half_w, le_cy]
    lm[39] = [le_cx + eye_half_w, le_cy]
    lm[38] = [le_cx, le_cy]
    for idx, dx in zip((41, 40, 42), (-0.35, 0.0, 0.35)):
        lm[idx] = [le_cx + dx * eye_half_w, le_cy - eye_half_h]
    for idx, dx in zip((36, 33, 37), (-0.35, 0.0, 0.35)):
        lm[idx] = [le_cx + dx * eye_half_w, le_cy + eye_half_h]

    # Right eye: inner=89, outer=93, upper=(95,94,96), lower=(90,87,91), center=88
    re_cx = x1 + w * 0.66
    re_cy = y1 + h * 0.38
    lm[89] = [re_cx - eye_half_w, re_cy]
    lm[93] = [re_cx + eye_half_w, re_cy]
    lm[88] = [re_cx, re_cy]
    for idx, dx in zip((95, 94, 96), (-0.35, 0.0, 0.35)):
        lm[idx] = [re_cx + dx * eye_half_w, re_cy - eye_half_h]
    for idx, dx in zip((90, 87, 91), (-0.35, 0.0, 0.35)):
        lm[idx] = [re_cx + dx * eye_half_w, re_cy + eye_half_h]

    # Nose tip=86, Chin=0
    eye_dist = re_cx - le_cx
    eye_mid_y = 0.5 * (le_cy + re_cy)
    chin_y = y1 + h * 0.90
    chin_dist = chin_y - eye_mid_y
    nose_x = le_cx + (0.50 + yaw_shift) * eye_dist
    nose_y = eye_mid_y + (0.42 + pitch_shift) * chin_dist
    lm[86] = [nose_x, nose_y]
    lm[0] = [x1 + w * 0.50, chin_y]
    return lm


def _make_textured_frame(
    seed: int,
    *,
    size: Tuple[int, int] = (320, 240),
    brightness_offset: int = 0,
    blur: bool = False,
    glare: bool = False,
) -> Tuple[np.ndarray, str]:
    """Create a synthetic natural-textured BGR image + JPEG base64 data URL (in RAM only)."""
    rng = np.random.default_rng(seed)
    w, h = size
    # Skin-like chromatic gradient + facial feature contrast (eyes/brows/mouth) so sharpness & chroma are realistic
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    r = 165.0 + 25.0 * np.sin(xx / 14.0 + seed * 0.3) + 18.0 * np.cos(yy / 11.0)
    g = 128.0 + 20.0 * np.cos(xx / 17.0) + 15.0 * np.sin(yy / 13.0 + seed * 0.2)
    b = 104.0 + 16.0 * np.sin((xx + yy) / 19.0)
    noise = rng.normal(0.0, 12.0, size=(h, w, 3))
    rgb = np.stack([r, g, b], axis=-1) + noise + float(brightness_offset)

    # Add crisp high-contrast horizontal facial edge bands (simulating eyes/eyebrows/lips texture)
    rgb[82:96, 110:155, :] -= 55.0
    rgb[82:96, 175:220, :] -= 55.0
    rgb[145:156, 130:195, 0] += 35.0
    rgb[145:156, 130:195, 1:] -= 30.0

    rgb = np.clip(rgb, 0, 255).astype(np.uint8)
    pil_img = Image.fromarray(rgb, mode="RGB")

    if blur:
        pil_img = pil_img.filter(ImageFilter.GaussianBlur(radius=7.5))
        rgb = np.asarray(pil_img, dtype=np.uint8)

    if glare:
        # Simulate bright phone screen specular reflection covering ~38% of face crop (leaves lower face dynamic)
        rgb = rgb.copy()
        rgb[42:112, 85:235, :] = 254
        pil_img = Image.fromarray(rgb, mode="RGB")

    buf = io.BytesIO()
    pil_img.save(buf, format="JPEG", quality=88)
    data_url = f"data:image/jpeg;base64,{base64.b64encode(buf.getvalue()).decode('ascii')}"
    bgr = rgb[:, :, ::-1].copy()
    return bgr, data_url


def _make_obs(
    vec: np.ndarray,
    *,
    bbox: Tuple[int, int, int, int] = (80, 40, 240, 200),
    ear_scale: float = 1.0,
    yaw_shift: float = 0.0,
    pitch_shift: float = 0.0,
    include_landmarks: bool = True,
    brightness: float = 128.0,
) -> FaceObservation:
    face_size = min(bbox[2] - bbox[0], bbox[3] - bbox[1])
    lm = (
        _make_landmarks_106(bbox, ear_scale=ear_scale, yaw_shift=yaw_shift, pitch_shift=pitch_shift)
        if include_landmarks
        else None
    )
    return FaceObservation(
        bbox=list(bbox),
        detection_score=0.96,
        embedding=normalize_embedding(vec, 512),
        brightness=brightness,
        face_size=face_size,
        quality_ok=face_size >= 80 and brightness >= 40.0,
        quality_message="Đạt kiểm tra chất lượng cơ bản.",
        landmark_2d_106=lm,
    )


class SequenceMockFaceEngine(InsightFaceEngine):
    """Deterministic multi-frame mock engine returning frame-specific FaceObservations."""

    def __init__(self, *, ready: bool = True, landmarks_ready: bool = True) -> None:
        super().__init__()
        self._mock_ready = ready
        self._landmarks_ready = landmarks_ready
        self.liveness.set_landmarks_ready(landmarks_ready)
        self.initialized = True
        self.model_checksum = "test-buffalo-l-2d106-checksum"
        self.queue: List[List[FaceObservation]] = []
        self.fallback_faces: List[FaceObservation] = []

    @property
    def ready(self) -> bool:
        return self._mock_ready

    def initialize(self, force_reload: bool = False) -> bool:
        self.initialized = True
        return self._mock_ready

    def detect_faces(self, image: np.ndarray) -> List[FaceObservation]:
        if not self._mock_ready:
            raise RuntimeError("Mock engine not ready")
        if self.queue:
            return list(self.queue.pop(0))
        return list(self.fallback_faces)


def _enable_live_like_kiosk_policy(conn) -> None:
    """Mirror production Supabase policy: liveness_required=true & similarity_threshold=0.62."""
    for key, val in [
        ("kiosk.liveness_required", "true"),
        ("kiosk.similarity_threshold", "0.62"),
        ("kiosk.second_best_margin", "0.06"),
        ("kiosk.auto_punch_enabled", "true"),
    ]:
        conn.execute(
            """
            INSERT INTO system_settings (setting_key, setting_value, category)
            VALUES (?, ?, 'kiosk')
            ON CONFLICT(setting_key) DO UPDATE SET setting_value = excluded.setting_value
            """,
            (key, val),
        )
    conn.commit()


def _insert_nv081_and_profile(conn, vec: np.ndarray) -> None:
    """Create NV081 with a valid buffalo_l v1 512-d encrypted profile in the isolated test DB."""
    conn.execute(
        """
        INSERT OR IGNORE INTO employees (
            employee_id, full_name, department_id, position, role, email, employment_status, start_date
        ) VALUES ('NV081', 'Trac The', 'DEPT_SALES', 'Chuyên viên Kinh doanh', 'employee', 'nv081@company.vn', 'active', '2026-01-10')
        """
    )
    ct = encrypt_embedding(vec, expected_dim=512)
    conn.execute(
        """
        INSERT OR REPLACE INTO face_profiles (
            employee_id, embedding_ciphertext, model_provider, model_name, model_version,
            model_checksum, embedding_dimension, preprocessing_version, threshold_version,
            consent_given, consent_at, consent_version, enrolled_by_user_id, sample_count, is_active
        ) VALUES (
            'NV081', ?, 'insightface', 'buffalo_l', 'v1', 'test-buffalo-l-2d106-checksum',
            512, 'v1', 'v1', 1, '2026-11-01 08:00:00', 'v1.0', 'USR002', 4, 1
        )
        """,
        (ct,),
    )
    conn.commit()


@pytest.fixture()
def liveness_env(tmp_path: Path):
    db_file = tmp_path / "liveness_test.db"
    seed_database(db_path=db_file, reset=True)
    REVOKED_JTIS.clear()
    reset_kiosk_cooldowns()

    conn = get_connection(db_file, readonly=False)
    try:
        _enable_live_like_kiosk_policy(conn)
    finally:
        conn.close()

    orig_engine = face_service.get_face_engine()
    mock_engine = SequenceMockFaceEngine(ready=True, landmarks_ready=True)
    face_service.set_face_engine(mock_engine)

    def _override_db():
        c = get_connection(db_file, readonly=False)
        try:
            yield c
        finally:
            c.close()

    app.dependency_overrides[get_db_dependency] = _override_db
    try:
        with TestClient(app) as client:
            yield client, db_file, mock_engine
    finally:
        app.dependency_overrides.clear()
        face_service.set_face_engine(orig_engine)
        reset_kiosk_cooldowns()


def _test_device() -> AuthenticatedKioskDevice:
    return AuthenticatedKioskDevice(
        kiosk_device_id="KIOSK-HQ-01",
        device_name="Cổng chính Tầng 1",
        location_name="Sảnh lễ tân HQ",
        branch_name="Trụ sở chính Hà Nội",
        device_status="active",
        is_active=True,
        session_id="KS-LIVENESS-TEST",
    )


def _login(client: TestClient, username: str) -> dict:
    resp = client.post("/api/auth/login", json={"username": username, "password": DEV_DEFAULT_PASSWORD})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


# =============================================================================
# GROUP A: REAL HUMAN MULTI-FRAME LIVENESS SIGNALS
# =============================================================================

def test_group_a_real_human_liveness_cases():
    checker = MultiFrameLivenessChecker(landmarks_ready=True)
    vec = _unit_vec(81)

    # Sanity-check geometric helpers directly
    ear_open = compute_eye_aspect_ratio(_make_landmarks_106(ear_scale=1.0))["ear_mean"]
    ear_closed = compute_eye_aspect_ratio(_make_landmarks_106(ear_scale=0.25))["ear_mean"]
    assert ear_open - ear_closed >= 0.08

    pose_center = compute_head_pose_2d(_make_landmarks_106(yaw_shift=0.0, pitch_shift=0.0))
    pose_turned = compute_head_pose_2d(_make_landmarks_106(yaw_shift=0.07, pitch_shift=0.0))
    assert abs(pose_turned["yaw_proj"] - pose_center["yaw_proj"]) >= 0.065

    # A1. Real human blinking across 4 frames
    imgs_blink = [_make_textured_frame(10 + i)[0] for i in range(4)]
    obs_blink = [
        _make_obs(vec, ear_scale=1.0),
        _make_obs(vec, ear_scale=0.30),
        _make_obs(vec, ear_scale=0.95),
        _make_obs(vec, ear_scale=1.02),
    ]
    res_blink = checker.evaluate(
        imgs_blink[-1], obs_blink[-1], sequence_images=imgs_blink, sequence_observations=obs_blink
    )
    assert res_blink.status == "live", res_blink
    assert res_blink.score is not None and res_blink.score >= 0.55
    assert res_blink.signals["blink_detected"] is True

    # A2. Real human slight horizontal head turn (yaw parallax)
    imgs_yaw = [_make_textured_frame(20 + i)[0] for i in range(4)]
    obs_yaw = [
        _make_obs(vec, yaw_shift=-0.01),
        _make_obs(vec, yaw_shift=0.055),
        _make_obs(vec, yaw_shift=0.02),
        _make_obs(vec, yaw_shift=-0.015),
    ]
    res_yaw = checker.evaluate(
        imgs_yaw[-1], obs_yaw[-1], sequence_images=imgs_yaw, sequence_observations=obs_yaw
    )
    assert res_yaw.status == "live", res_yaw
    assert res_yaw.signals["pose_3d_variation"] is True

    # A3. Real human subtle nod / gaze pitch shift
    imgs_pitch = [_make_textured_frame(30 + i)[0] for i in range(4)]
    obs_pitch = [
        _make_obs(vec, pitch_shift=0.0),
        _make_obs(vec, pitch_shift=0.052),
        _make_obs(vec, pitch_shift=0.018),
        _make_obs(vec, pitch_shift=-0.012),
    ]
    res_pitch = checker.evaluate(
        imgs_pitch[-1], obs_pitch[-1], sequence_images=imgs_pitch, sequence_observations=obs_pitch
    )
    assert res_pitch.status == "live", res_pitch
    assert res_pitch.signals["pose_3d_variation"] is True

    # A4. Real human under varied lighting (dimmer & brighter indoor office light)
    imgs_light = [
        _make_textured_frame(40 + i, brightness_offset=off)[0]
        for i, off in enumerate((-30, -15, +15, +28))
    ]
    obs_light = [
        _make_obs(vec, ear_scale=1.0, brightness=82.0),
        _make_obs(vec, ear_scale=0.35, brightness=95.0),
        _make_obs(vec, ear_scale=0.98, brightness=135.0),
        _make_obs(vec, ear_scale=1.0, yaw_shift=0.04, brightness=148.0),
    ]
    res_light = checker.evaluate(
        imgs_light[-1], obs_light[-1], sequence_images=imgs_light, sequence_observations=obs_light
    )
    assert res_light.status == "live", res_light
    assert res_light.pad_model_loaded is False  # Honest disclosure when no CNN PAD ONNX configured


# =============================================================================
# GROUP B: SPOOF ATTACKS -> STRICTLY REJECTED, ZERO ATTENDANCE CREATED
# =============================================================================

def test_group_b_spoof_attacks_rejected_zero_attendance(liveness_env):
    client, db_file, mock_engine = liveness_env
    vec_nv081 = _unit_vec(81)
    vec_attacker = _unit_vec(999)
    device = _test_device()
    workday_dt = datetime.datetime(2026, 12, 9, 8, 30, 0)

    conn = get_connection(db_file, readonly=False)
    try:
        _insert_nv081_and_profile(conn, vec_nv081)

        def _att_count() -> int:
            return int(
                conn.execute(
                    "SELECT COUNT(*) FROM attendance WHERE employee_id = 'NV081' AND work_date = '2026-12-09'"
                ).fetchone()[0]
            )

        # B1. Static printed photo (distinct JPEG files due to tiny background sensor noise, frozen face crop)
        base_img, _ = _make_textured_frame(100)
        static_urls: List[str] = []
        for idx in range(4):
            arr = base_img[:, :, ::-1].copy()
            # Perturb small top-left background patch well outside face bbox (80..240, 40..200)
            arr[0:16, 0:16, :] = (arr[0:16, 0:16, :].astype(np.int32) + (idx + 1) * 37) % 255
            buf = io.BytesIO()
            Image.fromarray(arr).save(buf, format="JPEG", quality=92)
            static_urls.append(f"data:image/jpeg;base64,{base64.b64encode(buf.getvalue()).decode('ascii')}")

        mock_engine.fallback_faces = [_make_obs(vec_nv081)]
        r_static = process_kiosk_scan(
            conn, device, static_urls[-1], liveness_frames=static_urls, now_override=workday_dt
        )
        assert r_static["status"] == "liveness_failed"
        assert r_static["result"] == "liveness_failed"
        assert r_static["liveness"]["status"] == "spoof"
        assert r_static["failure_code"] in ("static_image_detected", "insufficient_liveness_motion")
        assert _att_count() == 0

        # B2. High-glare phone screen spoof (even with brightness variation across frames)
        glare_urls = [_make_textured_frame(200 + i, brightness_offset=i * 9, glare=True)[1] for i in range(4)]
        mock_engine.queue = [
            [_make_obs(vec_nv081, ear_scale=1.0)],  # primary (f3)
            [_make_obs(vec_nv081, ear_scale=1.0)],  # f0
            [_make_obs(vec_nv081, ear_scale=0.3)],  # f1
            [_make_obs(vec_nv081, ear_scale=1.0)],  # f2
        ]
        r_glare = process_kiosk_scan(
            conn, device, glare_urls[-1], liveness_frames=glare_urls, now_override=workday_dt
        )
        assert r_glare["status"] == "liveness_failed"
        assert r_glare["failure_code"] == "passive_spoof_detected"
        assert _att_count() == 0

        # B3. Blurry printed photo spoof (even with brightness variation across frames)
        blur_urls = [_make_textured_frame(250 + i, brightness_offset=i * 9, blur=True)[1] for i in range(4)]
        mock_engine.queue = [
            [_make_obs(vec_nv081, ear_scale=1.0)],
            [_make_obs(vec_nv081, ear_scale=1.0)],
            [_make_obs(vec_nv081, ear_scale=0.3)],
            [_make_obs(vec_nv081, ear_scale=1.0)],
        ]
        r_blur = process_kiosk_scan(
            conn, device, blur_urls[-1], liveness_frames=blur_urls, now_override=workday_dt
        )
        assert r_blur["status"] == "liveness_failed"
        assert r_blur["failure_code"] == "passive_spoof_detected"
        assert _att_count() == 0

        # B4. Rigid-plane photo shaking (bbox moves/scales significantly while EAR & 3D yaw/pitch stay flat!)
        shake_urls = [_make_textured_frame(300 + i)[1] for i in range(4)]
        # Note: process_kiosk_scan decodes primary (f3) first, then f0, f1, f2 (reusing f3)
        obs_f0 = _make_obs(vec_nv081, bbox=(40, 30, 190, 180), ear_scale=1.0, yaw_shift=0.0, pitch_shift=0.0)
        obs_f1 = _make_obs(vec_nv081, bbox=(105, 50, 265, 210), ear_scale=1.0, yaw_shift=0.0, pitch_shift=0.0)
        obs_f2 = _make_obs(vec_nv081, bbox=(55, 65, 200, 210), ear_scale=1.0, yaw_shift=0.0, pitch_shift=0.0)
        obs_f3 = _make_obs(vec_nv081, bbox=(90, 35, 250, 195), ear_scale=1.0, yaw_shift=0.0, pitch_shift=0.0)
        mock_engine.queue = [[obs_f3], [obs_f0], [obs_f1], [obs_f2]]
        r_shake = process_kiosk_scan(
            conn, device, shake_urls[-1], liveness_frames=shake_urls, now_override=workday_dt
        )
        assert r_shake["status"] == "liveness_failed"
        assert r_shake["failure_code"] == "rigid_plane_motion"
        assert r_shake["liveness"]["status"] == "spoof"
        assert _att_count() == 0

        # B5. Face-swap attack: attacker blinks in liveness_frames[0..2], then swaps NV081 photo into primary image!
        swap_urls = [_make_textured_frame(400 + i)[1] for i in range(4)]
        mock_engine.queue = [
            [_make_obs(vec_nv081, ear_scale=1.0)],      # primary image = NV081 photo
            [_make_obs(vec_attacker, ear_scale=1.0)],   # f0 = attacker
            [_make_obs(vec_attacker, ear_scale=0.3)],   # f1 = attacker blinking
            [_make_obs(vec_attacker, ear_scale=1.0)],   # f2 = attacker
        ]
        r_swap = process_kiosk_scan(
            conn, device, swap_urls[-1], liveness_frames=swap_urls, now_override=workday_dt
        )
        assert r_swap["status"] == "liveness_failed"
        assert r_swap["failure_code"] == "inconsistent_face_sequence"
        assert _att_count() == 0

        # B6. Dedicated ONNX PAD adapter rejects spoof even when motion is present
        pad_urls = [_make_textured_frame(500 + i)[1] for i in range(4)]
        mock_engine.queue = [
            [_make_obs(vec_nv081, ear_scale=1.0)],
            [_make_obs(vec_nv081, ear_scale=1.0)],
            [_make_obs(vec_nv081, ear_scale=0.3)],
            [_make_obs(vec_nv081, ear_scale=1.0)],
        ]
        mock_engine.liveness.pad_adapter._session = object()  # simulate loaded PAD session
        mock_engine.liveness.pad_adapter.score_face_crop = lambda crop: 0.18  # type: ignore[method-assign]
        r_pad = process_kiosk_scan(
            conn, device, pad_urls[-1], liveness_frames=pad_urls, now_override=workday_dt
        )
        assert r_pad["status"] == "liveness_failed"
        assert r_pad["failure_code"] == "pad_model_rejected"
        assert r_pad["liveness"]["pad_model_loaded"] is True
        assert _att_count() == 0
    finally:
        conn.close()


# =============================================================================
# GROUP C: SYSTEM & INPUT ERRORS -> STRICTLY BLOCK ATTENDANCE
# =============================================================================

def test_group_c_system_errors_strictly_block_attendance(liveness_env):
    client, db_file, mock_engine = liveness_env
    vec_nv081 = _unit_vec(81)
    device = _test_device()
    workday_dt = datetime.datetime(2026, 12, 9, 8, 35, 0)

    conn = get_connection(db_file, readonly=False)
    try:
        _insert_nv081_and_profile(conn, vec_nv081)
        mock_engine.fallback_faces = [_make_obs(vec_nv081)]

        def _att_count() -> int:
            return int(
                conn.execute(
                    "SELECT COUNT(*) FROM attendance WHERE employee_id = 'NV081' AND work_date = '2026-12-09'"
                ).fetchone()[0]
            )

        # C1. Single static frame with liveness_frames omitted -> BLOCKED
        _, f0 = _make_textured_frame(601)
        r_missing = process_kiosk_scan(conn, device, f0, liveness_frames=None, now_override=workday_dt)
        assert r_missing["status"] == "liveness_failed"
        assert r_missing["failure_code"] == "liveness_frames_required"
        assert _att_count() == 0

        # C2. Too few frames (2 < min 3) -> BLOCKED
        _, f1 = _make_textured_frame(602)
        r_short = process_kiosk_scan(conn, device, f1, liveness_frames=[f0, f1], now_override=workday_dt)
        assert r_short["status"] == "liveness_failed"
        assert r_short["failure_code"] == "liveness_frames_required"
        assert _att_count() == 0

        # C3. Duplicate copy-pasted frames in burst -> BLOCKED
        r_dup = process_kiosk_scan(conn, device, f0, liveness_frames=[f0, f0, f0, f0], now_override=workday_dt)
        assert r_dup["status"] == "liveness_failed"
        assert r_dup["failure_code"] == "duplicate_liveness_frames"
        assert _att_count() == 0

        # C4. Corrupt frame inside liveness_frames -> BLOCKED
        _, f2 = _make_textured_frame(603)
        corrupt = "data:image/jpeg;base64,!!!NOT_VALID_BASE64_DATA!!!"
        r_corrupt = process_kiosk_scan(
            conn, device, f2, liveness_frames=[f0, f1, corrupt, f2], now_override=workday_dt
        )
        assert r_corrupt["status"] == "liveness_failed"
        assert r_corrupt["result"] == "input_rejected"
        assert _att_count() == 0

        # C5. Landmarks model (2d106det.onnx) failed to load -> system error, NEVER fake live!
        mock_engine._landmarks_ready = False
        mock_engine.liveness.set_landmarks_ready(False)
        assert mock_engine.status()["liveness_implemented"] is False
        _, f3 = _make_textured_frame(604)
        r_nolm = process_kiosk_scan(
            conn, device, f3, liveness_frames=[f0, f1, f2, f3], now_override=workday_dt
        )
        assert r_nolm["status"] == "liveness_error"
        assert r_nolm["result"] == "error"
        assert r_nolm["failure_code"] == "liveness_landmarks_unavailable"
        assert "liên hệ quản trị viên" in r_nolm["message"]
        assert _att_count() == 0

        # C6. Unexpected exception inside Liveness service -> caught, logged, BLOCKED (never bypass!)
        mock_engine._landmarks_ready = True
        mock_engine.liveness.set_landmarks_ready(True)
        orig_eval = mock_engine.liveness.evaluate

        def _boom(*args, **kwargs):
            raise RuntimeError("Simulated ONNX runtime crash")

        mock_engine.liveness.evaluate = _boom  # type: ignore[method-assign]
        try:
            r_crash = process_kiosk_scan(
                conn, device, f3, liveness_frames=[f0, f1, f2, f3], now_override=workday_dt
            )
        finally:
            mock_engine.liveness.evaluate = orig_eval  # type: ignore[method-assign]

        assert r_crash["status"] == "liveness_error"
        assert r_crash["result"] == "error"
        assert r_crash["failure_code"] == "liveness_service_error"
        assert r_crash["liveness"]["status"] == "error"
        assert _att_count() == 0
    finally:
        conn.close()

    # C7. Pydantic request validation rejects empty/invalid liveness_frames cleanly (422)
    admin_headers = _login(client, "admin@company.vn")
    pair = client.post("/api/kiosk/devices/KIOSK-HQ-01/pairing-code", headers=admin_headers).json()
    kiosk = TestClient(app)
    assert kiosk.post(
        "/api/kiosk/activate",
        json={"kiosk_device_id": "KIOSK-HQ-01", "pairing_code": pair["pairing_code"]},
    ).status_code == 200
    _, valid_frame = _make_textured_frame(701)
    bad_req = kiosk.post(
        "/api/kiosk/scan",
        json={"image": valid_frame, "liveness_frames": ["short"]},
    )
    assert bad_req.status_code == 422


# =============================================================================
# GROUP D: HR INTEGRATION, NV081 COMPATIBILITY & REAL BUFFALO_L INVARIANCE
# =============================================================================

def test_group_d_hr_integration_checkin_checkout_logs_and_nv081_compat(liveness_env):
    client, db_file, mock_engine = liveness_env
    hr_headers = _login(client, "hr@company.vn")
    admin_headers = _login(client, "admin@company.vn")

    vec_nv081 = _unit_vec(81)
    device = _test_device()
    workday = "2026-12-09"

    conn = get_connection(db_file, readonly=False)
    try:
        _insert_nv081_and_profile(conn, vec_nv081)

        # Helper to produce a valid real-human blinking burst
        def _human_burst(seed_base: int) -> List[str]:
            urls = [_make_textured_frame(seed_base + i)[1] for i in range(4)]
            # Decode order in process_kiosk_scan: primary (f3) first, then f0, f1, f2
            mock_engine.queue = [
                [_make_obs(vec_nv081, ear_scale=1.0, yaw_shift=0.01)],   # f3 (primary)
                [_make_obs(vec_nv081, ear_scale=1.0, yaw_shift=0.0)],    # f0
                [_make_obs(vec_nv081, ear_scale=0.28, yaw_shift=0.05)],  # f1 (blink + micro-turn)
                [_make_obs(vec_nv081, ear_scale=0.98, yaw_shift=0.02)],  # f2
            ]
            return urls

        # D1. Valid CHECK-IN for NV081 at 08:20:00 (liveness_required=true, threshold=0.62)
        in_urls = _human_burst(800)
        r_in = process_kiosk_scan(
            conn,
            device,
            in_urls[-1],
            liveness_frames=in_urls,
            now_override=datetime.datetime(2026, 12, 9, 8, 20, 0),
        )
        assert r_in["status"] == "recognition_success", r_in
        assert r_in["action"] == "check_in"
        assert r_in["employee"]["employee_id"] == "NV081"
        assert r_in["employee"]["full_name"] == "Trac The"
        assert r_in["similarity_score"] >= 0.99
        assert r_in["liveness"]["implemented"] is True
        assert r_in["liveness"]["status"] == "live"
        assert r_in["liveness"]["score"] is not None and r_in["liveness"]["score"] >= 0.55
        assert r_in["attendance"]["source"] == "face_kiosk"
        assert r_in["attendance"]["check_in"] == f"{workday} 08:20:00"

        # D2. Duplicate CHECK-IN 4 minutes later -> blocked as duplicate_checkin
        dup_urls = _human_burst(820)
        r_dup = process_kiosk_scan(
            conn,
            device,
            dup_urls[-1],
            liveness_frames=dup_urls,
            now_override=datetime.datetime(2026, 12, 9, 8, 24, 0),
        )
        assert r_dup["status"] == "attendance_already_completed"
        assert r_dup["failure_code"] == "duplicate_checkin"
        assert r_dup["liveness"]["status"] == "live"

        # D3. Valid CHECK-OUT for NV081 at 17:40:00
        out_urls = _human_burst(840)
        r_out = process_kiosk_scan(
            conn,
            device,
            out_urls[-1],
            liveness_frames=out_urls,
            now_override=datetime.datetime(2026, 12, 9, 17, 40, 0),
        )
        assert r_out["status"] == "recognition_success", r_out
        assert r_out["action"] == "check_out"
        assert r_out["attendance"]["check_out"] == f"{workday} 17:40:00"
        assert r_out["liveness"]["status"] == "live"
    finally:
        conn.close()

    # D4. Verify HR Portal APIs see synced face_kiosk attendance & real liveness_status/liveness_score in logs
    att_res = client.get("/api/attendance?period=2026-12&source=face_kiosk", headers=hr_headers)
    assert att_res.status_code == 200
    nv081_rows = [r for r in att_res.json()["items"] if r["employee_id"] == "NV081" and r["work_date"] == workday]
    assert len(nv081_rows) == 1
    assert nv081_rows[0]["check_in"] == f"{workday} 08:20:00"
    assert nv081_rows[0]["check_out"] == f"{workday} 17:40:00"

    logs_res = client.get("/api/face/logs?device_id=KIOSK-HQ-01", headers=hr_headers)
    assert logs_res.status_code == 200
    log_items = logs_res.json()["items"]
    live_logs = [l for l in log_items if l["employee_id"] == "NV081" and l["liveness_status"] == "live"]
    assert len(live_logs) >= 3
    assert all(l["liveness_score"] is not None and 0.55 <= float(l["liveness_score"]) <= 1.0 for l in live_logs)

    # D5. Verify `/api/kiosk/status` reports liveness_implemented=True & liveness_required=True over HTTP
    pair = client.post("/api/kiosk/devices/KIOSK-HQ-01/pairing-code", headers=admin_headers).json()
    kiosk = TestClient(app)
    act = kiosk.post(
        "/api/kiosk/activate",
        json={"kiosk_device_id": "KIOSK-HQ-01", "pairing_code": pair["pairing_code"]},
    )
    assert act.status_code == 200
    st = kiosk.get("/api/kiosk/status").json()
    assert st["engine"]["liveness_implemented"] is True
    assert st["engine"]["landmarks_ready"] is True
    assert st["kiosk_config"]["liveness_required"] is True
    assert st["kiosk_config"]["liveness_min_frames"] >= 3


def test_real_buffalo_l_2d106det_embedding_invariance_if_available():
    """Verify with REAL InsightFace buffalo_l weights (when installed) that adding 2d106det leaves 512-d embeddings bit-for-bit identical."""
    try:
        from insightface.app import FaceAnalysis
        from insightface.data import get_image as ins_get_image
    except ImportError:
        pytest.skip("insightface/cv2 not installed in this Python interpreter (verified separately via face_webcam_demo .venv)")

    img = ins_get_image("t1")
    if img is None:
        pytest.skip("InsightFace bundled sample image t1 not present")

    engine = InsightFaceEngine()
    assert engine.initialize(force_reload=True) is True
    assert engine.landmarks_ready is True
    assert engine.liveness.implemented is True

    obs_list = engine.detect_faces(img)
    assert len(obs_list) >= 1
    assert all(o.landmark_2d_106 is not None and o.landmark_2d_106.shape == (106, 2) for o in obs_list)

    # Compare against baseline detection+recognition only
    baseline = FaceAnalysis(
        name="buffalo_l",
        root=str(engine.model_root),
        allowed_modules=["detection", "recognition"],
        providers=[engine.provider],
    )
    baseline.prepare(ctx_id=-1, det_size=(640, 640))
    base_faces = baseline.get(img)
    assert len(base_faces) == len(obs_list)

    for obs, bf in zip(obs_list, base_faces):
        base_emb = normalize_embedding(bf.embedding, 512)
        cos = float(np.dot(obs.embedding, base_emb))
        assert cos >= 0.999999, f"Embedding drift detected: cos={cos}"


def test_step6_postgres_left_join_uses_for_update_of_e_and_handles_db_errors(liveness_env):
    """Guard against PostgreSQL `FOR UPDATE cannot be applied to the nullable side of an outer join`
    and ensure `process_kiosk_scan()` ALWAYS returns a structured response on unexpected DB errors."""
    import inspect
    from app.services import face_attendance_service

    src = inspect.getsource(face_attendance_service.process_kiosk_scan)
    assert "FOR UPDATE OF e" in src
    assert "LEFT JOIN users u ON u.employee_id = e.employee_id\n            WHERE e.employee_id = ?{emp_lock_suffix}" in src

    _, db_file, mock_engine = liveness_env
    vec_nv081 = _unit_vec(81)
    device = _test_device()
    conn = get_connection(db_file, readonly=False)
    try:
        _insert_nv081_and_profile(conn, vec_nv081)
        urls = [_make_textured_frame(950 + i)[1] for i in range(4)]
        mock_engine.queue = [
            [_make_obs(vec_nv081, ear_scale=1.0, yaw_shift=0.01)],
            [_make_obs(vec_nv081, ear_scale=1.0, yaw_shift=0.0)],
            [_make_obs(vec_nv081, ear_scale=0.28, yaw_shift=0.05)],
            [_make_obs(vec_nv081, ear_scale=0.98, yaw_shift=0.02)],
        ]

        # Wrap connection so Step 6 employee lock raises a simulated DB exception
        class _FailingStep6Conn:
            def __init__(self, inner):
                self._inner = inner

            def execute(self, sql, params=None):
                if "COALESCE(u.is_active, 1) AS user_is_active" in sql:
                    raise RuntimeError("Simulated PostgreSQL lock failure")
                return self._inner.execute(sql, params) if params is not None else self._inner.execute(sql)

            def commit(self):
                return self._inner.commit()

            def rollback(self):
                return self._inner.rollback()

        res = process_kiosk_scan(
            _FailingStep6Conn(conn),
            device,
            urls[-1],
            liveness_frames=urls,
            now_override=datetime.datetime(2026, 12, 9, 8, 30, 0),
        )
        assert res["status"] == "system_error"
        assert res["result"] == "error"
        assert res["failure_code"] == "attendance_processing_error"
        assert res["liveness"]["status"] == "live"
    finally:
        conn.close()

