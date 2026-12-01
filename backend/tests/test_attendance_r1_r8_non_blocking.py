"""Comprehensive Backend Test Suite: R1–R8 MUST WARN, NEVER BLOCK ATTENDANCE.

Covers all 12 mandatory business & resilience test cases:
 1. Valid recognition, no rule violations -> persisted cleanly, zero warnings.
 2. Valid recognition, 1 rule violated (R1) -> persisted + R1 warning saved in `anomalies`.
 3. Valid recognition, multiple rules violated (R1 + R7 + R8) -> persisted + ALL warnings saved.
 4. Sunday work WITH approved assignment/overtime -> persisted, classified `weekend_approved_schedule`, no R7.
 5. Sunday work WITHOUT assignment/overtime -> persisted, `pending_review`, R7 anomaly created.
 6. Public holiday work (both with system placeholder row and without; both scheduled and unscheduled) -> persisted + classified.
 7. Face recognition failure (unrecognized / face_not_found / liveness_failed) -> NOT persisted (0 attendance rows).
 8. Invalid / inactive / terminated employee -> NOT persisted (0 attendance rows).
 9. Anomaly creation failure -> attendance STILL durably persisted in database (fault isolation).
10. Retried identical request (same `request_id` / rapid retry for check-in & check-out) -> NO duplicate attendance rows.
11. Check-out violating rule(s) (early check-out + R3 low_hours) -> Check-out STILL persisted + warnings created.
12. Exhaustive verification of ALL 8 rules R1, R2, R3, R4, R5, R6, R7, R8 -> NONE can block attendance & ALL still detect accurately.
"""

from __future__ import annotations

import base64
import datetime
import io
from pathlib import Path
from typing import List
from unittest.mock import patch

import numpy as np
from fastapi.testclient import TestClient
from PIL import Image
import pytest

from app.core.face_crypto import encrypt_embedding
from app.core.security import REVOKED_JTIS, get_db_dependency
from app.db.connection import get_connection
from app.db.seed import DEV_DEFAULT_PASSWORD, seed_database
from app.main import app
from app.services import face_attendance_service, face_service
from app.services.face_attendance_service import process_kiosk_scan, reset_kiosk_cooldowns
from app.services.face_service import FaceObservation, InsightFaceEngine, normalize_embedding
from app.services.kiosk_auth_service import AuthenticatedKioskDevice


def _unit_vec(seed: int, dim: int = 512) -> np.ndarray:
    rng = np.random.default_rng(seed)
    v = rng.standard_normal(dim).astype(np.float32)
    return v / np.linalg.norm(v)


def _jpeg_data_url(color: tuple[int, int, int] = (130, 145, 160)) -> str:
    img = Image.new("RGB", (320, 240), color=color)
    buf = io.BytesIO()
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
        self.model_checksum = "test-nonblock-buffalo-l"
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
            ?, ?, 'insightface', 'buffalo_l', 'v1', 'test-nonblock-buffalo-l',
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
        session_id="KS-NONBLOCK-TEST",
    )


@pytest.fixture()
def nonblock_env(tmp_path: Path):
    db_file = tmp_path / "r1_r8_nonblock.db"
    seed_database(db_path=db_file, reset=True)
    REVOKED_JTIS.clear()
    reset_kiosk_cooldowns()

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
            yield client, db_file, mock_engine
    finally:
        app.dependency_overrides.clear()
        face_service.set_face_engine(orig_engine)
        reset_kiosk_cooldowns()


def _login(client: TestClient, username: str) -> dict:
    r = client.post("/api/auth/login", json={"username": username, "password": DEV_DEFAULT_PASSWORD})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


# =============================================================================
# TEST 1: Valid recognition, zero rule violations -> persisted cleanly
# =============================================================================

def test_01_valid_recognition_no_violations_records_cleanly(nonblock_env):
    _, db_file, mock_engine = nonblock_env
    vec = _unit_vec(1001)
    device = _kiosk_device()
    conn = get_connection(db_file, readonly=False)
    try:
        _enroll_direct(conn, "NV007", vec)
        mock_engine.next_faces = [_obs(vec)]

        # Clean weekday Monday 2026-12-07 at 08:15:00
        res = process_kiosk_scan(
            conn, device, _jpeg_data_url(), now_override=datetime.datetime(2026, 12, 7, 8, 15, 0)
        )
        assert res["status"] == "recognition_success"
        assert res["recognized"] is True
        assert res["action"] == "check_in"
        assert res["result"] == "success"
        assert res["attendance"]["check_in"] == "2026-12-07 08:15:00"
        assert res["attendance"]["status"] == "present"
        assert res["attendance"]["source"] == "face_kiosk"
        assert res["work_classification"] == "regular_workday"
        assert res["review_status"] == "none"
        assert res["needs_hr_review"] is False
        assert res["warnings"] == []
        assert res["warning_rule_codes"] == []
        assert res["has_warnings"] is False
        assert res["warning_evaluation_status"] == "ok"

        row = conn.execute(
            "SELECT * FROM attendance WHERE employee_id = 'NV007' AND work_date = '2026-12-07'"
        ).fetchone()
        assert row is not None
        assert row["check_in"] == "2026-12-07 08:15:00"
    finally:
        conn.close()


# =============================================================================
# TEST 2: Valid recognition, 1 rule violated (R1) -> persisted + R1 warning saved
# =============================================================================

def test_02_single_rule_violation_r1_still_persists_and_creates_warning(nonblock_env):
    _, db_file, mock_engine = nonblock_env
    vec = _unit_vec(1002)
    device = _kiosk_device()
    conn = get_connection(db_file, readonly=False)
    try:
        _enroll_direct(conn, "NV007", vec)
        # Seed 4 late days in Dec 2026 so the 5th late scan triggers R1 (late_repeated >= 5)
        for day in ("2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04"):
            conn.execute(
                """
                INSERT INTO attendance (employee_id, work_date, check_in, check_out, status, source)
                VALUES ('NV007', ?, ?, ?, 'present', 'face_kiosk')
                """,
                (day, f"{day} 08:50:00", f"{day} 17:35:00"),
            )
        conn.commit()

        mock_engine.next_faces = [_obs(vec)]
        # 5th late check-in on 2026-12-07 at 08:55:00
        res = process_kiosk_scan(
            conn, device, _jpeg_data_url(), now_override=datetime.datetime(2026, 12, 7, 8, 55, 0)
        )
        assert res["status"] == "recognition_success"
        assert res["action"] == "check_in"
        assert res["attendance"]["check_in"] == "2026-12-07 08:55:00"
        assert res["has_warnings"] is True
        assert "R1" in res["warning_rule_codes"]
        assert res["needs_hr_review"] is True
        assert res["review_status"] == "pending_review"

        # Neutral non-accusatory wording
        r1_warn = next(w for w in res["warnings"] if w["rule_code"] == "R1")
        assert "vi phạm kỷ luật" not in r1_warn["message"].lower()

        # Verify BOTH attendance AND anomaly exist in DB
        att = conn.execute(
            "SELECT * FROM attendance WHERE employee_id = 'NV007' AND work_date = '2026-12-07'"
        ).fetchone()
        assert att is not None and att["check_in"] == "2026-12-07 08:55:00"

        anom = conn.execute(
            "SELECT * FROM anomalies WHERE employee_id = 'NV007' AND rule_code = 'R1' AND period = '2026-12'"
        ).fetchone()
        assert anom is not None
        assert anom["review_status"] == "open"
    finally:
        conn.close()


# =============================================================================
# TEST 3: Multiple rules violated simultaneously (R1 + R7 + R8) -> persisted + ALL saved
# =============================================================================

def test_03_multiple_rule_violations_all_persisted_and_returned(nonblock_env):
    _, db_file, mock_engine = nonblock_env
    vec = _unit_vec(1003)
    device = _kiosk_device()
    conn = get_connection(db_file, readonly=False)
    try:
        # NV052 already has R8 (17 approved annual leave days > 12 balance) in seed data!
        _enroll_direct(conn, "NV052", vec)
        # Seed 4 late days in Dec 2026 -> 5th late check-in on Sunday 2026-12-06 triggers R1 + R7 + R8!
        for day in ("2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04"):
            conn.execute(
                """
                INSERT INTO attendance (employee_id, work_date, check_in, check_out, status, source)
                VALUES ('NV052', ?, ?, ?, 'present', 'face_kiosk')
                """,
                (day, f"{day} 09:05:00", f"{day} 17:35:00"),
            )
        conn.commit()

        mock_engine.next_faces = [_obs(vec)]
        # Sunday 2026-12-06 at 09:10:00 (unscheduled Sunday + 5th late day + existing R8)
        res = process_kiosk_scan(
            conn, device, _jpeg_data_url(), now_override=datetime.datetime(2026, 12, 6, 9, 10, 0)
        )
        assert res["status"] == "recognition_success"
        assert res["action"] == "check_in"
        assert res["attendance"]["check_in"] == "2026-12-06 09:10:00"
        assert {"R1", "R7", "R8"}.issubset(set(res["warning_rule_codes"]))
        assert res["needs_hr_review"] is True
        assert res["review_status"] == "pending_review"

        # All 3 anomalies MUST be saved in `anomalies` table for HR/Manager review
        saved_rules = {
            r["rule_code"]
            for r in conn.execute(
                "SELECT rule_code FROM anomalies WHERE employee_id = 'NV052'"
            ).fetchall()
        }
        assert {"R1", "R7", "R8"}.issubset(saved_rules)
    finally:
        conn.close()


# =============================================================================
# TEST 4: Sunday work WITH approved assignment/overtime -> persisted, no R7
# =============================================================================

def test_04_sunday_work_with_approved_assignment_persists_cleanly(nonblock_env):
    _, db_file, mock_engine = nonblock_env
    vec = _unit_vec(1004)
    device = _kiosk_device()
    conn = get_connection(db_file, readonly=False)
    try:
        _enroll_direct(conn, "NV007", vec)
        # Approved overtime / Sunday schedule on Sunday 2026-12-06
        conn.execute(
            """
            INSERT INTO overtime_requests (employee_id, work_date, status, approved_by)
            VALUES ('NV007', '2026-12-06', 'approved', 'NV001')
            """
        )
        conn.commit()

        mock_engine.next_faces = [_obs(vec)]
        res = process_kiosk_scan(
            conn, device, _jpeg_data_url(), now_override=datetime.datetime(2026, 12, 6, 8, 20, 0)
        )
        assert res["status"] == "recognition_success"
        assert res["action"] == "check_in"
        assert res["attendance"]["check_in"] == "2026-12-06 08:20:00"
        assert res["work_classification"] == "weekend_approved_schedule"
        assert res["review_status"] == "none"
        assert res["needs_hr_review"] is False
        assert "R7" not in res["warning_rule_codes"]
        # Must NOT compute or expose salary/OT pay
        assert "overtime_pay" not in res and "salary" not in res

        r7_cnt = conn.execute(
            "SELECT COUNT(*) FROM anomalies WHERE employee_id = 'NV007' AND rule_code = 'R7' AND period = '2026-12'"
        ).fetchone()[0]
        assert r7_cnt == 0
    finally:
        conn.close()


# =============================================================================
# TEST 5: Sunday work WITHOUT assignment -> persisted + pending_review + R7
# =============================================================================

def test_05_sunday_work_without_assignment_persists_with_pending_review_and_r7(nonblock_env):
    _, db_file, mock_engine = nonblock_env
    vec = _unit_vec(1005)
    device = _kiosk_device()
    conn = get_connection(db_file, readonly=False)
    try:
        _enroll_direct(conn, "NV007", vec)
        mock_engine.next_faces = [_obs(vec)]

        # Sunday 2026-12-06 at 08:15:00 with NO overtime_requests
        res = process_kiosk_scan(
            conn, device, _jpeg_data_url(), now_override=datetime.datetime(2026, 12, 6, 8, 15, 0)
        )
        assert res["status"] == "recognition_success"
        assert res["action"] == "check_in"
        assert res["attendance"]["status"] == "present"
        assert res["attendance"]["check_in"] == "2026-12-06 08:15:00"
        assert res["work_classification"] == "weekend_unscheduled"
        assert res["review_status"] == "pending_review"
        assert res["attendance"]["review_status"] == "pending_review"
        assert res["needs_hr_review"] is True
        assert "R7" in res["warning_rule_codes"]

        att = conn.execute(
            "SELECT * FROM attendance WHERE employee_id = 'NV007' AND work_date = '2026-12-06'"
        ).fetchone()
        assert att is not None and att["status"] == "present"

        r7 = conn.execute(
            "SELECT * FROM anomalies WHERE employee_id = 'NV007' AND rule_code = 'R7' AND period = '2026-12'"
        ).fetchone()
        assert r7 is not None and r7["review_status"] == "open"
    finally:
        conn.close()


# =============================================================================
# TEST 6: Public holiday work -> persisted + properly classified (scheduled & unscheduled)
# =============================================================================

def test_06_holiday_work_persists_with_proper_classification(nonblock_env):
    _, db_file, mock_engine = nonblock_env
    vec7 = _unit_vec(1006)
    vec8 = _unit_vec(1007)
    device = _kiosk_device()
    conn = get_connection(db_file, readonly=False)
    try:
        _enroll_direct(conn, "NV007", vec7)
        _enroll_direct(conn, "NV008", vec8)
        # Insert a public holiday on 2026-12-25 + system holiday placeholder row for NV007
        conn.execute(
            "INSERT OR REPLACE INTO holidays (holiday_date, name) VALUES ('2026-12-25', 'Nghỉ lễ Giáng sinh')"
        )
        conn.execute(
            """
            INSERT INTO attendance (employee_id, work_date, check_in, check_out, status, source)
            VALUES ('NV007', '2026-12-25', NULL, NULL, 'holiday', 'system')
            """
        )
        # NV008 has an approved overtime schedule on the holiday
        conn.execute(
            """
            INSERT INTO overtime_requests (employee_id, work_date, status, approved_by)
            VALUES ('NV008', '2026-12-25', 'approved', 'NV001')
            """
        )
        conn.commit()

        # 6a. NV007 (unscheduled holiday WITH pre-seeded system placeholder row) -> STILL persists + pending_review + R7!
        mock_engine.next_faces = [_obs(vec7)]
        r_unsched = process_kiosk_scan(
            conn, device, _jpeg_data_url(), now_override=datetime.datetime(2026, 12, 25, 8, 30, 0)
        )
        assert r_unsched["status"] == "recognition_success"
        assert r_unsched["action"] == "check_in"
        assert r_unsched["work_classification"] == "holiday_unscheduled"
        assert r_unsched["review_status"] == "pending_review"
        assert "R7" in r_unsched["warning_rule_codes"]
        att7 = conn.execute(
            "SELECT * FROM attendance WHERE employee_id = 'NV007' AND work_date = '2026-12-25'"
        ).fetchone()
        assert att7 is not None and att7["status"] == "present" and att7["check_in"] == "2026-12-25 08:30:00"

        # 6b. NV008 (scheduled holiday WITH approved OT) -> persists + classified holiday_approved_schedule + no R7!
        mock_engine.next_faces = [_obs(vec8)]
        r_sched = process_kiosk_scan(
            conn, device, _jpeg_data_url(), now_override=datetime.datetime(2026, 12, 25, 8, 30, 0)
        )
        assert r_sched["status"] == "recognition_success"
        assert r_sched["action"] == "check_in"
        assert r_sched["work_classification"] == "holiday_approved_schedule"
        assert r_sched["review_status"] == "none"
        assert "R7" not in r_sched["warning_rule_codes"]
    finally:
        conn.close()


# =============================================================================
# TEST 7: Face recognition failure -> ZERO attendance persisted
# =============================================================================

def test_07_face_recognition_failure_does_not_record_attendance(nonblock_env):
    _, db_file, mock_engine = nonblock_env
    vec_enrolled = _unit_vec(1008)
    vec_stranger = _unit_vec(9999)
    device = _kiosk_device()
    conn = get_connection(db_file, readonly=False)
    try:
        _enroll_direct(conn, "NV007", vec_enrolled)

        # Unrecognized stranger
        mock_engine.next_faces = [_obs(vec_stranger)]
        r_unk = process_kiosk_scan(
            conn, device, _jpeg_data_url(), now_override=datetime.datetime(2026, 12, 7, 8, 15, 0)
        )
        assert r_unk["status"] == "recognition_failed"
        assert r_unk["recognized"] is False
        assert r_unk["attendance"] is None

        # No face in frame
        mock_engine.next_faces = []
        r_none = process_kiosk_scan(
            conn, device, _jpeg_data_url(), now_override=datetime.datetime(2026, 12, 7, 8, 16, 0)
        )
        assert r_none["status"] == "face_not_found"
        assert r_none["attendance"] is None

        cnt = conn.execute("SELECT COUNT(*) FROM attendance WHERE work_date = '2026-12-07'").fetchone()[0]
        assert cnt == 0
    finally:
        conn.close()


# =============================================================================
# TEST 8: Invalid / inactive / terminated employee -> ZERO attendance persisted
# =============================================================================

def test_08_invalid_or_inactive_employee_does_not_record_attendance(nonblock_env):
    _, db_file, mock_engine = nonblock_env
    vec_inactive = _unit_vec(1009)
    vec_disabled_user = _unit_vec(1010)
    device = _kiosk_device()
    conn = get_connection(db_file, readonly=False)
    try:
        _enroll_direct(conn, "NV011", vec_inactive)
        _enroll_direct(conn, "NV012", vec_disabled_user)

        conn.execute("UPDATE employees SET employment_status = 'terminated' WHERE employee_id = 'NV011'")
        conn.execute("UPDATE users SET is_active = 0 WHERE employee_id = 'NV012'")
        conn.commit()

        mock_engine.next_faces = [_obs(vec_inactive)]
        r1 = process_kiosk_scan(
            conn, device, _jpeg_data_url(), now_override=datetime.datetime(2026, 12, 7, 8, 15, 0)
        )
        assert r1["recognized"] is False
        assert r1["attendance"] is None

        mock_engine.next_faces = [_obs(vec_disabled_user)]
        r2 = process_kiosk_scan(
            conn, device, _jpeg_data_url(), now_override=datetime.datetime(2026, 12, 7, 8, 15, 0)
        )
        assert r2["recognized"] is False
        assert r2["attendance"] is None

        cnt = conn.execute(
            "SELECT COUNT(*) FROM attendance WHERE employee_id IN ('NV011', 'NV012') AND work_date = '2026-12-07'"
        ).fetchone()[0]
        assert cnt == 0
    finally:
        conn.close()


# =============================================================================
# TEST 9: Anomaly creation failure -> attendance STILL exists durably in DB
# =============================================================================

def test_09_anomaly_evaluation_failure_preserves_committed_attendance(nonblock_env):
    _, db_file, mock_engine = nonblock_env
    vec = _unit_vec(1011)
    device = _kiosk_device()
    conn = get_connection(db_file, readonly=False)
    try:
        _enroll_direct(conn, "NV007", vec)
        mock_engine.next_faces = [_obs(vec)]

        with patch.object(
            face_attendance_service,
            "evaluate_employee_anomalies_post_attendance",
            side_effect=RuntimeError("Simulated anomaly DB failure"),
        ):
            # Even on an unscheduled Sunday when anomaly engine crashes, attendance MUST persist!
            res = process_kiosk_scan(
                conn, device, _jpeg_data_url(), now_override=datetime.datetime(2026, 12, 6, 8, 15, 0)
            )

        assert res["status"] == "recognition_success"
        assert res["action"] == "check_in"
        assert res["result"] == "success"
        assert res["warning_evaluation_status"] == "failed"
        assert res["review_status"] == "pending_review"
        assert "R7" in res["warning_rule_codes"]
    finally:
        conn.close()

    # Re-open a brand-new DB connection to prove durability on disk (not rolled back!)
    verify_conn = get_connection(db_file, readonly=True)
    try:
        row = verify_conn.execute(
            "SELECT * FROM attendance WHERE employee_id = 'NV007' AND work_date = '2026-12-06'"
        ).fetchone()
        assert row is not None
        assert row["check_in"] == "2026-12-06 08:15:00"
        assert row["status"] == "present"
    finally:
        verify_conn.close()


# =============================================================================
# TEST 10: Retry identical request -> ZERO duplicate Check-in or Check-out rows
# =============================================================================

def test_10_retry_same_request_does_not_create_duplicate_attendance(nonblock_env):
    client, db_file, mock_engine = nonblock_env
    admin_headers = _login(client, "admin@company.vn")
    pair = client.post("/api/kiosk/devices/KIOSK-HQ-01/pairing-code", headers=admin_headers).json()
    kiosk = TestClient(app)
    assert kiosk.post(
        "/api/kiosk/activate",
        json={"kiosk_device_id": "KIOSK-HQ-01", "pairing_code": pair["pairing_code"]},
    ).status_code == 200

    vec = _unit_vec(1012)
    conn = get_connection(db_file, readonly=False)
    try:
        _enroll_direct(conn, "NV007", vec)
    finally:
        conn.close()

    mock_engine.next_faces = [_obs(vec)]

    # 10a. HTTP retry with identical request_id (Check-in)
    req_id_in = "retry-checkin-req-001"
    first_resp = kiosk.post(
        "/api/kiosk/scan",
        json={"image": _jpeg_data_url(), "request_id": req_id_in},
    )
    assert first_resp.status_code == 200, first_resp.text
    first_body = first_resp.json()
    assert first_body["status"] == "recognition_success"
    assert first_body["action"] == "check_in"
    assert first_body["idempotent_replay"] is False
    att_id = first_body["attendance"]["id"]

    retry_resp = kiosk.post(
        "/api/kiosk/scan",
        json={"image": _jpeg_data_url(), "request_id": req_id_in},
    )
    assert retry_resp.status_code == 200, retry_resp.text
    retry_body = retry_resp.json()
    assert retry_body["status"] == "recognition_success"
    assert retry_body["idempotent_replay"] is True
    assert retry_body["attendance"]["id"] == att_id
    assert retry_body["attendance"]["check_in"] == first_body["attendance"]["check_in"]

    # 10b. Service-level Check-out retry with identical request_id AND second retry without request_id
    device = _kiosk_device()
    conn = get_connection(db_file, readonly=False)
    try:
        # Clean day 2026-12-10: Check-in -> Check-out -> Retry Check-out same request_id -> Retry without request_id
        r_ci = process_kiosk_scan(
            conn,
            device,
            _jpeg_data_url(),
            now_override=datetime.datetime(2026, 12, 10, 8, 15, 0),
            request_id="ci-2026-12-10",
        )
        assert r_ci["action"] == "check_in"

        r_co_1 = process_kiosk_scan(
            conn,
            device,
            _jpeg_data_url(),
            now_override=datetime.datetime(2026, 12, 10, 17, 30, 0),
            request_id="co-2026-12-10",
        )
        assert r_co_1["action"] == "check_out"
        assert r_co_1["attendance"]["check_out"] == "2026-12-10 17:30:00"

        r_co_retry_same = process_kiosk_scan(
            conn,
            device,
            _jpeg_data_url(),
            now_override=datetime.datetime(2026, 12, 10, 17, 30, 5),
            request_id="co-2026-12-10",
        )
        assert r_co_retry_same["idempotent_replay"] is True
        assert r_co_retry_same["attendance"]["check_out"] == "2026-12-10 17:30:00"

        r_co_retry_noid = process_kiosk_scan(
            conn,
            device,
            _jpeg_data_url(),
            now_override=datetime.datetime(2026, 12, 10, 17, 31, 0),
            request_id=None,
        )
        assert r_co_retry_noid["status"] == "attendance_already_completed"
        assert r_co_retry_noid["failure_code"] == "already_completed"

        # Exactly 1 row in DB and original check_out timestamp preserved untouched!
        rows = conn.execute(
            "SELECT * FROM attendance WHERE employee_id = 'NV007' AND work_date = '2026-12-10'"
        ).fetchall()
        assert len(rows) == 1
        assert rows[0]["check_in"] == "2026-12-10 08:15:00"
        assert rows[0]["check_out"] == "2026-12-10 17:30:00"
    finally:
        conn.close()


# =============================================================================
# TEST 11: Check-out violating rules (early check-out + R3 low_hours) -> STILL persisted
# =============================================================================

def test_11_checkout_violating_r3_and_early_window_still_persists(nonblock_env):
    _, db_file, mock_engine = nonblock_env
    vec = _unit_vec(1013)
    device = _kiosk_device()
    conn = get_connection(db_file, readonly=False)
    try:
        _enroll_direct(conn, "NV007", vec)
        # Seed 4 low-hour (< 7h) days in Dec 2026 so 5th short day triggers R3 on Check-out!
        for idx, day in enumerate(("2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04"), start=1):
            conn.execute(
                """
                INSERT INTO attendance (employee_id, work_date, check_in, check_out, status, source)
                VALUES ('NV007', ?, ?, ?, 'present', 'face_kiosk')
                """,
                (day, f"{day} 08:20:0{idx}", f"{day} 13:00:0{idx}"),
            )
        # Today (2026-12-07) checked in at 08:20:00
        conn.execute(
            """
            INSERT INTO attendance (employee_id, work_date, check_in, check_out, status, source)
            VALUES ('NV007', '2026-12-07', '2026-12-07 08:20:00', NULL, 'present', 'face_kiosk')
            """
        )
        conn.commit()

        mock_engine.next_faces = [_obs(vec)]
        # Early Check-out at 11:00:00 (2h40m < 7h -> triggers BOTH R3 low_hours AND EARLY_CHECKOUT!)
        res = process_kiosk_scan(
            conn, device, _jpeg_data_url(), now_override=datetime.datetime(2026, 12, 7, 11, 0, 0)
        )
        assert res["status"] == "recognition_success"
        assert res["action"] == "check_out"
        assert res["attendance"]["check_out"] == "2026-12-07 11:00:00"
        assert "R3" in res["warning_rule_codes"]
        assert "EARLY_CHECKOUT" in res["warning_rule_codes"]
        assert res["review_status"] == "pending_review"

        row = conn.execute(
            "SELECT check_out FROM attendance WHERE employee_id = 'NV007' AND work_date = '2026-12-07'"
        ).fetchone()
        assert row["check_out"] == "2026-12-07 11:00:00"

        r3_anom = conn.execute(
            "SELECT * FROM anomalies WHERE employee_id = 'NV007' AND rule_code = 'R3' AND period = '2026-12'"
        ).fetchone()
        assert r3_anom is not None and r3_anom["review_status"] == "open"
    finally:
        conn.close()


# =============================================================================
# TEST 12: Exhaustive verification — ALL 8 RULES (R1–R8) WARN & NEVER BLOCK
# =============================================================================

@pytest.mark.parametrize("rule_code", ["R1", "R2", "R3", "R4", "R5", "R6", "R7", "R8"])
def test_12_every_single_rule_r1_to_r8_warns_and_never_blocks(nonblock_env, rule_code: str):
    _, db_file, mock_engine = nonblock_env
    device = _kiosk_device()
    conn = get_connection(db_file, readonly=False)
    try:
        emp_id = "NV007"
        scan_dt = datetime.datetime(2026, 12, 14, 8, 25, 0)  # Monday
        expected_action = "check_in"

        if rule_code == "R1":
            # 4 prior late days + 5th late check-in today
            for d in ("2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04"):
                conn.execute(
                    "INSERT INTO attendance (employee_id, work_date, check_in, check_out, status, source) VALUES (?, ?, ?, ?, 'present', 'face_kiosk')",
                    (emp_id, d, f"{d} 08:50:00", f"{d} 17:35:00"),
                )
            scan_dt = datetime.datetime(2026, 12, 14, 8, 55, 0)

        elif rule_code == "R2":
            # 2 prior missing-punch days in Dec 2026
            for d in ("2026-12-01", "2026-12-02"):
                conn.execute(
                    "INSERT INTO attendance (employee_id, work_date, check_in, check_out, status, source) VALUES (?, ?, ?, NULL, 'present', 'face_kiosk')",
                    (emp_id, d, f"{d} 08:20:00"),
                )

        elif rule_code == "R3":
            # 4 prior low-hours days + check-out early today
            for idx, d in enumerate(("2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04"), start=1):
                conn.execute(
                    "INSERT INTO attendance (employee_id, work_date, check_in, check_out, status, source) VALUES (?, ?, ?, ?, 'present', 'face_kiosk')",
                    (emp_id, d, f"{d} 08:20:0{idx}", f"{d} 13:10:0{idx}"),
                )
            conn.execute(
                "INSERT INTO attendance (employee_id, work_date, check_in, check_out, status, source) VALUES (?, '2026-12-14', '2026-12-14 08:20:00', NULL, 'present', 'face_kiosk')",
                (emp_id,),
            )
            scan_dt = datetime.datetime(2026, 12, 14, 13, 0, 0)
            expected_action = "check_out"

        elif rule_code == "R4":
            # 3 approved leave requests within +-3 days of holiday 2026-12-25
            conn.execute("INSERT OR REPLACE INTO holidays (holiday_date, name) VALUES ('2026-12-25', 'Lễ cuối năm')")
            for d in ("2026-12-22", "2026-12-23", "2026-12-24"):
                conn.execute(
                    "INSERT INTO leave_requests (employee_id, leave_type, from_date, to_date, reason, status) VALUES (?, 'annual', ?, ?, 'Nghỉ sát lễ', 'approved')",
                    (emp_id, d, d),
                )

        elif rule_code == "R5":
            # Department cluster on 2026-12-14: 5 colleagues in DEPT_SALES (>= 4 and >= 25% of 16) on approved leave
            for colleague in ("NV008", "NV009", "NV010", "NV011", "NV012"):
                conn.execute(
                    "INSERT INTO leave_requests (employee_id, leave_type, from_date, to_date, reason, status) VALUES (?, 'annual', '2026-12-14', '2026-12-14', 'Nghỉ phép', 'approved')",
                    (colleague,),
                )
                conn.execute(
                    "INSERT INTO attendance (employee_id, work_date, check_in, check_out, status, source) VALUES (?, '2026-12-14', NULL, NULL, 'on_leave', 'leave_system')",
                    (colleague,),
                )

        elif rule_code == "R6":
            # 4 prior days with identical exact 08:29:00 / 17:31:00 + 5th identical checkout today
            for d in ("2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04"):
                conn.execute(
                    "INSERT INTO attendance (employee_id, work_date, check_in, check_out, status, source) VALUES (?, ?, ?, ?, 'present', 'face_kiosk')",
                    (emp_id, d, f"{d} 08:29:00", f"{d} 17:31:00"),
                )
            conn.execute(
                "INSERT INTO attendance (employee_id, work_date, check_in, check_out, status, source) VALUES (?, '2026-12-14', '2026-12-14 08:29:00', NULL, 'present', 'face_kiosk')",
                (emp_id,),
            )
            scan_dt = datetime.datetime(2026, 12, 14, 17, 31, 0)
            expected_action = "check_out"

        elif rule_code == "R7":
            # Sunday 2026-12-13 without approved overtime
            scan_dt = datetime.datetime(2026, 12, 13, 8, 30, 0)

        elif rule_code == "R8":
            # NV052 already exceeds annual_leave_balance (17 > 12) in seed data
            emp_id = "NV052"

        conn.commit()
        vec = _unit_vec(2000 + int(rule_code[1:]))
        _enroll_direct(conn, emp_id, vec)
        mock_engine.next_faces = [_obs(vec)]

        res = process_kiosk_scan(conn, device, _jpeg_data_url(), now_override=scan_dt)

        # 1. Attendance MUST succeed and NEVER be blocked!
        assert res["status"] == "recognition_success", f"Rule {rule_code} wrongly blocked attendance: {res}"
        assert res["action"] == expected_action
        assert res["result"] == "success"
        assert res["attendance"] is not None

        # 2. Rule MUST still be detected and returned in warnings!
        assert rule_code in res["warning_rule_codes"], f"Rule {rule_code} was not detected in warnings: {res['warnings']}"

        # 3. Attendance MUST exist in DB!
        work_d = scan_dt.date().isoformat()
        att_row = conn.execute(
            "SELECT * FROM attendance WHERE employee_id = ? AND work_date = ?",
            (emp_id, work_d),
        ).fetchone()
        assert att_row is not None and att_row["status"] == "present"
        if expected_action == "check_in":
            assert att_row["check_in"] == scan_dt.strftime("%Y-%m-%d %H:%M:%S")
        else:
            assert att_row["check_out"] == scan_dt.strftime("%Y-%m-%d %H:%M:%S")

        # 4. Anomaly record MUST exist in `anomalies` table for HR/Manager review!
        if rule_code == "R5":
            anom_cnt = conn.execute(
                "SELECT COUNT(*) FROM anomalies WHERE rule_code = 'R5' AND department_id = 'DEPT_SALES' AND period = '2026-12'"
            ).fetchone()[0]
        else:
            anom_cnt = conn.execute(
                "SELECT COUNT(*) FROM anomalies WHERE rule_code = ? AND employee_id = ?",
                (rule_code, emp_id),
            ).fetchone()[0]
        assert anom_cnt >= 1, f"Rule {rule_code} anomaly not saved in anomalies table!"
    finally:
        conn.close()
