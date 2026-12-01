"""Comprehensive Backend Test Suite: Attendance Evidence & Review – Phase 1.

Verifies all mandatory business, security, immutability, storage, workflow, and audit invariants:
 1. Normal weekday attendance works cleanly and does NOT store images by default (`special_cases`).
 2. Attendance with R1–R8 alert IS still recorded (non-blocking) AND triggers visual evidence capture.
 3. Sunday / rest-day attendance IS still recorded AND triggers evidence capture for unscheduled work.
 4. Image validation & EXIF sanitization: zero Base64 in DB, private storage only, zero raw paths in API.
 5. Storage upload failure NEVER rolls back or loses committed attendance (fault isolation).
 6. Authorized HR & own-department Manager can view evidence via short-lived signed URLs + audit logged.
 7. Strict employee data isolation (employee views own evidence; 403 on others; 403 for Technical Admin).
 8. Expired / tampered signed URLs return 403; retention purge deletes files & returns 410 Gone.
 9. 6-state anomaly review workflow (`PENDING_REVIEW`, `IN_REVIEW`, `WAITING_EMPLOYEE`, `RESOLVED_VALID`,
    `RESOLVED_INVALID`, `NEEDS_FOLLOW_UP`) + reviewer assignment + HR-only `internal_note` hidden from employees.
10. Original attendance records CANNOT be edited through HR/Admin API (`PATCH /api/attendance/{id}` -> 403 + audit).
11. Employee explanation workflow: HR requests (`WAITING_EMPLOYEE`), owner submits (`IN_REVIEW`), others blocked (403).
12. Append-only audit history (`GET /api/attendance-review/audit-history`) captures reviews, explanations & evidence views.
13. Full review + explanation + purge lifecycle leaves original `attendance` row bit-for-bit UNCHANGED.
"""

from __future__ import annotations

import base64
import datetime
import io
import time
from pathlib import Path
from typing import List

import numpy as np
from fastapi.testclient import TestClient
from PIL import Image
import pytest

from app.core.config import settings
from app.core.face_crypto import encrypt_embedding
from app.core.security import REVOKED_JTIS, get_db_dependency
from app.db.connection import get_connection
from app.db.seed import DEV_DEFAULT_PASSWORD, seed_database
from app.main import app
from app.services import attendance_evidence_service, face_service
from app.services.attendance_evidence_service import (
    _sign_local_media_token,
    validate_and_sanitize_evidence_image,
)
from app.services.face_attendance_service import process_kiosk_scan, reset_kiosk_cooldowns
from app.services.face_service import FaceObservation, InsightFaceEngine, normalize_embedding
from app.services.kiosk_auth_service import AuthenticatedKioskDevice


def _unit_vec(seed: int, dim: int = 512) -> np.ndarray:
    rng = np.random.default_rng(seed)
    v = rng.standard_normal(dim).astype(np.float32)
    return v / np.linalg.norm(v)


def _jpeg_data_url(color: tuple[int, int, int] = (120, 140, 165), with_exif: bool = False) -> str:
    img = Image.new("RGB", (320, 240), color=color)
    buf = io.BytesIO()
    if with_exif:
        exif = img.getexif()
        exif[0x010E] = "Sensitive Camera GPS EXIF Comment"
        img.save(buf, format="JPEG", quality=85, exif=exif.tobytes())
    else:
        img.save(buf, format="JPEG", quality=85)
    return f"data:image/jpeg;base64,{base64.b64encode(buf.getvalue()).decode('ascii')}"


def _obs(vec: np.ndarray) -> FaceObservation:
    return FaceObservation(
        bbox=[40, 40, 200, 200],
        detection_score=0.98,
        embedding=normalize_embedding(vec, 512),
        brightness=125.0,
        face_size=160,
        quality_ok=True,
        quality_message="Đạt kiểm tra chất lượng cơ bản.",
    )


class _DeterministicFaceEngine(InsightFaceEngine):
    def __init__(self) -> None:
        super().__init__()
        self.initialized = True
        self.model_checksum = "test-evidence-buffalo-l"
        self.next_faces: List[FaceObservation] = []

    @property
    def ready(self) -> bool:
        return True

    def initialize(self, force_reload: bool = False) -> bool:
        return True

    def detect_faces(self, image: np.ndarray) -> List[FaceObservation]:
        return list(self.next_faces)


def _enroll_direct(conn, employee_id: str, vec: np.ndarray) -> None:
    ct = encrypt_embedding(normalize_embedding(vec, 512), expected_dim=512)
    conn.execute(
        """
        INSERT OR REPLACE INTO face_profiles (
            employee_id, embedding_ciphertext, model_provider, model_name, model_version,
            model_checksum, embedding_dimension, preprocessing_version, threshold_version,
            consent_given, consent_at, consent_version, enrolled_by_user_id, sample_count, is_active
        ) VALUES (
            ?, ?, 'insightface', 'buffalo_l', 'v1', 'test-evidence-buffalo-l',
            512, 'v1', 'v1', 1, '2026-11-01 08:00:00', 'v1.0', 'USR002', 4, 1
        )
        """,
        (employee_id, ct),
    )
    conn.commit()


def _kiosk_device() -> AuthenticatedKioskDevice:
    return AuthenticatedKioskDevice(
        kiosk_device_id="KIOSK-HQ-01",
        device_name="Cổng chính Tầng 1",
        location_name="Sảnh lễ tân HQ",
        branch_name="Trụ sở chính Hà Nội",
        device_status="active",
        is_active=True,
        session_id="KS-EVIDENCE-TEST",
    )


@pytest.fixture()
def evidence_env(tmp_path: Path, monkeypatch):
    db_file = tmp_path / "evidence_review.db"
    store_dir = tmp_path / "private_evidence_store"
    store_dir.mkdir(parents=True, exist_ok=True)
    seed_database(db_path=db_file, reset=True)
    REVOKED_JTIS.clear()
    reset_kiosk_cooldowns()

    monkeypatch.setattr(settings, "evidence_local_store_dir", str(store_dir))

    orig_engine = face_service.get_face_engine()
    mock_engine = _DeterministicFaceEngine()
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
            yield client, db_file, store_dir, mock_engine
    finally:
        app.dependency_overrides.clear()
        face_service.set_face_engine(orig_engine)
        reset_kiosk_cooldowns()


def _login(client: TestClient, username: str) -> dict:
    r = client.post("/api/auth/login", json={"username": username, "password": DEV_DEFAULT_PASSWORD})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _scan_unscheduled_sunday(db_file: Path, mock_engine: _DeterministicFaceEngine, emp_id: str = "NV007") -> dict:
    vec = _unit_vec(2007 if emp_id == "NV007" else 2008)
    mock_engine.next_faces = [_obs(vec)]
    conn = get_connection(db_file, readonly=False)
    try:
        _enroll_direct(conn, emp_id, vec)
        # Sunday 2026-12-06 08:20:00 (unscheduled -> R7 + pending_review + evidence captured!)
        res = process_kiosk_scan(
            conn,
            _kiosk_device(),
            _jpeg_data_url(with_exif=True),
            now_override=datetime.datetime(2026, 12, 6, 8, 20, 0),
        )
        return res
    finally:
        conn.close()


# =============================================================================
# TEST 1: Normal weekday attendance does NOT store evidence by default
# =============================================================================

def test_01_normal_weekday_attendance_does_not_store_image_by_default(evidence_env):
    client, db_file, store_dir, mock_engine = evidence_env
    vec = _unit_vec(101)
    mock_engine.next_faces = [_obs(vec)]
    conn = get_connection(db_file, readonly=False)
    try:
        _enroll_direct(conn, "NV007", vec)
        # Monday 2026-12-07 08:15:00 -> clean on-time weekday check-in
        res = process_kiosk_scan(
            conn,
            _kiosk_device(),
            _jpeg_data_url(),
            now_override=datetime.datetime(2026, 12, 7, 8, 15, 0),
        )
        assert res["status"] == "recognition_success"
        assert res["recognized"] is True
        assert res["result"] == "success"
        att_id = res["attendance"]["id"]
        assert att_id is not None
        assert res["warning_rule_codes"] == []
        assert res["evidence"]["captured"] is False
        assert res["evidence"]["upload_status"] == "not_required"

        ev_count = conn.execute(
            "SELECT COUNT(*) AS cnt FROM attendance_evidence WHERE attendance_id = ?",
            (att_id,),
        ).fetchone()["cnt"]
        assert ev_count == 0
        assert list(store_dir.rglob("*.jpg")) == []

        # Test configurable `always` capture policy on checkout
        conn.execute("UPDATE system_settings SET setting_value = 'always' WHERE setting_key = 'evidence.capture_policy'")
        conn.commit()
        reset_kiosk_cooldowns()
        res_always = process_kiosk_scan(
            conn,
            _kiosk_device(),
            _jpeg_data_url(),
            now_override=datetime.datetime(2026, 12, 7, 17, 35, 0),
        )
        assert res_always["result"] == "success"
        assert res_always["action"] == "check_out"
        assert res_always["evidence"]["captured"] is True
        assert res_always["evidence"]["trigger_reason"] == "POLICY_ALWAYS"
    finally:
        conn.close()

    # Check list API reflects immutability and evidence indicator
    hr_hdr = _login(client, "hr@company.vn")
    r = client.get("/api/attendance?period=2026-12&search=NV007", headers=hr_hdr)
    assert r.status_code == 200
    items = r.json()["items"]
    assert len(items) >= 1
    assert items[0]["is_immutable"] is True
    assert items[0]["evidence_status"] == "available"


# =============================================================================
# TEST 2: Attendance with R1–R8 alert is still recorded & captures evidence
# =============================================================================

def test_02_r1_alert_records_attendance_non_blocking_and_captures_evidence(evidence_env):
    _, db_file, store_dir, mock_engine = evidence_env
    vec = _unit_vec(102)
    mock_engine.next_faces = [_obs(vec)]
    conn = get_connection(db_file, readonly=False)
    try:
        _enroll_direct(conn, "NV007", vec)
        # Seed 4 prior late days in 2026-12 so the 5th late punch triggers R1 (>= 5 late days/month)
        for day in ("2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04"):
            conn.execute(
                """
                INSERT INTO attendance (employee_id, work_date, check_in, check_out, status, source)
                VALUES ('NV007', ?, ?, ?, 'present', 'face_kiosk')
                """,
                (day, f"{day} 08:50:00", f"{day} 17:35:00"),
            )
        conn.commit()

        # 5th late weekday punch (Monday 2026-12-07 08:55:00)
        res = process_kiosk_scan(
            conn,
            _kiosk_device(),
            _jpeg_data_url(with_exif=True),
            now_override=datetime.datetime(2026, 12, 7, 8, 55, 0),
        )
        assert res["status"] == "recognition_success"
        assert res["result"] == "success"
        att_id = res["attendance"]["id"]
        assert att_id is not None
        assert "R1" in res["warning_rule_codes"]
        assert res["evidence"]["captured"] is True
        assert "R1" in res["evidence"]["trigger_reason"]

        att_row = conn.execute("SELECT * FROM attendance WHERE id = ?", (att_id,)).fetchone()
        assert att_row is not None
        assert att_row["check_in"] == "2026-12-07 08:55:00"

        ev_row = conn.execute(
            "SELECT * FROM attendance_evidence WHERE attendance_id = ?",
            (att_id,),
        ).fetchone()
        assert ev_row is not None
        assert ev_row["upload_status"] == "uploaded"
        assert ev_row["consent_verified"] in (1, True)
        assert ev_row["storage_object_path"] is not None
        assert (store_dir / ev_row["storage_object_path"]).exists()

        # Verify anomaly_review_states linked to attendance_id
        link_row = conn.execute(
            "SELECT attendance_id, workflow_status FROM anomaly_review_states WHERE attendance_id = ?",
            (att_id,),
        ).fetchone()
        assert link_row is not None
        assert link_row["workflow_status"] == "PENDING_REVIEW"
    finally:
        conn.close()


# =============================================================================
# TEST 3: Sunday / rest-day attendance IS recorded (both unscheduled & scheduled)
# =============================================================================

def test_03_sunday_rest_day_attendance_recorded_and_evidence_policy_applied(evidence_env):
    _, db_file, _, mock_engine = evidence_env

    # Case A: Unscheduled Sunday -> MUST record + pending_review + R7 + evidence captured
    res_unsched = _scan_unscheduled_sunday(db_file, mock_engine, emp_id="NV007")
    assert res_unsched["status"] == "recognition_success"
    assert res_unsched["result"] == "success"
    assert res_unsched["work_classification"] == "weekend_unscheduled"
    assert res_unsched["review_status"] == "pending_review"
    assert res_unsched["needs_hr_review"] is True
    assert "R7" in res_unsched["warning_rule_codes"]
    assert res_unsched["evidence"]["captured"] is True

    # Case B: Scheduled Sunday (approved overtime) -> MUST record cleanly, NO R7, NO unnecessary evidence
    vec2 = _unit_vec(303)
    mock_engine.next_faces = [_obs(vec2)]
    reset_kiosk_cooldowns()
    conn = get_connection(db_file, readonly=False)
    try:
        _enroll_direct(conn, "NV008", vec2)
        conn.execute(
            """
            INSERT INTO overtime_requests (employee_id, work_date, status, approved_by)
            VALUES ('NV008', '2026-12-06', 'approved', 'NV001')
            """
        )
        conn.commit()
        res_sched = process_kiosk_scan(
            conn,
            _kiosk_device(),
            _jpeg_data_url(),
            now_override=datetime.datetime(2026, 12, 6, 8, 25, 0),
        )
        assert res_sched["status"] == "recognition_success"
        assert res_sched["result"] == "success"
        assert res_sched["work_classification"] == "weekend_approved_schedule"
        assert "R7" not in res_sched["warning_rule_codes"]
        assert res_sched["evidence"]["captured"] is False
    finally:
        conn.close()


# =============================================================================
# TEST 4: Image validation, EXIF stripping, zero Base64 in DB, zero raw paths
# =============================================================================

def test_04_image_validation_exif_stripping_no_base64_and_no_raw_storage_path(evidence_env):
    client, db_file, store_dir, mock_engine = evidence_env

    # Invalid MIME / corrupt bytes rejected
    with pytest.raises(ValueError):
        validate_and_sanitize_evidence_image("data:image/svg+xml;base64,PHN2Zz48L3N2Zz4=", max_file_bytes=1024 * 1024)
    with pytest.raises(ValueError):
        validate_and_sanitize_evidence_image(b"not-a-valid-image", max_file_bytes=1024 * 1024)

    # EXIF stripped during sanitization
    exif_b64 = _jpeg_data_url(with_exif=True)
    clean_bytes, mime, checksum = validate_and_sanitize_evidence_image(exif_b64, max_file_bytes=1024 * 1024)
    assert mime == "image/jpeg"
    assert len(checksum) == 64
    assert b"Sensitive Camera GPS EXIF Comment" not in clean_bytes

    # Capture via kiosk & verify DB + API never expose raw storage path or base64
    res = _scan_unscheduled_sunday(db_file, mock_engine)
    att_id = res["attendance"]["id"]
    conn = get_connection(db_file, readonly=True)
    try:
        ev = dict(conn.execute("SELECT * FROM attendance_evidence WHERE attendance_id = ?", (att_id,)).fetchone())
        assert "base64" not in str(ev).lower()
        assert (store_dir / ev["storage_object_path"]).exists()
        raw_path = ev["storage_object_path"]
    finally:
        conn.close()

    hr_hdr = _login(client, "hr@company.vn")
    api_resp = client.get(f"/api/attendance/{att_id}/evidence", headers=hr_hdr)
    assert api_resp.status_code == 200
    body = api_resp.json()
    assert len(body["evidence"]) == 1
    ev_item = body["evidence"][0]
    assert "storage_object_path" not in ev_item
    assert "storage_bucket" not in ev_item
    assert raw_path not in api_resp.text


# =============================================================================
# TEST 5: Storage failure NEVER rolls back committed attendance
# =============================================================================

def test_05_storage_upload_failure_never_loses_committed_attendance(evidence_env, monkeypatch):
    client, db_file, _, mock_engine = evidence_env

    def _fail_upload(*args, **kwargs):
        raise RuntimeError("Simulated Supabase Storage 503 outage")

    monkeypatch.setattr(attendance_evidence_service, "_upload_object_bytes", _fail_upload)
    res = _scan_unscheduled_sunday(db_file, mock_engine)

    # Attendance MUST STILL BE PERSISTED despite storage outage!
    assert res["status"] == "recognition_success"
    assert res["result"] == "success"
    att_id = res["attendance"]["id"]
    assert att_id is not None
    assert "R7" in res["warning_rule_codes"]
    assert res["evidence"]["captured"] is False
    assert res["evidence"]["upload_status"] == "failed"

    conn = get_connection(db_file, readonly=True)
    try:
        att = conn.execute("SELECT id, employee_id, status FROM attendance WHERE id = ?", (att_id,)).fetchone()
        assert att is not None
        assert att["employee_id"] == "NV007"
        ev = conn.execute(
            "SELECT upload_status, storage_object_path, upload_error FROM attendance_evidence WHERE attendance_id = ?",
            (att_id,),
        ).fetchone()
        assert ev["upload_status"] == "failed"
        assert ev["storage_object_path"] is None
        assert "503" in ev["upload_error"]
    finally:
        conn.close()

    hr_hdr = _login(client, "hr@company.vn")
    listing = client.get("/api/attendance?period=2026-12&search=NV007", headers=hr_hdr).json()["items"]
    row = next(it for it in listing if it["id"] == att_id)
    assert row["evidence_status"] == "failed"


# =============================================================================
# TEST 6 & 7: RBAC, Signed URLs, Employee Data Isolation & Admin Boundary
# =============================================================================

def test_06_and_07_authorized_viewing_isolation_and_audit_logging(evidence_env):
    client, db_file, _, mock_engine = evidence_env
    res = _scan_unscheduled_sunday(db_file, mock_engine, emp_id="NV007")
    att_id = res["attendance"]["id"]
    ev_id = res["evidence"]["evidence_id"]

    conn = get_connection(db_file, readonly=True)
    anom_id = conn.execute(
        "SELECT anomaly_id FROM anomalies WHERE employee_id = 'NV007' AND period = '2026-12' ORDER BY anomaly_id DESC LIMIT 1"
    ).fetchone()["anomaly_id"]
    conn.close()

    hr_hdr = _login(client, "hr@company.vn")
    mgr_sales_hdr = _login(client, "manager.sales@company.vn")
    mgr_tech_hdr = _login(client, "manager.tech@company.vn")
    nv007_hdr = _login(client, "nv007@company.vn")
    nv008_hdr = _login(client, "nv008@company.vn")
    admin_hdr = _login(client, "admin@company.vn")

    # HR can view attendance evidence & anomaly evidence + fetch signed media bytes
    r_hr = client.get(f"/api/attendance/{att_id}/evidence", headers=hr_hdr)
    assert r_hr.status_code == 200
    signed_url = r_hr.json()["evidence"][0]["signed_url"]
    assert signed_url and signed_url.startswith("/api/attendance-evidence/media/")
    media_resp = client.get(signed_url)
    assert media_resp.status_code == 200
    assert media_resp.headers["content-type"] == "image/jpeg"
    assert "no-store" in media_resp.headers["cache-control"]
    assert media_resp.content[:2] == b"\xff\xd8"  # Valid JPEG magic header

    # Sales Manager (same department as NV007) -> 200 OK
    assert client.get(f"/api/attendance/{att_id}/evidence", headers=mgr_sales_hdr).status_code == 200
    assert client.get(f"/api/anomalies/{anom_id}/evidence", headers=mgr_sales_hdr).status_code == 200

    # Owner Employee (NV007) -> 200 OK for OWN attendance & OWN anomaly evidence
    r_own = client.get(f"/api/attendance/{att_id}/evidence", headers=nv007_hdr)
    assert r_own.status_code == 200
    assert r_own.json()["evidence"][0]["signed_url"] is not None
    assert client.get(f"/api/anomalies/{anom_id}/evidence", headers=nv007_hdr).status_code == 200

    # STRICT ISOLATION: Other employee (NV008) MUST get 403 on NV007's attendance, signed URL, and anomaly evidence!
    assert client.get(f"/api/attendance/{att_id}/evidence", headers=nv008_hdr).status_code == 403
    assert client.get(f"/api/attendance-evidence/{ev_id}/signed-url", headers=nv008_hdr).status_code == 403
    assert client.get(f"/api/anomalies/{anom_id}/evidence", headers=nv008_hdr).status_code == 403

    # Tech Manager (other department) -> 403 Forbidden
    assert client.get(f"/api/attendance/{att_id}/evidence", headers=mgr_tech_hdr).status_code == 403
    assert client.get(f"/api/anomalies/{anom_id}/evidence", headers=mgr_tech_hdr).status_code == 403

    # Technical Admin -> 403 Forbidden on HR business attendance evidence
    assert client.get(f"/api/attendance/{att_id}/evidence", headers=admin_hdr).status_code == 403

    # Verify evidence views were logged in append-only audit table
    conn = get_connection(db_file, readonly=True)
    viewed_count = conn.execute(
        "SELECT COUNT(*) AS cnt FROM attendance_review_audit_logs WHERE action = 'evidence_viewed' AND evidence_id = ?",
        (ev_id,),
    ).fetchone()["cnt"]
    conn.close()
    assert viewed_count >= 3


# =============================================================================
# TEST 8: Expired / Tampered Signed URL -> 403 & Retention Purge -> 410 Gone
# =============================================================================

def test_08_expired_signed_url_and_retention_purge(evidence_env):
    client, db_file, store_dir, mock_engine = evidence_env
    res = _scan_unscheduled_sunday(db_file, mock_engine)
    ev_id = res["evidence"]["evidence_id"]
    att_id = res["attendance"]["id"]

    # Expired token -> 403
    expired_token = _sign_local_media_token(ev_id, int(time.time()) - 10)
    assert client.get(f"/api/attendance-evidence/media/{expired_token}").status_code == 403

    # Tampered token -> 403
    assert client.get("/api/attendance-evidence/media/dGFtcGVyZWQtdG9rZW4=").status_code == 403

    # Re-issue signed URL works before retention expiry
    hr_hdr = _login(client, "hr@company.vn")
    fresh = client.get(f"/api/attendance-evidence/{ev_id}/signed-url?ttl_seconds=60", headers=hr_hdr)
    assert fresh.status_code == 200
    fresh_url = fresh.json()["signed_url"]
    assert client.get(fresh_url).status_code == 200

    # Simulate past retention expiry & run purge endpoint
    conn = get_connection(db_file, readonly=False)
    old_path = conn.execute("SELECT storage_object_path FROM attendance_evidence WHERE evidence_id = ?", (ev_id,)).fetchone()["storage_object_path"]
    assert (store_dir / old_path).exists()
    conn.execute("UPDATE attendance_evidence SET expires_at = '2020-01-01 00:00:00' WHERE evidence_id = ?", (ev_id,))
    conn.commit()
    conn.close()

    # Employee cannot trigger retention purge
    nv007_hdr = _login(client, "nv007@company.vn")
    assert client.post("/api/attendance-evidence/retention/purge", headers=nv007_hdr).status_code == 403

    # HR purges expired files
    purge = client.post("/api/attendance-evidence/retention/purge", headers=hr_hdr)
    assert purge.status_code == 200
    assert purge.json()["purged_count"] == 1
    assert ev_id in purge.json()["purged_evidence_ids"]
    assert not (store_dir / old_path).exists()

    # Previously issued URL and new signed-url requests now return 410 Gone
    assert client.get(fresh_url).status_code == 410
    assert client.get(f"/api/attendance-evidence/{ev_id}/signed-url", headers=hr_hdr).status_code == 410

    # Attendance listing shows `expired` status
    listing = client.get("/api/attendance?period=2026-12&search=NV007", headers=hr_hdr).json()["items"]
    row = next(it for it in listing if it["id"] == att_id)
    assert row["evidence_status"] == "expired"


# =============================================================================
# TEST 9, 10, 11, 12, 13: Full 6-State Review, Immutability, Explanation, Audit
# =============================================================================

def test_09_to_13_review_workflow_immutability_explanation_and_audit(evidence_env):
    client, db_file, _, mock_engine = evidence_env
    res = _scan_unscheduled_sunday(db_file, mock_engine, emp_id="NV007")
    att_id = res["attendance"]["id"]

    # Snapshot original attendance row bit-for-bit BEFORE any review activity
    conn = get_connection(db_file, readonly=True)
    orig_att = dict(conn.execute("SELECT * FROM attendance WHERE id = ?", (att_id,)).fetchone())
    anom_id = conn.execute(
        "SELECT anomaly_id FROM anomalies WHERE employee_id = 'NV007' AND period = '2026-12' ORDER BY anomaly_id DESC LIMIT 1"
    ).fetchone()["anomaly_id"]
    conn.close()

    hr_hdr = _login(client, "hr@company.vn")
    mgr_sales_hdr = _login(client, "manager.sales@company.vn")
    nv007_hdr = _login(client, "nv007@company.vn")
    nv008_hdr = _login(client, "nv008@company.vn")
    admin_hdr = _login(client, "admin@company.vn")

    # TEST 10: Original attendance records CANNOT be edited by HR, Manager, Admin, or Employee
    for actor_hdr in (hr_hdr, mgr_sales_hdr, admin_hdr, nv007_hdr):
        edit_resp = client.patch(
            f"/api/attendance/{att_id}",
            headers=actor_hdr,
            json={"check_in": "2026-12-06 08:00:00", "reason": "Thử sửa giờ gốc"},
        )
        assert edit_resp.status_code == 403

    # TEST 9: Reviewers list & 6-state transitions + HR-only internal_note
    rev_list = client.get("/api/attendance-review/reviewers", headers=hr_hdr)
    assert rev_list.status_code == 200
    assert any(r["role"] == "hr" for r in rev_list.json()["items"])

    # Move PENDING_REVIEW -> IN_REVIEW with internal_note & assignee
    r_in = client.post(
        f"/api/anomalies/{anom_id}/review",
        headers=hr_hdr,
        json={
            "workflow_status": "IN_REVIEW",
            "assigned_reviewer_user_id": "USR002",
            "conclusion_reason": "Đang đối chiếu lịch trực Chủ Nhật với phòng Kinh doanh.",
            "internal_note": "Ghi chú nội bộ HR: kiểm tra camera cổng chính và email phân công.",
        },
    )
    assert r_in.status_code == 200, r_in.text
    assert r_in.json()["anomaly"]["workflow_status"] == "IN_REVIEW"
    assert r_in.json()["anomaly"]["review_status"] == "open"
    assert "nội bộ HR" in r_in.json()["anomaly"]["internal_note"]

    # STRICT SECURITY: Employee sees anomaly, MUST NOT see HR internal_note!
    emp_anoms = client.get("/api/anomalies?period=2026-12", headers=nv007_hdr).json()["items"]
    emp_item = next(a for a in emp_anoms if a["anomaly_id"] == anom_id)
    assert emp_item["workflow_status"] == "IN_REVIEW"
    assert emp_item["internal_note"] is None

    # TEST 11: HR requests explanation -> WAITING_EMPLOYEE -> Employee submits -> IN_REVIEW
    r_req = client.post(
        f"/api/anomalies/{anom_id}/request-explanation",
        headers=hr_hdr,
        json={"request_note": "Vui lòng nêu rõ lý do đi làm ngày Chủ Nhật 06/12."},
    )
    assert r_req.status_code == 200
    assert r_req.json()["workflow_status"] == "WAITING_EMPLOYEE"

    # Other employee (NV008) CANNOT submit explanation for NV007 -> 403
    assert (
        client.post(
            f"/api/anomalies/{anom_id}/explanation",
            headers=nv008_hdr,
            json={"explanation": "Giả mạo giải trình hộ người khác"},
        ).status_code
        == 403
    )

    # NV007 submits own explanation -> transitions back to IN_REVIEW
    r_sub = client.post(
        f"/api/anomalies/{anom_id}/explanation",
        headers=nv007_hdr,
        json={"explanation": "Em đến công ty hỗ trợ bàn giao hồ sơ khách hàng gấp theo yêu cầu Trưởng phòng."},
    )
    assert r_sub.status_code == 200
    assert r_sub.json()["workflow_status"] == "IN_REVIEW"

    # Transition through NEEDS_FOLLOW_UP -> RESOLVED_INVALID -> RESOLVED_VALID
    for wf, expected_legacy in (
        ("NEEDS_FOLLOW_UP", "open"),
        ("RESOLVED_INVALID", "confirmed"),
        ("RESOLVED_VALID", "dismissed"),
    ):
        u = client.post(
            f"/api/anomalies/{anom_id}/review",
            headers=hr_hdr,
            json={
                "workflow_status": wf,
                "conclusion_reason": f"Cập nhật kết luận sang {wf}",
            },
        )
        assert u.status_code == 200, u.text
        assert u.json()["anomaly"]["workflow_status"] == wf
        assert u.json()["anomaly"]["review_status"] == expected_legacy

    # Filter by workflow_status works
    filtered = client.get("/api/anomalies?period=2026-12&workflow_status=RESOLVED_VALID", headers=hr_hdr).json()["items"]
    assert any(a["anomaly_id"] == anom_id for a in filtered)

    # Once resolved, employee cannot submit new explanation -> 409 Conflict
    assert (
        client.post(
            f"/api/anomalies/{anom_id}/explanation",
            headers=nv007_hdr,
            json={"explanation": "Thử gửi thêm sau khi đã đóng"},
        ).status_code
        == 409
    )

    # TEST 12: Audit history records all actions & enforces RBAC
    assert client.get("/api/attendance-review/audit-history", headers=nv007_hdr).status_code == 403
    audit_all = client.get("/api/attendance-review/audit-history", headers=hr_hdr)
    assert audit_all.status_code == 200
    actions = {it["action"] for it in audit_all.json()["items"]}
    assert "attendance_edit_blocked" in actions
    assert "review_status_updated" in actions
    assert "explanation_requested" in actions
    assert "explanation_submitted" in actions

    # Manager sees own department audit logs
    mgr_audit = client.get("/api/attendance-review/audit-history", headers=mgr_sales_hdr)
    assert mgr_audit.status_code == 200
    assert mgr_audit.json()["total"] >= 1

    # TEST 13: Original attendance record is 100% BIT-FOR-BIT UNCHANGED after full workflow!
    conn = get_connection(db_file, readonly=True)
    after_att = dict(conn.execute("SELECT * FROM attendance WHERE id = ?", (att_id,)).fetchone())
    conn.close()
    assert after_att == orig_att


def test_14_attendance_period_filter_strict_empty_populated_and_historical(evidence_env):
    """Backend `/api/attendance?period=YYYY-MM` returns empty for unpopulated months (never falls back)."""
    client, db_file, _, _ = evidence_env
    hr_hdr = _login(client, "hr@company.vn")

    # Seed DB already has Nov 2026 rows while Dec 2026 is completely empty
    conn = get_connection(db_file, readonly=False)
    try:
        conn.execute(
            """
            INSERT OR IGNORE INTO attendance (employee_id, work_date, check_in, check_out, status, source)
            VALUES ('NV007', '2026-11-30', '2026-11-30 08:20:00', '2026-11-30 17:30:00', 'present', 'face_kiosk')
            """
        )
        conn.commit()
    finally:
        conn.close()

    # Dec 2026 has 0 rows -> MUST return empty, NEVER leak Nov 2026 rows
    dec_empty = client.get("/api/attendance?period=2026-12", headers=hr_hdr)
    assert dec_empty.status_code == 200
    assert dec_empty.json()["total"] == 0
    assert dec_empty.json()["items"] == []

    # Invalid month (13) rejected cleanly (422)
    assert client.get("/api/attendance?period=2026-13", headers=hr_hdr).status_code == 422

    # Historical Nov 2026 returns exact Nov record
    nov_res = client.get("/api/attendance?period=2026-11&search=NV007", headers=hr_hdr)
    assert nov_res.status_code == 200
    assert any(it["work_date"] == "2026-11-30" for it in nov_res.json()["items"])

    # Insert Dec 2026 row -> Dec query now returns exact Dec record without mixing Nov
    conn = get_connection(db_file, readonly=False)
    try:
        conn.execute(
            """
            INSERT INTO attendance (employee_id, work_date, check_in, check_out, status, source)
            VALUES ('NV007', '2026-12-01', '2026-12-01 08:15:00', NULL, 'present', 'face_kiosk')
            """
        )
        conn.commit()
    finally:
        conn.close()

    dec_pop = client.get("/api/attendance?period=2026-12&search=NV007", headers=hr_hdr)
    assert dec_pop.status_code == 200
    assert dec_pop.json()["total"] == 1
    assert dec_pop.json()["items"][0]["work_date"] == "2026-12-01"

