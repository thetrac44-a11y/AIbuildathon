"""Comprehensive Backend Test Suite: Hourly Leave Requests (15 Mandatory Scenarios).

Covers all 15 required test scenarios without modifying live Supabase:
 1. Employee submits 2-hour hourly leave (14:00-16:00) -> 2.0h / 0.25 day, status=pending.
 2. Employee submits 30-min hourly leave (09:00-09:30) -> 0.5h / 0.0625 day + lunch deduction (11:00-14:00 -> 2.0h).
 3. Reject end_time <= start_time (HTTP 400).
 4. Reject times outside company shift 08:30-17:30 (HTTP 400).
 5. Detect overlapping leaves (hourly/hourly 409, hourly/full_day 409, allow non-overlapping same-day <= 8h, reject > 8h).
 6. Pending hourly leave does NOT deduct annual_leave_balance.
 7. Approved hourly leave deducts annual_leave_balance accurately (2h = 0.25, 0.5h = 0.0625, 4h = 0.5).
 8. Rejected hourly leave does NOT deduct annual_leave_balance.
 9. RBAC: Employee only sees own leaves, cannot approve/reject own or others' hourly leaves (403).
10. RBAC: Manager approves own department employee only; cross-dept Manager gets 403; HR approves across company.
11. Employee with approved hourly leave checks in & checks out normally via Face Kiosk (no false warnings, no on_leave row).
12. Employee punching DURING approved hourly leave window -> still recorded (non-blocking) + HR review warning.
13. R1 & R3 cross-check: no false R1 late after approved morning leave, no false R3 low_hours when work_hours + leave >= 7h,
    approved leave hours NEVER counted as worked hours, genuine low hours STILL detected by R3.
14. Original attendance records (check_in, check_out, status, source) remain 100% untouched when hourly leave is approved.
15. Legacy full-day leave requests remain 100% intact and all 8 R1-R8 anomaly rules continue working accurately.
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
from app.services.anomaly_service import run_anomaly_scan
from app.services.face_attendance_service import process_kiosk_scan, reset_kiosk_cooldowns
from app.services.face_service import FaceObservation, InsightFaceEngine, normalize_embedding
from app.services.kiosk_auth_service import AuthenticatedKioskDevice


def _unit_vec(seed: int, dim: int = 512) -> np.ndarray:
    rng = np.random.default_rng(seed)
    v = rng.standard_normal(dim).astype(np.float32)
    return v / np.linalg.norm(v)


def _jpeg_data_url() -> str:
    img = Image.new("RGB", (320, 240), color=(140, 150, 165))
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


class _MockFaceEngine(InsightFaceEngine):
    def __init__(self) -> None:
        super().__init__()
        self.initialized = True
        self.model_checksum = "test-hourly-leave-buffalo-l"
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
            ?, ?, 'insightface', 'buffalo_l', 'v1', 'test-hourly-leave-buffalo-l',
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
        session_id="KS-HOURLY-TEST",
    )


@pytest.fixture()
def hourly_env(tmp_path: Path):
    db_file = tmp_path / "hourly_leave_test.db"
    seed_database(db_path=db_file, reset=True)
    REVOKED_JTIS.clear()
    reset_kiosk_cooldowns()

    orig_engine = face_service.get_face_engine()
    mock_engine = _MockFaceEngine()
    face_service.set_face_engine(mock_engine)

    def _override_db():
        conn = get_connection(db_file, readonly=False)
        try:
            yield conn
        finally:
            conn.close()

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


def _get_username_for_employee(db_file: Path, employee_id: str) -> str:
    conn = get_connection(db_file)
    try:
        row = conn.execute("SELECT username FROM users WHERE employee_id = ?", (employee_id,)).fetchone()
        assert row is not None, f"Missing user for {employee_id}"
        return str(row["username"])
    finally:
        conn.close()


# =============================================================================
# TEST 1 & 2: Create 2h hourly leave, 30-min hourly leave & lunch auto-deduction
# =============================================================================

def test_01_02_create_2h_30m_and_lunch_deduction_hourly_leaves(hourly_env):
    client, db_file, _ = hourly_env
    emp_headers = _login(client, _get_username_for_employee(db_file, "NV007"))

    # 1. 2-hour hourly leave (14:00 - 16:00) -> 2.0h, 0.25 day
    r1 = client.post(
        "/api/leaves",
        headers=emp_headers,
        json={
            "leave_type": "annual",
            "leave_unit": "hourly",
            "from_date": "2026-12-03",
            "start_time": "14:00",
            "end_time": "16:00",
            "reason": "Khám sức khỏe định kỳ buổi chiều",
        },
    )
    assert r1.status_code == 201, r1.text
    req1 = r1.json()["request"]
    assert req1["leave_unit"] == "hourly"
    assert req1["from_date"] == "2026-12-03"
    assert req1["to_date"] == "2026-12-03"
    assert req1["start_time"] == "14:00"
    assert req1["end_time"] == "16:00"
    assert req1["leave_hours"] == 2.0
    assert req1["leave_days"] == 0.25
    assert req1["status"] == "pending"

    # 2. 30-minute hourly leave (09:00 - 09:30) -> 0.5h, 0.0625 day
    r2 = client.post(
        "/api/leaves",
        headers=emp_headers,
        json={
            "leave_type": "annual",
            "leave_unit": "hourly",
            "from_date": "2026-12-04",
            "to_date": "2026-12-04",
            "start_time": "09:00",
            "end_time": "09:30",
            "reason": "Giải quyết thủ tục hành chính ngắn",
        },
    )
    assert r2.status_code == 201, r2.text
    req2 = r2.json()["request"]
    assert req2["leave_hours"] == 0.5
    assert req2["leave_days"] == 0.0625

    # Lunch auto-deduction: 11:00 - 14:00 spans 12:00-13:00 lunch -> 2.0h net (0.25 day)
    r3 = client.post(
        "/api/leaves",
        headers=emp_headers,
        json={
            "leave_type": "annual",
            "leave_unit": "hourly",
            "from_date": "2026-12-07",
            "start_time": "11:00",
            "end_time": "14:00",
            "reason": "Đi công chứng giấy tờ qua trưa",
        },
    )
    assert r3.status_code == 201, r3.text
    req3 = r3.json()["request"]
    assert req3["leave_hours"] == 2.0
    assert req3["leave_days"] == 0.25


# =============================================================================
# TEST 3 & 4: Validation rejections (end <= start, outside shift, lunch-only, bad step)
# =============================================================================

def test_03_04_reject_invalid_time_ranges_and_outside_shift(hourly_env):
    client, db_file, _ = hourly_env
    emp_headers = _login(client, _get_username_for_employee(db_file, "NV007"))

    invalid_cases = [
        # Test 3: end_time <= start_time
        ("15:00", "14:00", "Giờ kết thúc nhỏ hơn giờ bắt đầu"),
        ("14:00", "14:00", "Giờ kết thúc bằng giờ bắt đầu"),
        # Test 4: outside shift 08:30 - 17:30
        ("07:30", "09:30", "Trước giờ vào ca 08:30"),
        ("16:00", "18:30", "Sau giờ tan ca 17:30"),
        # Entirely within lunch break 12:00 - 13:00
        ("12:00", "13:00", "Trùng hoàn toàn giờ nghỉ trưa"),
        # Non-30-min increment (<30m and 45m)
        ("09:00", "09:15", "Ngắn hơn bước tối thiểu 30 phút"),
        ("09:00", "09:45", "Không phải bội số 30 phút"),
    ]
    for st, et, desc in invalid_cases:
        resp = client.post(
            "/api/leaves",
            headers=emp_headers,
            json={
                "leave_type": "annual",
                "leave_unit": "hourly",
                "from_date": "2026-12-08",
                "start_time": st,
                "end_time": et,
                "reason": f"Test validation: {desc}",
            },
        )
        assert resp.status_code == 400, f"Expected 400 for {desc} ({st}-{et}), got {resp.status_code}: {resp.text}"

    # Multi-day range rejected for hourly leave
    r_multi = client.post(
        "/api/leaves",
        headers=emp_headers,
        json={
            "leave_type": "annual",
            "leave_unit": "hourly",
            "from_date": "2026-12-08",
            "to_date": "2026-12-09",
            "start_time": "09:00",
            "end_time": "11:00",
            "reason": "Xin nghỉ theo giờ nhiều ngày không hợp lệ",
        },
    )
    assert r_multi.status_code == 400


# =============================================================================
# TEST 5: Overlap detection (hourly-hourly, hourly-full_day, non-overlapping allowed)
# =============================================================================

def test_05_overlap_detection_and_same_day_non_overlapping_rules(hourly_env):
    client, db_file, _ = hourly_env
    emp_headers = _login(client, _get_username_for_employee(db_file, "NV007"))

    # Create first hourly leave 09:00 - 11:00 on 2026-12-09
    r_ok1 = client.post(
        "/api/leaves",
        headers=emp_headers,
        json={
            "leave_type": "annual",
            "leave_unit": "hourly",
            "from_date": "2026-12-09",
            "start_time": "09:00",
            "end_time": "11:00",
            "reason": "Việc gia đình sáng",
        },
    )
    assert r_ok1.status_code == 201, r_ok1.text

    # Overlapping hourly leave 10:00 - 12:00 on same date -> 409 Conflict
    r_ov1 = client.post(
        "/api/leaves",
        headers=emp_headers,
        json={
            "leave_type": "annual",
            "leave_unit": "hourly",
            "from_date": "2026-12-09",
            "start_time": "10:00",
            "end_time": "12:00",
            "reason": "Trùng giờ buổi sáng",
        },
    )
    assert r_ov1.status_code == 409, r_ov1.text

    # Non-overlapping hourly leave 14:00 - 16:00 on same date -> 201 Created (total 4h <= 8h)
    r_ok2 = client.post(
        "/api/leaves",
        headers=emp_headers,
        json={
            "leave_type": "annual",
            "leave_unit": "hourly",
            "from_date": "2026-12-09",
            "start_time": "14:00",
            "end_time": "16:00",
            "reason": "Việc gia đình chiều không trùng giờ",
        },
    )
    assert r_ok2.status_code == 201, r_ok2.text

    # Full-day leave on 2026-12-09 -> 409 Conflict with existing hourly leave
    r_fd_ov = client.post(
        "/api/leaves",
        headers=emp_headers,
        json={
            "leave_type": "annual",
            "leave_unit": "full_day",
            "from_date": "2026-12-09",
            "to_date": "2026-12-09",
            "reason": "Trùng đơn nghỉ nguyên ngày",
        },
    )
    assert r_fd_ov.status_code == 409, r_fd_ov.text

    # Full-day leave on 2026-12-10, then hourly leave on 2026-12-10 -> 409 Conflict
    r_fd = client.post(
        "/api/leaves",
        headers=emp_headers,
        json={
            "leave_type": "annual",
            "leave_unit": "full_day",
            "from_date": "2026-12-10",
            "to_date": "2026-12-10",
            "reason": "Nghỉ cả ngày 10/12",
        },
    )
    assert r_fd.status_code == 201, r_fd.text

    r_hl_ov = client.post(
        "/api/leaves",
        headers=emp_headers,
        json={
            "leave_type": "annual",
            "leave_unit": "hourly",
            "from_date": "2026-12-10",
            "start_time": "09:00",
            "end_time": "11:00",
            "reason": "Xin nghỉ theo giờ trùng ngày nghỉ nguyên ngày",
        },
    )
    assert r_hl_ov.status_code == 409, r_hl_ov.text


# =============================================================================
# TEST 6, 7 & 8: Annual Leave Balance Deduction (Pending=0, Approved=exact, Rejected=0)
# =============================================================================

def test_06_07_08_annual_leave_balance_pending_approved_rejected(hourly_env):
    client, db_file, _ = hourly_env
    emp_headers = _login(client, _get_username_for_employee(db_file, "NV008"))
    hr_headers = _login(client, "hr@company.vn")

    # Baseline balance
    bal_before = client.get("/api/leaves", headers=emp_headers).json()["my_balance"]
    used_0 = bal_before["used_annual_leave"]
    rem_0 = bal_before["remaining_annual_leave"]

    # Create 2h hourly leave (0.25 day) -> PENDING must NOT deduct balance (Test 6)
    c1 = client.post(
        "/api/leaves",
        headers=emp_headers,
        json={
            "leave_type": "annual",
            "leave_unit": "hourly",
            "from_date": "2026-12-14",
            "start_time": "14:00",
            "end_time": "16:00",
            "reason": "Nghỉ 2 giờ phép năm",
        },
    )
    assert c1.status_code == 201, c1.text
    req_2h_id = c1.json()["request"]["request_id"]

    bal_pending = client.get("/api/leaves", headers=emp_headers).json()["my_balance"]
    assert bal_pending["used_annual_leave"] == used_0
    assert bal_pending["remaining_annual_leave"] == rem_0

    me_pending = client.get("/api/auth/me", headers=emp_headers).json()
    assert me_pending["remaining_annual_leave"] == rem_0

    # Approve 2h leave -> deducts exact 0.25 day (Test 7)
    rev1 = client.post(
        f"/api/leaves/{req_2h_id}/review",
        headers=hr_headers,
        json={"decision": "approved", "decision_note": "Đồng ý nghỉ 2 giờ"},
    )
    assert rev1.status_code == 200, rev1.text
    bal_after_2h = client.get("/api/leaves", headers=emp_headers).json()["my_balance"]
    assert bal_after_2h["used_annual_leave"] == round(used_0 + 0.25, 4)
    assert bal_after_2h["remaining_annual_leave"] == round(rem_0 - 0.25, 4)

    # Create & approve 30-min leave (0.0625 day) -> exact 4-decimal deduction (Test 7)
    c2 = client.post(
        "/api/leaves",
        headers=emp_headers,
        json={
            "leave_type": "annual",
            "leave_unit": "hourly",
            "from_date": "2026-12-15",
            "start_time": "09:00",
            "end_time": "09:30",
            "reason": "Nghỉ 30 phút phép năm",
        },
    )
    assert c2.status_code == 201, c2.text
    req_30m_id = c2.json()["request"]["request_id"]
    assert client.post(
        f"/api/leaves/{req_30m_id}/review",
        headers=hr_headers,
        json={"decision": "approved", "decision_note": "Duyệt 30 phút"},
    ).status_code == 200

    bal_after_30m = client.get("/api/leaves", headers=emp_headers).json()["my_balance"]
    assert bal_after_30m["used_annual_leave"] == round(used_0 + 0.3125, 4)
    assert bal_after_30m["remaining_annual_leave"] == round(rem_0 - 0.3125, 4)
    me_after_30m = client.get("/api/auth/me", headers=emp_headers).json()
    assert me_after_30m["remaining_annual_leave"] == round(rem_0 - 0.3125, 4)

    # Create 4h hourly leave and REJECT it -> MUST NOT deduct balance (Test 8)
    c3 = client.post(
        "/api/leaves",
        headers=emp_headers,
        json={
            "leave_type": "annual",
            "leave_unit": "hourly",
            "from_date": "2026-12-16",
            "start_time": "13:00",
            "end_time": "17:00",
            "reason": "Nghỉ 4 giờ chiều",
        },
    )
    assert c3.status_code == 201, c3.text
    req_4h_id = c3.json()["request"]["request_id"]

    rev3 = client.post(
        f"/api/leaves/{req_4h_id}/review",
        headers=hr_headers,
        json={"decision": "rejected", "decision_note": "Trùng lịch họp khách hàng"},
    )
    assert rev3.status_code == 200, rev3.text
    bal_after_reject = client.get("/api/leaves", headers=emp_headers).json()["my_balance"]
    assert bal_after_reject["used_annual_leave"] == bal_after_30m["used_annual_leave"]
    assert bal_after_reject["remaining_annual_leave"] == bal_after_30m["remaining_annual_leave"]


# =============================================================================
# TEST 9 & 10: RBAC Permissions (Employee self-only, Manager dept-only, HR all)
# =============================================================================

def test_09_10_rbac_employee_manager_hr_hourly_leave_permissions(hourly_env):
    client, db_file, _ = hourly_env
    conn = get_connection(db_file)
    try:
        # Dynamically pick 2 distinct departments that each have both a manager and an employee
        dept_rows = conn.execute(
            """
            SELECT m.department_id,
                   MIN(m.employee_id) AS mgr_id,
                   MIN(e.employee_id) AS emp_id
            FROM employees m
            JOIN employees e
              ON e.department_id = m.department_id
             AND e.role = 'employee'
            WHERE m.role = 'manager'
            GROUP BY m.department_id
            ORDER BY m.department_id
            LIMIT 2
            """
        ).fetchall()
        assert len(dept_rows) == 2, "Expected at least 2 departments with manager & employee"
        eng_mgr = dept_rows[0]["mgr_id"]
        eng_emp = dept_rows[0]["emp_id"]
        sales_mgr = dept_rows[1]["mgr_id"]
        sales_emp = dept_rows[1]["emp_id"]
    finally:
        conn.close()

    eng_emp_headers = _login(client, _get_username_for_employee(db_file, eng_emp))
    sales_emp_headers = _login(client, _get_username_for_employee(db_file, sales_emp))
    eng_mgr_headers = _login(client, _get_username_for_employee(db_file, eng_mgr))
    sales_mgr_headers = _login(client, _get_username_for_employee(db_file, sales_mgr))
    hr_headers = _login(client, "hr@company.vn")

    # ENG employee submits an hourly leave
    c_eng = client.post(
        "/api/leaves",
        headers=eng_emp_headers,
        json={
            "leave_type": "personal",
            "leave_unit": "hourly",
            "from_date": "2026-12-17",
            "start_time": "14:00",
            "end_time": "16:00",
            "reason": "Việc cá nhân buổi chiều",
        },
    )
    assert c_eng.status_code == 201, c_eng.text
    eng_req_id = c_eng.json()["request"]["request_id"]

    # Test 9: Other employee CANNOT view detail or approve; self employee CANNOT self-approve
    assert client.get(f"/api/leaves/{eng_req_id}", headers=sales_emp_headers).status_code == 403
    assert client.post(
        f"/api/leaves/{eng_req_id}/review",
        headers=eng_emp_headers,
        json={"decision": "approved", "decision_note": "Tự duyệt"},
    ).status_code == 403
    assert client.post(
        f"/api/leaves/{eng_req_id}/review",
        headers=sales_emp_headers,
        json={"decision": "approved", "decision_note": "Duyệt hộ"},
    ).status_code == 403

    # Test 9: Employee list returns ONLY own employee_id
    sales_list = client.get("/api/leaves", headers=sales_emp_headers).json()["items"]
    assert all(item["employee_id"] == sales_emp for item in sales_list)

    # Test 10: Cross-department Manager CANNOT approve ENG employee's hourly leave -> 403
    assert client.post(
        f"/api/leaves/{eng_req_id}/review",
        headers=sales_mgr_headers,
        json={"decision": "approved", "decision_note": "Duyệt chéo phòng"},
    ).status_code == 403

    # Test 10: Own-department Manager CAN approve ENG employee's hourly leave -> 200
    mgr_ok = client.post(
        f"/api/leaves/{eng_req_id}/review",
        headers=eng_mgr_headers,
        json={"decision": "approved", "decision_note": "Trưởng phòng Kỹ thuật đã duyệt"},
    )
    assert mgr_ok.status_code == 200, mgr_ok.text
    assert mgr_ok.json()["request"]["status"] == "approved"

    # Test 10: HR CAN approve Sales employee's hourly leave across company
    c_sales = client.post(
        "/api/leaves",
        headers=sales_emp_headers,
        json={
            "leave_type": "annual",
            "leave_unit": "hourly",
            "from_date": "2026-12-18",
            "start_time": "09:00",
            "end_time": "11:00",
            "reason": "Xin nghỉ 2h buổi sáng",
        },
    )
    assert c_sales.status_code == 201, c_sales.text
    sales_req_id = c_sales.json()["request"]["request_id"]
    hr_ok = client.post(
        f"/api/leaves/{sales_req_id}/review",
        headers=hr_headers,
        json={"decision": "approved", "decision_note": "HR đã phê duyệt"},
    )
    assert hr_ok.status_code == 200, hr_ok.text
    detail = client.get(f"/api/leaves/{sales_req_id}", headers=hr_headers).json()
    assert detail["request"]["leave_unit"] == "hourly"
    assert len(detail["timeline"]) >= 2


# =============================================================================
# TEST 11, 12 & 14: Attendance Integration (Normal punch, Punch during leave, Original untouched)
# =============================================================================

def test_11_12_14_attendance_checkin_checkout_hourly_leave_non_blocking_and_immutable(hourly_env):
    client, db_file, mock_engine = hourly_env
    emp_id = "NV009"
    vec = _unit_vec(2009)
    device = _kiosk_device()

    emp_headers = _login(client, _get_username_for_employee(db_file, emp_id))
    hr_headers = _login(client, "hr@company.vn")

    # Submit & approve afternoon hourly leave 14:00 - 17:30 on 2026-12-02 (Wednesday)
    c = client.post(
        "/api/leaves",
        headers=emp_headers,
        json={
            "leave_type": "annual",
            "leave_unit": "hourly",
            "from_date": "2026-12-02",
            "start_time": "14:00",
            "end_time": "17:30",
            "reason": "Xin nghỉ buổi chiều 14:00-17:30",
        },
    )
    assert c.status_code == 201, c.text
    req_id = c.json()["request"]["request_id"]
    assert client.post(
        f"/api/leaves/{req_id}/review",
        headers=hr_headers,
        json={"decision": "approved", "decision_note": "Đồng ý"},
    ).status_code == 200

    conn = get_connection(db_file, readonly=False)
    try:
        # CRITICAL: Approving hourly leave MUST NOT insert an 'on_leave' row in attendance!
        att_before = conn.execute(
            "SELECT * FROM attendance WHERE employee_id = ? AND work_date = '2026-12-02'",
            (emp_id,),
        ).fetchone()
        assert att_before is None, "Hourly leave must NEVER create a full-day 'on_leave' attendance row!"

        _enroll_direct(conn, emp_id, vec)
        mock_engine.next_faces = [_obs(vec)]

        # Test 11: Normal Check-in at 08:28 -> persisted cleanly, zero conflict/window warnings
        res_ci = process_kiosk_scan(
            conn,
            device,
            _jpeg_data_url(),
            now_override=datetime.datetime(2026, 12, 2, 8, 28, 0),
            request_id="hl-test-11-ci",
        )
        assert res_ci["action"] == "check_in"
        assert res_ci["work_classification"] == "regular_workday"
        assert "ON_APPROVED_LEAVE_CONFLICT" not in res_ci["warning_rule_codes"]
        assert "ON_APPROVED_HOURLY_LEAVE_CONFLICT" not in res_ci["warning_rule_codes"]

        reset_kiosk_cooldowns()

        # Test 11: Normal Check-out right at 14:00 (start of approved 14:00-17:30 leave) -> NO false EARLY_CHECKOUT!
        res_co = process_kiosk_scan(
            conn,
            device,
            _jpeg_data_url(),
            now_override=datetime.datetime(2026, 12, 2, 14, 0, 0),
            request_id="hl-test-11-co",
        )
        assert res_co["action"] == "check_out"
        assert res_co["work_classification"] == "regular_workday"
        assert "EARLY_CHECKOUT" not in res_co["warning_rule_codes"]
        assert "ON_APPROVED_HOURLY_LEAVE_CONFLICT" not in res_co["warning_rule_codes"]

        # Test 12: Employee punches DURING approved hourly leave window (14:30 inside 14:00-16:00 on 2026-12-03)
        c_mid = client.post(
            "/api/leaves",
            headers=emp_headers,
            json={
                "leave_type": "personal",
                "leave_unit": "hourly",
                "from_date": "2026-12-03",
                "start_time": "14:00",
                "end_time": "16:00",
                "reason": "Nghỉ 14:00-16:00",
            },
        )
        assert c_mid.status_code == 201
        mid_id = c_mid.json()["request"]["request_id"]
        assert client.post(
            f"/api/leaves/{mid_id}/review",
            headers=hr_headers,
            json={"decision": "approved", "decision_note": "Duyệt"},
        ).status_code == 200

        reset_kiosk_cooldowns()
        res_during = process_kiosk_scan(
            conn,
            device,
            _jpeg_data_url(),
            now_override=datetime.datetime(2026, 12, 3, 14, 30, 0),
            request_id="hl-test-12-during",
        )
        # MUST NOT block check-in; persists attendance + attaches HR review warning
        assert res_during["action"] == "check_in"
        assert res_during["work_classification"] == "on_approved_hourly_leave_punch"
        assert "ON_APPROVED_HOURLY_LEAVE_CONFLICT" in res_during["warning_rule_codes"]
        assert res_during["needs_hr_review"] is True

        # Test 14: Approving a retroactive hourly leave on a date that ALREADY has attendance
        # MUST NOT modify check_in, check_out, status, or source!
        conn.execute(
            """
            INSERT INTO attendance (employee_id, work_date, check_in, check_out, status, source)
            VALUES (?, '2026-12-04', '2026-12-04 08:25:00', '2026-12-04 17:32:00', 'present', 'face_kiosk')
            """,
            (emp_id,),
        )
        conn.commit()
        orig_att = dict(
            conn.execute(
                "SELECT check_in, check_out, status, source FROM attendance WHERE employee_id = ? AND work_date = '2026-12-04'",
                (emp_id,),
            ).fetchone()
        )
        c_retro = client.post(
            "/api/leaves",
            headers=emp_headers,
            json={
                "leave_type": "annual",
                "leave_unit": "hourly",
                "from_date": "2026-12-04",
                "start_time": "14:00",
                "end_time": "16:00",
                "reason": "Bổ sung đơn nghỉ 2h chiều",
            },
        )
        assert c_retro.status_code == 201
        retro_id = c_retro.json()["request"]["request_id"]
        assert client.post(
            f"/api/leaves/{retro_id}/review",
            headers=hr_headers,
            json={"decision": "approved", "decision_note": "Duyệt"},
        ).status_code == 200

        after_att = dict(
            conn.execute(
                "SELECT check_in, check_out, status, source FROM attendance WHERE employee_id = ? AND work_date = '2026-12-04'",
                (emp_id,),
            ).fetchone()
        )
        assert after_att == orig_att, "Original attendance timestamps/status/source must NEVER be altered!"

        # Also verify v_attendance_daily excludes overlapping 2h approved leave from work_hours (8h - 2h = 6h, not 8h!)
        v_row = conn.execute(
            "SELECT work_hours FROM v_attendance_daily WHERE employee_id = ? AND work_date = '2026-12-04'",
            (emp_id,),
        ).fetchone()
        assert float(v_row["work_hours"]) == pytest.approx(6.12, abs=0.05)
    finally:
        conn.close()


# =============================================================================
# TEST 13: R1 & R3 Cross-Check (No false late / no false low_hours / genuine still detected)
# =============================================================================

def test_13_r1_and_r3_respect_approved_hourly_leave_without_inflating_work_hours(hourly_env):
    _, db_file, _ = hourly_env
    conn = get_connection(db_file, readonly=False)
    try:
        # Scenario A (R1): NV010 has 5 days in 2026-12 with approved morning hourly leave 08:30-10:30
        # and checks in at 10:32 (on time relative to 10:30 effective start) -> ZERO late days, NO R1!
        dates_a = ["2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04", "2026-12-07"]
        for d in dates_a:
            conn.execute(
                """
                INSERT INTO leave_requests (
                    employee_id, leave_type, from_date, to_date, reason, status,
                    leave_unit, start_time, end_time, leave_hours
                ) VALUES ('NV010', 'annual', ?, ?, 'Nghỉ sáng 2h', 'approved', 'hourly', '08:30', '10:30', 2.0)
                """,
                (d, d),
            )
            conn.execute(
                """
                INSERT INTO attendance (employee_id, work_date, check_in, check_out, status, source)
                VALUES ('NV010', ?, ? || ' 10:32:00', ? || ' 17:32:00', 'present', 'face_kiosk')
                """,
                (d, d, d),
            )

        # Scenario B (R3 no false positive): NV011 has 5 days in 2026-12 with approved afternoon leave 15:30-17:30 (2h)
        # and works 08:30-15:30 (work_hours = 6.0h, NOT 8.0h!). Because 6.0 + 2.0 = 8.0 >= 7.0 -> NO R3!
        for d in dates_a:
            conn.execute(
                """
                INSERT INTO leave_requests (
                    employee_id, leave_type, from_date, to_date, reason, status,
                    leave_unit, start_time, end_time, leave_hours
                ) VALUES ('NV011', 'annual', ?, ?, 'Nghỉ chiều 2h', 'approved', 'hourly', '15:30', '17:30', 2.0)
                """,
                (d, d),
            )
            conn.execute(
                """
                INSERT INTO attendance (employee_id, work_date, check_in, check_out, status, source)
                VALUES ('NV011', ?, ? || ' 08:30:00', ? || ' 15:30:00', 'present', 'face_kiosk')
                """,
                (d, d, d),
            )

        # Scenario C (R3 genuine low hours STILL detected): NV012 has 5 days with approved 2h leave 15:30-17:30
        # but only works 08:30-12:00 (work_hours = 3.5h -> 3.5 + 2.0 = 5.5 < 7.0) -> R3 MUST trigger!
        for d in dates_a:
            conn.execute(
                """
                INSERT INTO leave_requests (
                    employee_id, leave_type, from_date, to_date, reason, status,
                    leave_unit, start_time, end_time, leave_hours
                ) VALUES ('NV012', 'annual', ?, ?, 'Nghỉ chiều 2h', 'approved', 'hourly', '15:30', '17:30', 2.0)
                """,
                (d, d),
            )
            conn.execute(
                """
                INSERT INTO attendance (employee_id, work_date, check_in, check_out, status, source)
                VALUES ('NV012', ?, ? || ' 08:30:00', ? || ' 12:00:00', 'present', 'face_kiosk')
                """,
                (d, d, d),
            )
        conn.commit()

        # Verify v_attendance_daily calculations directly
        nv10_daily = conn.execute(
            "SELECT is_late, late_minutes, work_hours FROM v_attendance_daily WHERE employee_id = 'NV010' AND period = '2026-12'"
        ).fetchall()
        assert len(nv10_daily) == 5
        assert all(r["is_late"] == 0 and r["late_minutes"] == 0 for r in nv10_daily)
        assert all(float(r["work_hours"]) == 6.0 for r in nv10_daily)

        nv11_daily = conn.execute(
            "SELECT work_hours FROM v_attendance_daily WHERE employee_id = 'NV011' AND period = '2026-12'"
        ).fetchall()
        assert len(nv11_daily) == 5
        # Approved leave hours MUST NOT be added to worked hours!
        assert all(float(r["work_hours"]) == 6.0 for r in nv11_daily)

        # Run anomaly scan on 2026-12
        run_anomaly_scan(conn, period="2026-12")

        nv10_r1 = conn.execute(
            "SELECT * FROM anomalies WHERE employee_id = 'NV010' AND rule_code = 'R1' AND period = '2026-12'"
        ).fetchall()
        assert len(nv10_r1) == 0, "Approved morning hourly leave must NOT trigger false R1 late anomaly!"

        nv10_r3 = conn.execute(
            "SELECT * FROM anomalies WHERE employee_id = 'NV010' AND rule_code = 'R3' AND period = '2026-12'"
        ).fetchall()
        assert len(nv10_r3) == 0, "6.0h worked + 2.0h approved morning leave = 8.0h must NOT trigger false R3!"

        nv11_r3 = conn.execute(
            "SELECT * FROM anomalies WHERE employee_id = 'NV011' AND rule_code = 'R3' AND period = '2026-12'"
        ).fetchall()
        assert len(nv11_r3) == 0, "6.0h worked + 2.0h approved afternoon leave = 8.0h must NOT trigger false R3!"

        nv12_r3 = conn.execute(
            "SELECT * FROM anomalies WHERE employee_id = 'NV012' AND rule_code = 'R3' AND period = '2026-12'"
        ).fetchall()
        assert len(nv12_r3) == 1, "3.5h worked + 2.0h approved leave = 5.5h < 7.0h MUST still trigger R3!"
    finally:
        conn.close()


# =============================================================================
# TEST 15: Legacy full-day leave requests intact + ALL R1-R8 rules still trigger
# =============================================================================

def test_15_legacy_full_day_leave_and_all_r1_to_r8_rules_intact(hourly_env):
    client, db_file, _ = hourly_env
    emp_headers = _login(client, _get_username_for_employee(db_file, "NV013"))
    hr_headers = _login(client, "hr@company.vn")

    conn = get_connection(db_file)
    try:
        # All seeded legacy leaves must have leave_unit = 'full_day' and NULL hourly columns
        legacy_rows = conn.execute("SELECT * FROM leave_requests").fetchall()
        assert len(legacy_rows) > 0
        for row in legacy_rows:
            assert row["leave_unit"] == "full_day"
            assert row["start_time"] is None
            assert row["end_time"] is None
            assert row["leave_hours"] is None

        # All 8 R1-R8 rules must still trigger cleanly on seeded data
        scan = run_anomaly_scan(conn, period=None)
        for code in ["R1", "R2", "R3", "R4", "R5", "R6", "R7", "R8"]:
            assert scan["by_rule"][code] >= 1, f"Existing rule {code} regressed!"
    finally:
        conn.close()

    # Legacy full-day creation payload (WITHOUT passing leave_unit at all) still works identically
    r_fd = client.post(
        "/api/leaves",
        headers=emp_headers,
        json={
            "leave_type": "annual",
            "from_date": "2026-12-21",
            "to_date": "2026-12-22",
            "reason": "Nghỉ phép nguyên ngày truyền thống",
        },
    )
    assert r_fd.status_code == 201, r_fd.text
    fd_req = r_fd.json()["request"]
    assert fd_req["leave_unit"] == "full_day"
    assert fd_req["leave_days"] == 2.0
    assert fd_req["leave_hours"] is None

    # Approving full-day leave still syncs weekdays as 'on_leave'
    assert client.post(
        f"/api/leaves/{fd_req['request_id']}/review",
        headers=hr_headers,
        json={"decision": "approved", "decision_note": "Đồng ý nghỉ nguyên ngày"},
    ).status_code == 200

    conn = get_connection(db_file)
    try:
        synced = conn.execute(
            "SELECT work_date, status FROM attendance WHERE employee_id = 'NV013' AND work_date IN ('2026-12-21', '2026-12-22') ORDER BY work_date"
        ).fetchall()
        assert len(synced) == 2
        assert all(r["status"] == "on_leave" for r in synced)
    finally:
        conn.close()
