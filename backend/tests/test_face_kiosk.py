"""Comprehensive Backend Tests for Separate Face Attendance Kiosk & InsightFace Integration.

Covers all 25 required backend scenarios deterministically using a mock InsightFace engine
(zero Internet download and zero physical webcam required during automated test runs).
"""

from __future__ import annotations

import base64
import datetime
import io
from pathlib import Path
from typing import List

import numpy as np
from fastapi.testclient import TestClient
from PIL import Image
import pytest

from app.core.face_crypto import decrypt_embedding, encrypt_embedding
from app.core.security import REVOKED_JTIS, get_db_dependency
from app.db.connection import get_connection
from app.db.seed import DEV_DEFAULT_PASSWORD, seed_database
from app.main import app
from app.services import face_service
from app.services.face_attendance_service import process_kiosk_scan, reset_kiosk_cooldowns
from app.services.face_service import (
    FaceEngineUnavailableError,
    FaceObservation,
    InsightFaceEngine,
    compare_embeddings,
    decode_image_frame,
    find_best_match,
    get_face_engine_status,
    normalize_embedding,
)
from app.services.kiosk_auth_service import AuthenticatedKioskDevice


def _make_unit_vec(seed_idx: int, dim: int = 512) -> np.ndarray:
    rng = np.random.default_rng(seed_idx)
    v = rng.standard_normal(dim).astype(np.float32)
    return v / np.linalg.norm(v)


def _make_jpeg_data_url(color: tuple[int, int, int] = (140, 150, 160), size: tuple[int, int] = (320, 240)) -> str:
    img = Image.new("RGB", size, color=color)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85)
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/jpeg;base64,{b64}"


class MockInsightFaceEngine(InsightFaceEngine):
    """Deterministic test double preserving the exact InsightFaceEngine contract."""

    def __init__(self, ready: bool = True) -> None:
        super().__init__()
        self._mock_ready = ready
        self.initialized = True
        self.model_checksum = "test-buffalo-l-checksum-001"
        self.next_faces: List[FaceObservation] = []
        self.error = None if ready else "Model mock chưa sẵn sàng."

    @property
    def ready(self) -> bool:
        return self._mock_ready

    def initialize(self, force_reload: bool = False) -> bool:
        self.initialized = True
        return self._mock_ready

    def detect_faces(self, image: np.ndarray) -> List[FaceObservation]:
        if not self._mock_ready:
            raise FaceEngineUnavailableError(self.error or "Model chưa sẵn sàng.")
        return list(self.next_faces)


def _obs_from_vec(vec: np.ndarray, *, face_size: int = 160, brightness: float = 120.0) -> FaceObservation:
    ok = face_size >= 80 and brightness >= 40.0
    return FaceObservation(
        bbox=[40, 40, 40 + face_size, 40 + face_size],
        detection_score=0.98,
        embedding=normalize_embedding(vec, 512),
        brightness=brightness,
        face_size=face_size,
        quality_ok=ok,
        quality_message="Đạt kiểm tra chất lượng cơ bản." if ok else "Vui lòng đứng gần camera hơn.",
    )


@pytest.fixture()
def face_kiosk_env(tmp_path: Path):
    db_file = tmp_path / "face_kiosk_test.db"
    seed_database(db_path=db_file, reset=True)
    REVOKED_JTIS.clear()
    reset_kiosk_cooldowns()

    orig_engine = face_service.get_face_engine()
    mock_engine = MockInsightFaceEngine(ready=True)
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


def _login(client: TestClient, username: str) -> dict:
    resp = client.post("/api/auth/login", json={"username": username, "password": DEV_DEFAULT_PASSWORD})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def _enroll_employee(
    client: TestClient,
    hr_headers: dict,
    mock_engine: MockInsightFaceEngine,
    employee_id: str,
    vec: np.ndarray,
    *,
    consent: bool = True,
    re_enroll: bool = False,
):
    mock_engine.next_faces = [_obs_from_vec(vec)]
    frames = [
        _make_jpeg_data_url((120 + i * 5, 130 + i * 3, 140 + i * 2))
        for i in range(4)
    ]
    return client.post(
        f"/api/face/profiles/{employee_id}/enroll",
        headers=hr_headers,
        json={
            "frames": frames,
            "consent_given": consent,
            "consent_version": "v1.0",
            "re_enroll": re_enroll,
        },
    )


def _pair_kiosk(client: TestClient, admin_headers: dict, device_id: str = "KIOSK-HQ-01") -> TestClient:
    """Issue pairing code via Admin and activate a SEPARATE cookie-only Kiosk TestClient."""
    pair_res = client.post(f"/api/kiosk/devices/{device_id}/pairing-code", headers=admin_headers)
    assert pair_res.status_code == 200, pair_res.text
    code = pair_res.json()["pairing_code"]

    kiosk_client = TestClient(app)
    act = kiosk_client.post(
        "/api/kiosk/activate",
        json={"kiosk_device_id": device_id, "pairing_code": code},
    )
    assert act.status_code == 200, act.text
    assert act.json()["status"] == "activated"
    return kiosk_client


# =============================================================================
# 1–6. ENGINE STATUS, MODEL NOT READY, IMAGE VALIDATION, EMBEDDING & CRYPTO
# =============================================================================

def test_engine_status_image_validation_and_embedding_crypto(face_kiosk_env):
    client, db_file, mock_engine = face_kiosk_env
    hr_headers = _login(client, "hr@company.vn")

    # 1. Engine status reports model metadata & honest liveness_implemented=False
    st = client.get("/api/face/status", headers=hr_headers)
    assert st.status_code == 200
    body = st.json()
    assert body["engine"]["ready"] is True
    assert body["engine"]["model_name"] == "buffalo_l"
    assert body["engine"]["embedding_dimension"] == 512
    assert body["engine"]["liveness_implemented"] is False

    # 6. Embedding normalization, cosine compare & Fernet ciphertext round-trip
    v1 = _make_unit_vec(101)
    ct = encrypt_embedding(v1, expected_dim=512)
    assert ":" in ct and "v1" in ct
    dec = decrypt_embedding(ct, expected_dim=512)
    assert dec.shape == (512,)
    assert compare_embeddings(v1, dec) > 0.9999

    # 3. Corrupt / invalid format / oversized image rejected cleanly
    bad_preview = client.post("/api/face/preview", headers=hr_headers, json={"image": "not-a-valid-data-url-at-all-000000000000"})
    assert bad_preview.status_code == 400
    bad_b64 = client.post("/api/face/preview", headers=hr_headers, json={"image": "data:image/jpeg;base64,!!!invalid-base64!!!"})
    assert bad_b64.status_code == 400
    with pytest.raises(ValueError):
        decode_image_frame(b"x" * (3 * 1024 * 1024), max_bytes=2 * 1024 * 1024)

    # 2. Model not ready -> 503 on HR preview & engine_unavailable on Kiosk scan
    mock_engine._mock_ready = False
    r503 = client.post("/api/face/preview", headers=hr_headers, json={"image": _make_jpeg_data_url()})
    assert r503.status_code == 503

    admin_headers = _login(client, "admin@company.vn")
    kiosk = _pair_kiosk(client, admin_headers, "KIOSK-HQ-01")
    scan_unavail = kiosk.post("/api/kiosk/scan", json={"image": _make_jpeg_data_url()})
    assert scan_unavail.status_code == 200
    assert scan_unavail.json()["status"] == "engine_unavailable"
    assert scan_unavail.json()["liveness"]["status"] == "not_checked"


# =============================================================================
# 4, 5, 7–12. ENROLLMENT, CONSENT, LEGACY MODEL MISMATCH & MATCHING RULES
# =============================================================================

def test_enrollment_consent_matching_ambiguous_and_legacy_model(face_kiosk_env):
    client, db_file, mock_engine = face_kiosk_env
    hr_headers = _login(client, "hr@company.vn")
    admin_headers = _login(client, "admin@company.vn")

    vec_nv007 = _make_unit_vec(7)
    vec_nv008 = _make_unit_vec(8)
    vec_unknown = _make_unit_vec(999)

    # 12. Missing consent rejected with 400
    no_consent = _enroll_employee(client, hr_headers, mock_engine, "NV007", vec_nv007, consent=False)
    assert no_consent.status_code == 400

    # Enroll NV007 & NV008 with valid consent
    ok7 = _enroll_employee(client, hr_headers, mock_engine, "NV007", vec_nv007, consent=True)
    assert ok7.status_code == 201, ok7.text
    assert "embedding_ciphertext" not in ok7.text

    # Duplicate face across different employee blocked (409)
    dup_face = _enroll_employee(client, hr_headers, mock_engine, "NV008", vec_nv007, consent=True)
    assert dup_face.status_code == 409

    ok8 = _enroll_employee(client, hr_headers, mock_engine, "NV008", vec_nv008, consent=True)
    assert ok8.status_code == 201, ok8.text

    # 11. Legacy SFace 128d profile inserted directly -> shown as needs_re_enrollment & NEVER matched!
    conn = get_connection(db_file, readonly=False)
    try:
        legacy_ct = encrypt_embedding(_make_unit_vec(12, dim=128), expected_dim=128)
        conn.execute(
            """
            INSERT INTO face_profiles (
                employee_id, embedding_ciphertext, model_provider, model_name, model_version,
                embedding_dimension, consent_given, consent_at, enrolled_by_user_id, sample_count, is_active
            ) VALUES ('NV009', ?, 'opencv', 'sface', 'v0', 128, 1, '2026-01-01 08:00:00', 'USR002', 3, 1)
            """,
            (legacy_ct,),
        )
        conn.commit()
    finally:
        conn.close()

    profs = client.get("/api/face/profiles", headers=hr_headers).json()["items"]
    by_id = {p["employee_id"]: p for p in profs}
    assert by_id["NV007"]["enrollment_status"] == "enrolled"
    assert by_id["NV009"]["enrollment_status"] == "needs_re_enrollment"
    assert by_id["NV010"]["enrollment_status"] == "not_enrolled"
    assert all("embedding_ciphertext" not in p for p in profs)

    # Activate Kiosk device
    kiosk = _pair_kiosk(client, admin_headers, "KIOSK-HQ-01")

    # 4. No face -> face_not_found
    mock_engine.next_faces = []
    r_none = kiosk.post("/api/kiosk/scan", json={"image": _make_jpeg_data_url()})
    assert r_none.status_code == 200
    assert r_none.json()["status"] == "face_not_found"
    assert r_none.json()["result"] == "input_rejected"

    # 5. Multiple faces -> multiple_faces
    mock_engine.next_faces = [_obs_from_vec(vec_nv007), _obs_from_vec(vec_nv008)]
    r_multi = kiosk.post("/api/kiosk/scan", json={"image": _make_jpeg_data_url()})
    assert r_multi.status_code == 200
    assert r_multi.json()["status"] == "multiple_faces"

    # 8 & 10. Unknown / unenrolled person -> unrecognized
    mock_engine.next_faces = [_obs_from_vec(vec_unknown)]
    r_unk = kiosk.post("/api/kiosk/scan", json={"image": _make_jpeg_data_url()})
    assert r_unk.status_code == 200
    assert r_unk.json()["recognized"] is False
    assert r_unk.json()["result"] == "unrecognized"

    # 9. Ambiguous match (midpoint between NV007 & NV008 -> margin < 0.06)
    midpoint = normalize_embedding(vec_nv007 + vec_nv008, 512)
    mock_engine.next_faces = [_obs_from_vec(midpoint)]
    r_amb = kiosk.post("/api/kiosk/scan", json={"image": _make_jpeg_data_url()})
    assert r_amb.status_code == 200
    assert r_amb.json()["recognized"] is False
    assert r_amb.json()["result"] == "ambiguous"

    # HR can disable and delete profile cleanly (recording consent withdrawal)
    dis = client.patch("/api/face/profiles/NV008/status", headers=hr_headers, json={"is_active": False})
    assert dis.status_code == 200
    del_res = client.delete("/api/face/profiles/NV008?reason=Nhan%20vien%20rut%20dong%20y", headers=hr_headers)
    assert del_res.status_code == 200


# =============================================================================
# 13–17 & 25. DEVICE PAIRING, EXPIRY, REVOCATION, DISABLED & STRICT ISOLATION
# =============================================================================

def test_kiosk_device_auth_lifecycle_and_hr_isolation(face_kiosk_env):
    client, db_file, mock_engine = face_kiosk_env
    admin_headers = _login(client, "admin@company.vn")
    hr_headers = _login(client, "hr@company.vn")
    emp_headers = _login(client, "nv007@company.vn")

    # 13. Invalid pairing code -> 401
    bad_pair = client.post(
        "/api/kiosk/activate",
        json={"kiosk_device_id": "KIOSK-HQ-01", "pairing_code": "WRONG-CODE-9999"},
    )
    assert bad_pair.status_code == 401

    # 14. Expired pairing code -> 401
    pair = client.post("/api/kiosk/devices/KIOSK-HQ-01/pairing-code", headers=admin_headers).json()
    conn = get_connection(db_file, readonly=False)
    try:
        conn.execute(
            "UPDATE kiosk_devices SET pairing_code_expires_at = '2020-01-01 00:00:00' WHERE kiosk_device_id = 'KIOSK-HQ-01'"
        )
        conn.commit()
    finally:
        conn.close()
    exp_res = client.post(
        "/api/kiosk/activate",
        json={"kiosk_device_id": "KIOSK-HQ-01", "pairing_code": pair["pairing_code"]},
    )
    assert exp_res.status_code == 401

    # Valid pairing + one-time consumption check
    pair2 = client.post("/api/kiosk/devices/KIOSK-HQ-01/pairing-code", headers=admin_headers).json()
    kiosk = TestClient(app)
    act = kiosk.post(
        "/api/kiosk/activate",
        json={"kiosk_device_id": "KIOSK-HQ-01", "pairing_code": pair2["pairing_code"]},
    )
    assert act.status_code == 200
    assert "kiosk_access_token" in kiosk.cookies

    # Reusing the same pairing code MUST fail (one-time only!)
    reuse = TestClient(app).post(
        "/api/kiosk/activate",
        json={"kiosk_device_id": "KIOSK-HQ-01", "pairing_code": pair2["pairing_code"]},
    )
    assert reuse.status_code == 401

    # Kiosk status, live bounding-box preview, recent device history & session refresh work with HttpOnly cookie ONLY
    assert kiosk.get("/api/kiosk/status").status_code == 200
    mock_engine.next_faces = [_obs_from_vec(_make_unit_vec(55))]
    k_prev = kiosk.post("/api/kiosk/preview", json={"image": _make_jpeg_data_url()})
    assert k_prev.status_code == 200
    assert k_prev.json()["face_count"] == 1
    assert len(k_prev.json()["faces"][0]["bbox"]) == 4

    k_rec = kiosk.get("/api/kiosk/recent")
    assert k_rec.status_code == 200
    assert k_rec.json()["kiosk_device_id"] == "KIOSK-HQ-01"
    assert "recent" in k_rec.json()

    assert kiosk.post("/api/kiosk/session/refresh").status_code == 200
    assert kiosk.get("/api/kiosk/status").status_code == 200

    # 25. Kiosk cookie CANNOT access ANY HR or Admin APIs (strict 401!)
    assert kiosk.get("/api/employees").status_code == 401
    assert kiosk.get("/api/attendance").status_code == 401
    assert kiosk.get("/api/face/profiles").status_code == 401
    assert kiosk.get("/api/face/logs").status_code == 401
    assert kiosk.get("/api/kiosk/devices").status_code == 401
    assert kiosk.get("/api/dashboard/summary").status_code == 401

    # HR JWT alone CANNOT call Kiosk device endpoints without Kiosk cookie!
    assert client.get("/api/kiosk/status", headers=hr_headers).status_code == 401
    assert client.post("/api/kiosk/preview", headers=hr_headers, json={"image": _make_jpeg_data_url()}).status_code == 401
    assert client.get("/api/kiosk/recent", headers=hr_headers).status_code == 401
    assert client.post("/api/kiosk/scan", headers=hr_headers, json={"image": _make_jpeg_data_url()}).status_code == 401

    # Non-HR roles cannot manage face profiles (403)
    assert client.get("/api/face/profiles", headers=emp_headers).status_code == 403
    assert client.get("/api/face/profiles", headers=admin_headers).status_code == 403

    # 15. Invalid device cookie token -> 401
    bad_kiosk = TestClient(app)
    bad_kiosk.cookies.set("kiosk_access_token", "ka_forged_invalid_token_1234567890")
    assert bad_kiosk.get("/api/kiosk/status").status_code == 401

    # 16. Disabling device revokes sessions & blocks scan immediately
    dis = client.patch("/api/kiosk/devices/KIOSK-HQ-01", headers=admin_headers, json={"is_active": False})
    assert dis.status_code == 200
    assert kiosk.post("/api/kiosk/scan", json={"image": _make_jpeg_data_url()}).status_code in (401, 403)


# =============================================================================
# 18–24. AUTO CHECK-IN / CHECK-OUT, DUPLICATES, LEAVE, INACTIVE, LOGS & HR SYNC
# =============================================================================

def test_auto_checkin_checkout_policy_guards_logs_and_hr_sync(face_kiosk_env):
    client, db_file, mock_engine = face_kiosk_env
    hr_headers = _login(client, "hr@company.vn")
    admin_headers = _login(client, "admin@company.vn")

    vec_nv007 = _make_unit_vec(77)
    vec_nv010 = _make_unit_vec(1010)
    vec_nv011 = _make_unit_vec(1111)
    assert _enroll_employee(client, hr_headers, mock_engine, "NV007", vec_nv007).status_code == 201
    assert _enroll_employee(client, hr_headers, mock_engine, "NV010", vec_nv010).status_code == 201
    assert _enroll_employee(client, hr_headers, mock_engine, "NV011", vec_nv011).status_code == 201

    device = AuthenticatedKioskDevice(
        kiosk_device_id="KIOSK-HQ-01",
        device_name="Cổng chính Tầng 1",
        location_name="Sảnh lễ tân HQ",
        branch_name="Trụ sở chính Hà Nội",
        device_status="active",
        is_active=True,
        session_id="KS-TEST",
    )

    conn = get_connection(db_file, readonly=False)
    try:
        # Use clean weekdays outside the Jun-Nov 2026 seed range
        workday = "2026-12-08"
        workday_late_first = "2026-12-07"
        workday_early_out = "2026-12-09"
        mock_engine.next_faces = [_obs_from_vec(vec_nv007)]

        # 21a. Out-of-window first scan at 15:00 -> STILL persists Check-in with warning + pending_review (NEVER blocks!)
        r_late_first = process_kiosk_scan(
            conn, device, _make_jpeg_data_url(), now_override=datetime.datetime(2026, 12, 7, 15, 0, 0)
        )
        assert r_late_first["status"] == "recognition_success"
        assert r_late_first["action"] == "check_in"
        assert r_late_first["attendance"]["check_in"] == f"{workday_late_first} 15:00:00"
        assert r_late_first["review_status"] == "pending_review"
        assert "OUTSIDE_CHECKIN_WINDOW" in r_late_first["warning_rule_codes"]

        # 18. Valid CHECK-IN at 08:25:10
        r_in = process_kiosk_scan(
            conn, device, _make_jpeg_data_url(), now_override=datetime.datetime(2026, 12, 8, 8, 25, 10)
        )
        assert r_in["status"] == "recognition_success"
        assert r_in["action"] == "check_in"
        assert r_in["attendance"]["source"] == "face_kiosk"
        assert r_in["attendance"]["check_in"] == f"{workday} 08:25:10"

        # 20. Duplicate CHECK-IN 3 minutes later -> anti-double-tap returns duplicate_checkin (NOT check-out!)
        r_dup_in = process_kiosk_scan(
            conn, device, _make_jpeg_data_url(), now_override=datetime.datetime(2026, 12, 8, 8, 28, 0)
        )
        assert r_dup_in["status"] == "attendance_already_completed"
        assert r_dup_in["failure_code"] == "duplicate_checkin"

        # 19. Valid CHECK-OUT at 17:35:00
        r_out = process_kiosk_scan(
            conn, device, _make_jpeg_data_url(), now_override=datetime.datetime(2026, 12, 8, 17, 35, 0)
        )
        assert r_out["status"] == "recognition_success"
        assert r_out["action"] == "check_out"
        assert r_out["attendance"]["check_out"] == f"{workday} 17:35:00"

        # 20b. Third scan after both check-in & check-out -> already_completed
        r_done = process_kiosk_scan(
            conn, device, _make_jpeg_data_url(), now_override=datetime.datetime(2026, 12, 8, 18, 0, 0)
        )
        assert r_done["status"] == "attendance_already_completed"
        assert r_done["failure_code"] == "already_completed"

        # 21b. Early CHECK-OUT at 10:30 (after 08:20 check-in, before 12:00) -> STILL persists Check-out with warning!
        r_e_in = process_kiosk_scan(
            conn, device, _make_jpeg_data_url(), now_override=datetime.datetime(2026, 12, 9, 8, 20, 0)
        )
        assert r_e_in["status"] == "recognition_success"
        r_early_out = process_kiosk_scan(
            conn, device, _make_jpeg_data_url(), now_override=datetime.datetime(2026, 12, 9, 10, 30, 0)
        )
        assert r_early_out["status"] == "recognition_success"
        assert r_early_out["action"] == "check_out"
        assert r_early_out["attendance"]["check_out"] == f"{workday_early_out} 10:30:00"
        assert r_early_out["review_status"] == "pending_review"
        assert "EARLY_CHECKOUT" in r_early_out["warning_rule_codes"]

        # 23. Approved leave day scan -> persists actual punch + warning for HR review (preserves leave_requests!)
        conn.execute(
            """
            INSERT INTO leave_requests (employee_id, leave_type, from_date, to_date, reason, status)
            VALUES ('NV010', 'annual', ?, ?, 'Nghỉ phép năm', 'approved')
            """,
            (workday, workday),
        )
        conn.commit()
        mock_engine.next_faces = [_obs_from_vec(vec_nv010)]
        r_leave = process_kiosk_scan(
            conn, device, _make_jpeg_data_url(), now_override=datetime.datetime(2026, 12, 8, 8, 30, 0)
        )
        assert r_leave["status"] == "recognition_success"
        assert r_leave["action"] == "check_in"
        assert r_leave["review_status"] == "pending_review"
        assert "ON_APPROVED_LEAVE_CONFLICT" in r_leave["warning_rule_codes"]
        # Leave request record itself remains untouched
        leave_cnt = conn.execute(
            "SELECT COUNT(*) FROM leave_requests WHERE employee_id = 'NV010' AND from_date = ? AND status = 'approved'",
            (workday,),
        ).fetchone()[0]
        assert leave_cnt == 1

        # 22. Inactive employee is blocked
        conn.execute("UPDATE employees SET employment_status = 'inactive' WHERE employee_id = 'NV011'")
        conn.commit()
        mock_engine.next_faces = [_obs_from_vec(vec_nv011)]
        r_inactive = process_kiosk_scan(
            conn, device, _make_jpeg_data_url(), now_override=datetime.datetime(2026, 12, 8, 8, 30, 0)
        )
        assert r_inactive["recognized"] is False  # Excluded at active-candidate query layer!
    finally:
        conn.close()

    # 24. HR Portal immediately sees synced face_kiosk attendance & face scan logs!
    att_res = client.get("/api/attendance?period=2026-12&source=face_kiosk", headers=hr_headers)
    assert att_res.status_code == 200
    items = att_res.json()["items"]
    assert any(r["employee_id"] == "NV007" and r["work_date"] == "2026-12-08" and r["source"] == "face_kiosk" for r in items)

    logs_res = client.get("/api/face/logs?device_id=KIOSK-HQ-01", headers=hr_headers)
    assert logs_res.status_code == 200
    log_items = logs_res.json()["items"]
    assert len(log_items) >= 5
    assert any(l["action"] == "check_in" and l["result"] == "success" for l in log_items)
    assert any(l["action"] == "check_out" and l["result"] == "success" for l in log_items)
    assert all(l["liveness_status"] == "not_checked" for l in log_items)

    # Admin device list reports enriched metadata cleanly
    devs = client.get("/api/kiosk/devices", headers=admin_headers)
    assert devs.status_code == 200
    assert any(d["kiosk_device_id"] == "KIOSK-HQ-01" for d in devs.json()["items"])


def test_kiosk_persistent_cookie_survives_browser_restart_and_blocks_revoked_or_unactivated(face_kiosk_env):
    """Verify persistent HttpOnly cookie attributes, browser restart refresh flow, and strict revocation/unactivated blocks."""
    client, db_file, mock_engine = face_kiosk_env
    admin_headers = _login(client, "admin@company.vn")

    # 1. Unactivated Kiosk MUST NOT be able to check status or record attendance
    fresh_client = TestClient(app)
    assert fresh_client.get("/api/kiosk/status").status_code == 401
    unauth_scan = fresh_client.post("/api/kiosk/scan", json={"image": _make_jpeg_data_url()})
    assert unauth_scan.status_code == 401

    # 2. Admin issues pairing code & activates Kiosk once
    pair = client.post("/api/kiosk/devices/KIOSK-HQ-01/pairing-code", headers=admin_headers)
    assert pair.status_code == 200
    code = pair.json()["pairing_code"]

    act = fresh_client.post(
        "/api/kiosk/activate",
        json={"kiosk_device_id": "KIOSK-HQ-01", "pairing_code": code},
    )
    assert act.status_code == 200

    # Verify BOTH cookies are persistent (Max-Age > 0) and HttpOnly (never readable by JS)
    set_cookies = act.headers.get_list("set-cookie")
    assert len(set_cookies) >= 2
    access_hdr = next(h for h in set_cookies if "kiosk_access_token=" in h)
    refresh_hdr = next(h for h in set_cookies if "kiosk_refresh_token=" in h)
    assert "HttpOnly" in access_hdr and "Max-Age=" in access_hdr and "Path=/api/kiosk" in access_hdr
    assert "HttpOnly" in refresh_hdr and "Max-Age=" in refresh_hdr and "Path=/api/kiosk" in refresh_hdr

    # 3. Simulate page refresh -> existing HttpOnly cookie authenticates immediately without re-pairing
    assert fresh_client.get("/api/kiosk/status").status_code == 200

    # 4. Simulate browser restart where access cookie expired while persistent refresh cookie remains
    refresh_cookie_val = fresh_client.cookies.get("kiosk_refresh_token")
    assert refresh_cookie_val
    restarted_client = TestClient(app)
    restarted_client.cookies.set("kiosk_refresh_token", refresh_cookie_val)
    assert restarted_client.get("/api/kiosk/status").status_code == 401
    ref = restarted_client.post("/api/kiosk/session/refresh")
    assert ref.status_code == 200
    assert restarted_client.get("/api/kiosk/status").status_code == 200

    # 5. Admin revokes Kiosk sessions from HR Portal -> Kiosk is immediately blocked from status & scanning
    rev = client.post("/api/kiosk/devices/KIOSK-HQ-01/revoke-sessions", headers=admin_headers)
    assert rev.status_code == 200
    assert restarted_client.get("/api/kiosk/status").status_code == 401
    assert restarted_client.post("/api/kiosk/session/refresh").status_code == 401
    assert restarted_client.post("/api/kiosk/scan", json={"image": _make_jpeg_data_url()}).status_code == 401

