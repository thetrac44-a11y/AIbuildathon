from __future__ import annotations

import logging
from pathlib import Path
from fastapi.testclient import TestClient
import pytest

from app.core.security import REVOKED_JTIS, get_db_dependency
from app.db.connection import SCHEMA_POSTGRES_PATH, get_connection
from app.db.migrations import ensure_notifications_schema
from app.db.seed import DEV_DEFAULT_PASSWORD, seed_database
from app.main import app
from app.services import notification_service


@pytest.fixture()
def sprint3_env(tmp_path: Path):
    db_file = tmp_path / "sprint3_notifications.db"
    seed_database(db_path=db_file, reset=True)
    REVOKED_JTIS.clear()

    def _override_db():
        c = get_connection(db_file, readonly=False)
        try:
            yield c
        finally:
            c.close()

    app.dependency_overrides[get_db_dependency] = _override_db
    with TestClient(app) as client:
        yield client, db_file
    app.dependency_overrides.clear()


def _login(client: TestClient, username: str) -> dict[str, str]:
    resp = client.post("/api/auth/login", json={"username": username, "password": DEV_DEFAULT_PASSWORD})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def _get_user_id_by_username(db_file: Path, username: str) -> str:
    conn = get_connection(db_file, readonly=False)
    try:
        row = conn.execute("SELECT user_id FROM users WHERE LOWER(username) = LOWER(?)", (username,)).fetchone()
        assert row is not None, f"Missing seeded user {username}"
        return str(row["user_id"])
    finally:
        conn.close()


# =============================================================================
# 1. UNIT & CORE API TESTS: CREATE, DEDUP, PAGINATION, MARK-READ, READ-ALL
# =============================================================================

def test_create_dedup_pagination_mark_read_and_read_all(sprint3_env):
    client, db_file = sprint3_env
    emp_hdr = _login(client, "nv007@company.vn")
    emp_uid = _get_user_id_by_username(db_file, "nv007@company.vn")
    hr_hdr = _login(client, "hr@company.vn")

    conn = get_connection(db_file, readonly=False)
    try:
        # 1. Create with dedup_key -> second identical call MUST be deduplicated (returns None, 0 dup rows)
        nid1 = notification_service.create_notification(
            conn,
            recipient_user_id=emp_uid,
            event_type="leave_approved",
            title="Thông báo 1",
            message="Nội dung 1",
            link_path="/leaves?request_id=1",
            entity_type="leave_request",
            entity_id="1",
            dedup_key=f"test_dedup:1:{emp_uid}",
            commit=True,
        )
        nid1_dup = notification_service.create_notification(
            conn,
            recipient_user_id=emp_uid,
            event_type="leave_approved",
            title="Thông báo 1 (retry)",
            message="Nội dung 1 retry",
            link_path="/leaves?request_id=1",
            entity_type="leave_request",
            entity_id="1",
            dedup_key=f"test_dedup:1:{emp_uid}",
            commit=True,
        )
        assert nid1 is not None
        assert nid1_dup is None

        # Create 4 more notifications so pagination & newest-first sorting are verifiable
        created_ids = [nid1]
        for idx in range(2, 6):
            nid = notification_service.create_notification(
                conn,
                recipient_user_id=emp_uid,
                event_type="attendance_updated",
                title=f"Thông báo {idx}",
                message=f"Nội dung {idx}",
                link_path="/attendance",
                entity_type="attendance",
                entity_id=str(idx),
                dedup_key=f"test_dedup:{idx}:{emp_uid}",
                commit=True,
            )
            assert nid is not None
            created_ids.append(nid)
    finally:
        conn.close()

    # Unread count matches 5 for employee, 0 for unrelated HR
    r_cnt_emp = client.get("/api/notifications/unread-count", headers=emp_hdr)
    assert r_cnt_emp.status_code == 200
    assert r_cnt_emp.json() == {"unread_count": 5}

    r_cnt_hr = client.get("/api/notifications/unread-count", headers=hr_hdr)
    assert r_cnt_hr.status_code == 200
    assert r_cnt_hr.json() == {"unread_count": 0}

    # Pagination page 1 (page_size=2) -> newest first (id 5, id 4)
    p1 = client.get("/api/notifications?page=1&page_size=2", headers=emp_hdr)
    assert p1.status_code == 200
    body1 = p1.json()
    assert body1["total"] == 5
    assert body1["unread_count"] == 5
    assert body1["total_pages"] == 3
    assert body1["has_more"] is True
    assert [it["id"] for it in body1["items"]] == [created_ids[4], created_ids[3]]

    # Contract fields check
    first = body1["items"][0]
    for required_key in (
        "id",
        "recipient_user_id",
        "event_type",
        "title",
        "message",
        "link_path",
        "entity_type",
        "entity_id",
        "is_read",
        "created_at",
    ):
        assert required_key in first
    assert first["recipient_user_id"] == emp_uid
    assert first["is_read"] is False

    # Page 3 has remaining 1 item and has_more = False
    p3 = client.get("/api/notifications?page=3&page_size=2", headers=emp_hdr)
    assert p3.status_code == 200
    assert p3.json()["has_more"] is False
    assert [it["id"] for it in p3.json()["items"]] == [created_ids[0]]

    # Mark single notification read
    r_read = client.patch(f"/api/notifications/{created_ids[4]}/read", headers=emp_hdr)
    assert r_read.status_code == 200, r_read.text
    assert r_read.json()["notification"]["is_read"] is True
    assert r_read.json()["notification"]["read_at"] is not None
    assert r_read.json()["unread_count"] == 4

    # Non-existent notification -> 404
    r_404 = client.patch("/api/notifications/999999/read", headers=emp_hdr)
    assert r_404.status_code == 404

    # Unread-only filter returns 4 items
    r_unread = client.get("/api/notifications?unread_only=true&page_size=10", headers=emp_hdr)
    assert r_unread.status_code == 200
    assert r_unread.json()["total"] == 4
    assert all(not it["is_read"] for it in r_unread.json()["items"])

    # Mark all read -> updates remaining 4, unread_count becomes 0
    r_all = client.post("/api/notifications/read-all", headers=emp_hdr)
    assert r_all.status_code == 200
    assert r_all.json() == {"status": "ok", "updated_count": 4, "unread_count": 0}
    assert client.get("/api/notifications/unread-count", headers=emp_hdr).json() == {"unread_count": 0}


# =============================================================================
# 2. 5-ROLE RBAC ISOLATION & ANTI-RECIPIENT-OVERRIDE (ADMIN CANNOT READ OTHERS)
# =============================================================================

def test_five_role_isolation_and_admin_cannot_read_other_users_notifications(sprint3_env):
    client, db_file = sprint3_env
    role_accounts = {
        "employee": "nv007@company.vn",
        "manager": "manager.sales@company.vn",
        "hr": "hr@company.vn",
        "executive": "director@company.vn",
        "admin": "admin@company.vn",
    }
    headers = {role: _login(client, uname) for role, uname in role_accounts.items()}
    uids = {role: _get_user_id_by_username(db_file, uname) for role, uname in role_accounts.items()}

    # Insert exactly 1 private notification per role
    notif_ids: dict[str, int] = {}
    conn = get_connection(db_file, readonly=False)
    try:
        for role, uid in uids.items():
            nid = notification_service.create_notification(
                conn,
                recipient_user_id=uid,
                event_type="account_created",
                title=f"Private notice for {role}",
                message=f"Only {role} ({uid}) may read this",
                link_path="/profile",
                entity_type="user",
                entity_id=uid,
                dedup_key=f"role_iso:{role}:{uid}",
                commit=True,
            )
            assert nid is not None
            notif_ids[role] = nid
    finally:
        conn.close()

    # Each of the 5 roles sees ONLY its own notification
    for role, hdr in headers.items():
        res = client.get("/api/notifications", headers=hdr)
        assert res.status_code == 200
        body = res.json()
        assert body["total"] == 1
        assert body["items"][0]["id"] == notif_ids[role]
        assert body["items"][0]["recipient_user_id"] == uids[role]

        # Passing arbitrary recipient_user_id or user_id query params MUST be rejected (403)
        other_uid = uids["employee" if role != "employee" else "hr"]
        for bad_param in ("recipient_user_id", "user_id", "recipient_id"):
            r_list_bad = client.get(f"/api/notifications?{bad_param}={other_uid}", headers=hdr)
            assert r_list_bad.status_code == 403, f"{role} bypassed {bad_param} on list"
            r_cnt_bad = client.get(f"/api/notifications/unread-count?{bad_param}={other_uid}", headers=hdr)
            assert r_cnt_bad.status_code == 403, f"{role} bypassed {bad_param} on unread-count"

        # Trying to mark ANOTHER user's notification as read MUST return 403 (INCLUDING Admin!)
        for other_role, other_nid in notif_ids.items():
            if other_role == role:
                continue
            r_hijack = client.patch(f"/api/notifications/{other_nid}/read", headers=hdr)
            assert r_hijack.status_code == 403, f"{role} illegally marked {other_role}'s notification read!"

    # Admin calling read-all MUST NOT mark Employee/Manager/HR/Executive notifications read
    r_admin_all = client.post("/api/notifications/read-all", headers=headers["admin"])
    assert r_admin_all.status_code == 200
    assert r_admin_all.json()["updated_count"] == 1
    for non_admin in ("employee", "manager", "hr", "executive"):
        assert client.get("/api/notifications/unread-count", headers=headers[non_admin]).json() == {"unread_count": 1}


# =============================================================================
# 3. INTEGRATION: LEAVE MATRIX (A, B, C, D)
# =============================================================================

def test_leave_lifecycle_notifications_matrix_a_b_c_d(sprint3_env):
    client, db_file = sprint3_env
    emp_hdr = _login(client, "nv007@company.vn")  # NV007 (DEPT_SALES, manager NV001)
    mgr_sales_hdr = _login(client, "manager.sales@company.vn")  # NV001 (DEPT_SALES)
    mgr_tech_hdr = _login(client, "manager.tech@company.vn")  # NV003 (DEPT_TECH)
    hr_hdr = _login(client, "hr@company.vn")  # NV002
    hr2_hdr = _login(client, "hr2@company.vn")  # NV006
    exec_hdr = _login(client, "director@company.vn")  # NV079
    admin_hdr = _login(client, "admin@company.vn")  # NV080

    # --- MATRIX A: Employee creates leave -> Direct Manager (NV001) + active HR (NV002, NV006) ---
    r_create = client.post(
        "/api/leaves",
        headers=emp_hdr,
        json={
            "leave_type": "personal",
            "from_date": "2026-12-01",
            "to_date": "2026-12-02",
            "reason": "Giải quyết việc gia đình",
        },
    )
    assert r_create.status_code == 201, r_create.text
    req_id_a = r_create.json()["request"]["request_id"]

    for expected_hdr in (mgr_sales_hdr, hr_hdr, hr2_hdr):
        items = client.get("/api/notifications", headers=expected_hdr).json()["items"]
        matched = [n for n in items if n["event_type"] == "leave_created" and n["entity_id"] == str(req_id_a)]
        assert len(matched) == 1
        assert matched[0]["link_path"] == f"/leaves?request_id={req_id_a}"

    # Foreign dept manager, Employee self, Executive (non-exec leave), Admin MUST NOT receive Matrix A
    for excluded_hdr in (mgr_tech_hdr, emp_hdr, exec_hdr, admin_hdr):
        items = client.get("/api/notifications", headers=excluded_hdr).json()["items"]
        assert not any(n["entity_id"] == str(req_id_a) for n in items)

    # --- MATRIX C (HR approves department employee's leave) -> Requester + Department Manager ---
    r_approve = client.post(
        f"/api/leaves/{req_id_a}/review",
        headers=hr_hdr,
        json={"decision": "approved", "decision_note": "HR phê duyệt thay"},
    )
    assert r_approve.status_code == 200, r_approve.text

    emp_notifs = client.get("/api/notifications", headers=emp_hdr).json()["items"]
    assert any(n["event_type"] == "leave_approved" and n["entity_id"] == str(req_id_a) for n in emp_notifs)
    mgr_notifs = client.get("/api/notifications", headers=mgr_sales_hdr).json()["items"]
    assert any(n["event_type"] == "leave_approved" and n["entity_id"] == str(req_id_a) for n in mgr_notifs)

    # --- MATRIX C (Manager rejects employee's leave) -> Requester receives leave_rejected ---
    r_create2 = client.post(
        "/api/leaves",
        headers=emp_hdr,
        json={
            "leave_type": "personal",
            "from_date": "2026-12-08",
            "to_date": "2026-12-08",
            "reason": "Xin nghỉ 1 ngày",
        },
    )
    assert r_create2.status_code == 201
    req_id_rej = r_create2.json()["request"]["request_id"]
    r_reject = client.post(
        f"/api/leaves/{req_id_rej}/review",
        headers=mgr_sales_hdr,
        json={"decision": "rejected", "decision_note": "Cao điểm bàn giao dự án"},
    )
    assert r_reject.status_code == 200
    emp_notifs2 = client.get("/api/notifications", headers=emp_hdr).json()["items"]
    rej_match = [n for n in emp_notifs2 if n["event_type"] == "leave_rejected" and n["entity_id"] == str(req_id_rej)]
    assert len(rej_match) == 1
    assert "Cao điểm bàn giao dự án" in rej_match[0]["message"]

    # --- MATRIX D: Employee cancels pending leave -> Direct Manager + active HR ---
    r_create3 = client.post(
        "/api/leaves",
        headers=emp_hdr,
        json={
            "leave_type": "personal",
            "from_date": "2026-12-15",
            "to_date": "2026-12-15",
            "reason": "Dự kiến nghỉ nhưng sẽ hủy",
        },
    )
    assert r_create3.status_code == 201
    req_id_cancel = r_create3.json()["request"]["request_id"]

    r_cancel = client.post(f"/api/leaves/{req_id_cancel}/cancel", headers=emp_hdr)
    assert r_cancel.status_code == 200

    for expected_hdr in (mgr_sales_hdr, hr_hdr, hr2_hdr):
        items = client.get("/api/notifications", headers=expected_hdr).json()["items"]
        assert any(n["event_type"] == "leave_cancelled" and n["entity_id"] == str(req_id_cancel) for n in items)
    assert not any(
        n["entity_id"] == str(req_id_cancel) and n["event_type"] == "leave_cancelled"
        for n in client.get("/api/notifications", headers=mgr_tech_hdr).json()["items"]
    )

    # --- MATRIX B: Manager creates leave with requires_executive_approval=True -> HR + Executive ---
    r_mgr_exec = client.post(
        "/api/leaves",
        headers=mgr_sales_hdr,
        json={
            "leave_type": "annual",
            "from_date": "2026-12-21",
            "to_date": "2026-12-22",
            "reason": "Nghỉ phép Trưởng phòng cần duyệt cấp cao",
            "requires_executive_approval": True,
        },
    )
    assert r_mgr_exec.status_code == 201, r_mgr_exec.text
    req_id_b = r_mgr_exec.json()["request"]["request_id"]

    for expected_hdr in (hr_hdr, hr2_hdr, exec_hdr):
        items = client.get("/api/notifications", headers=expected_hdr).json()["items"]
        assert any(n["event_type"] == "leave_created" and n["entity_id"] == str(req_id_b) for n in items)
    # Manager does not notify self and Admin does not receive leave alerts
    for excluded_hdr in (mgr_sales_hdr, admin_hdr):
        items = client.get("/api/notifications", headers=excluded_hdr).json()["items"]
        assert not any(n["entity_id"] == str(req_id_b) for n in items)


# =============================================================================
# 4. INTEGRATION: ANOMALY DETECTION R1-R8 (MATRIX E) + NO DUPLICATES ON RESCAN
# =============================================================================

def test_anomaly_detection_notifications_matrix_e_and_idempotency(sprint3_env):
    client, db_file = sprint3_env
    emp_hdr = _login(client, "nv007@company.vn")  # NV007 (DEPT_SALES)
    mgr_sales_hdr = _login(client, "manager.sales@company.vn")  # NV001 (DEPT_SALES)
    mgr_tech_hdr = _login(client, "manager.tech@company.vn")  # NV003 (DEPT_TECH)
    hr_hdr = _login(client, "hr@company.vn")
    exec_hdr = _login(client, "director@company.vn")
    admin_hdr = _login(client, "admin@company.vn")

    # Clear existing anomalies for period 2026-10 so a fresh scan inserts R1-R8 (incl. R5 & high severity)
    conn = get_connection(db_file, readonly=False)
    try:
        conn.execute("DELETE FROM anomalies WHERE period = '2026-10'")
        conn.commit()
    finally:
        conn.close()

    r_scan1 = client.post("/api/anomalies/scan?period=2026-10", headers=hr_hdr)
    assert r_scan1.status_code == 200, r_scan1.text
    assert r_scan1.json()["inserted"] > 0

    # HR receives notifications for all newly inserted anomalies
    hr_notifs = client.get("/api/notifications?page_size=100", headers=hr_hdr).json()["items"]
    anom_hr = [n for n in hr_notifs if n["event_type"] == "anomaly_detected"]
    assert len(anom_hr) == r_scan1.json()["inserted"]
    assert all(n["link_path"].startswith("/anomalies/") for n in anom_hr)

    # Executive receives ONLY high-severity or R5 anomalies!
    exec_notifs = client.get("/api/notifications?page_size=100", headers=exec_hdr).json()["items"]
    anom_exec = [n for n in exec_notifs if n["event_type"] == "anomaly_detected"]
    assert len(anom_exec) > 0
    assert all(("Mức Cao" in n["title"] or "R5" in n["title"]) for n in anom_exec)

    # Admin receives ZERO business anomaly notifications
    admin_notifs = client.get("/api/notifications?page_size=100", headers=admin_hdr).json()["items"]
    assert not any(n["event_type"] == "anomaly_detected" for n in admin_notifs)

    # Verify manager scoping: sales manager only gets DEPT_SALES anomalies, tech manager only DEPT_TECH
    conn = get_connection(db_file, readonly=False)
    try:
        dept_map = {
            str(r["anomaly_id"]): r["department_id"]
            for r in conn.execute("SELECT anomaly_id, department_id FROM v_anomalies WHERE period = '2026-10'").fetchall()
        }
    finally:
        conn.close()

    sales_mgr_notifs = [
        n for n in client.get("/api/notifications?page_size=100", headers=mgr_sales_hdr).json()["items"]
        if n["event_type"] == "anomaly_detected"
    ]
    assert all(dept_map.get(n["entity_id"]) == "DEPT_SALES" for n in sales_mgr_notifs)

    tech_mgr_notifs = [
        n for n in client.get("/api/notifications?page_size=100", headers=mgr_tech_hdr).json()["items"]
        if n["event_type"] == "anomaly_detected"
    ]
    assert all(dept_map.get(n["entity_id"]) == "DEPT_TECH" for n in tech_mgr_notifs)

    # Also verify Employee (NV007) receives employee-scoped anomaly when triggered
    emp_notifs = [
        n for n in client.get("/api/notifications?page_size=100", headers=emp_hdr).json()["items"]
        if n["event_type"] == "anomaly_detected"
    ]
    conn = get_connection(db_file, readonly=False)
    try:
        nv007_anoms = {
            str(r["anomaly_id"])
            for r in conn.execute(
                "SELECT anomaly_id FROM anomalies WHERE period = '2026-10' AND scope_type = 'employee' AND employee_id = 'NV007'"
            ).fetchall()
        }
    finally:
        conn.close()
    assert {n["entity_id"] for n in emp_notifs} == nv007_anoms

    # Re-running scan (retry) MUST NOT create duplicate notifications
    hr_count_before = client.get("/api/notifications/unread-count", headers=hr_hdr).json()["unread_count"]
    r_scan2 = client.post("/api/anomalies/scan?period=2026-10", headers=hr_hdr)
    assert r_scan2.status_code == 200
    assert r_scan2.json()["inserted"] == 0
    hr_count_after = client.get("/api/notifications/unread-count", headers=hr_hdr).json()["unread_count"]
    assert hr_count_after == hr_count_before


# =============================================================================
# 5. INTEGRATION: ACCOUNT CREATION & ATTENDANCE ADJUSTMENT (MATRIX F)
# =============================================================================

def test_account_creation_and_attendance_update_notifications_matrix_f(sprint3_env):
    client, db_file = sprint3_env
    hr_hdr = _login(client, "hr@company.vn")
    hr2_hdr = _login(client, "hr2@company.vn")
    admin_hdr = _login(client, "admin@company.vn")
    emp_hdr = _login(client, "nv007@company.vn")
    mgr_sales_hdr = _login(client, "manager.sales@company.vn")

    # 1. Create new employee (no account yet) then create account via HR
    r_emp = client.post(
        "/api/employees",
        headers=hr_hdr,
        json={
            "full_name": "Ngô Minh Thư",
            "department_id": "DEPT_SALES",
            "position": "Chuyên viên Kinh doanh",
            "manager_id": "NV001",
            "start_date": "2026-11-01",
            "annual_leave_balance": 12,
            "role": "employee",
            "email": "ngo.minh.thu@company.vn",
        },
    )
    assert r_emp.status_code == 201, r_emp.text
    new_emp_id = r_emp.json()["employee_id"]

    r_acc = client.post(
        "/api/accounts",
        headers=hr_hdr,
        json={
            "username": "ngo.minh.thu@company.vn",
            "employee_id": new_emp_id,
            "password": DEV_DEFAULT_PASSWORD,
            "role": "employee",
            "must_change_password": False,
        },
    )
    assert r_acc.status_code == 201, r_acc.text
    new_uid = r_acc.json()["user_id"]

    # New employee account receives welcome notification (/profile)
    new_emp_hdr = _login(client, "ngo.minh.thu@company.vn")
    new_notifs = client.get("/api/notifications", headers=new_emp_hdr).json()["items"]
    assert any(n["event_type"] == "account_created" and n["link_path"] == "/profile" for n in new_notifs)

    # Admin + other active HR (hr2) receive account_created (/admin/accounts)
    for oversight_hdr in (admin_hdr, hr2_hdr):
        items = client.get("/api/notifications", headers=oversight_hdr).json()["items"]
        assert any(
            n["event_type"] == "account_created"
            and n["entity_id"] == new_uid
            and n["link_path"] == "/admin/accounts"
            for n in items
        )

    # 2. Direct attendance editing is blocked (403 immutable); instead HR requests explanation on NV007 anomaly
    att_rows = client.get("/api/attendance?period=2026-10&search=NV007&page_size=5", headers=hr_hdr).json()["items"]
    target_att = next(r for r in att_rows if r["status"] == "present")
    att_id = target_att["id"]
    work_date = target_att["work_date"]

    r_adj = client.patch(
        f"/api/attendance/{att_id}",
        headers=hr_hdr,
        json={
            "check_in": f"{work_date} 08:25:00",
            "check_out": f"{work_date} 17:35:00",
            "status": "present",
            "reason": "Thử chỉnh sửa bản ghi gốc bị chặn",
        },
    )
    assert r_adj.status_code == 403, r_adj.text

    # Create/pick an employee anomaly for NV007 and trigger explanation request & submission notifications
    conn = get_connection(db_file, readonly=False)
    try:
        cur = conn.execute(
            """
            INSERT INTO anomalies (
                period, scope_type, employee_id, department_id, rule_code, anomaly_type,
                severity, evidence, explanation, review_status, dedup_key
            ) VALUES ('2026-10', 'employee', 'NV007', 'DEPT_SALES', 'R1', 'late_repeated',
                      'medium', '{}', 'NV007 đi muộn kiểm thử thông báo', 'open', 'notif-test-r1-nv007')
            """
        )
        anom_id = int(cur.lastrowid)
        conn.commit()
    finally:
        conn.close()

    r_req = client.post(
        f"/api/anomalies/{anom_id}/request-explanation",
        headers=hr_hdr,
        json={"request_note": "Vui lòng giải trình lý do chấm công muộn."},
    )
    assert r_req.status_code == 200, r_req.text

    emp_notifs = client.get("/api/notifications", headers=emp_hdr).json()["items"]
    assert any(
        n["event_type"] == "anomaly_explanation_requested"
        and n["entity_id"] == str(anom_id)
        and n["link_path"] == "/anomalies"
        for n in emp_notifs
    )

    r_sub = client.post(
        f"/api/anomalies/{anom_id}/explanation",
        headers=emp_hdr,
        json={"explanation": "Em đi gặp khách hàng đầu giờ sáng theo lịch phòng Kinh doanh."},
    )
    assert r_sub.status_code == 200, r_sub.text

    # HR2 and Sales Manager (NV001) receive anomaly_explanation_submitted; Technical Admin does NOT
    for expected_hdr in (hr2_hdr, mgr_sales_hdr):
        items = client.get("/api/notifications", headers=expected_hdr).json()["items"]
        assert any(
            n["event_type"] == "anomaly_explanation_submitted"
            and n["entity_id"] == str(anom_id)
            and n["link_path"] == "/anomalies"
            for n in items
        )

    admin_expl = [
        n for n in client.get("/api/notifications", headers=admin_hdr).json()["items"]
        if n["event_type"] in ("anomaly_explanation_requested", "anomaly_explanation_submitted", "attendance_updated")
    ]
    assert len(admin_expl) == 0


# =============================================================================
# 6. FAULT ISOLATION (NO BUSINESS ROLLBACK ON NOTIFICATION FAILURE) & RLS CHECK
# =============================================================================

def test_notification_failure_logs_error_and_never_rolls_back_business_transactions(
    sprint3_env, monkeypatch, caplog
):
    client, db_file = sprint3_env
    emp_hdr = _login(client, "nv007@company.vn")
    hr_hdr = _login(client, "hr@company.vn")

    def _boom(*args, **kwargs):
        raise RuntimeError("Simulated notification channel outage")

    monkeypatch.setattr(notification_service, "create_notifications_bulk", _boom)

    # 1. Leave submission MUST still succeed and remain committed even when notification fails
    with caplog.at_level(logging.ERROR, logger="app.services.notification_service"):
        r_leave = client.post(
            "/api/leaves",
            headers=emp_hdr,
            json={
                "leave_type": "personal",
                "from_date": "2026-12-28",
                "to_date": "2026-12-28",
                "reason": "Kiểm thử lỗi thông báo không rollback đơn nghỉ",
            },
        )
    assert r_leave.status_code == 201, r_leave.text
    req_id = r_leave.json()["request"]["request_id"]
    assert any("Failed to dispatch notifications" in rec.message for rec in caplog.records)

    # Verify leave request persisted in DB
    r_get = client.get(f"/api/leaves/{req_id}", headers=emp_hdr)
    assert r_get.status_code == 200
    assert r_get.json()["request"]["status"] == "pending"

    # 2. Anomaly explanation request MUST also succeed and remain committed even when notification fails
    conn = get_connection(db_file, readonly=False)
    try:
        cur = conn.execute(
            """
            INSERT INTO anomalies (
                period, scope_type, employee_id, department_id, rule_code, anomaly_type,
                severity, evidence, explanation, review_status, dedup_key
            ) VALUES ('2026-10', 'employee', 'NV007', 'DEPT_SALES', 'R2', 'missing_punch',
                      'medium', '{}', 'NV007 thiếu checkout kiểm thử fault isolation', 'open', 'notif-test-r2-nv007')
            """
        )
        anom_id = int(cur.lastrowid)
        conn.commit()
    finally:
        conn.close()

    caplog.clear()
    with caplog.at_level(logging.ERROR, logger="app.services.notification_service"):
        r_req = client.post(
            f"/api/anomalies/{anom_id}/request-explanation",
            headers=hr_hdr,
            json={"request_note": "Kiểm thử lỗi thông báo không rollback yêu cầu giải trình"},
        )
    assert r_req.status_code == 200, r_req.text
    assert r_req.json()["workflow_status"] == "WAITING_EMPLOYEE"
    assert any("Failed to dispatch notifications" in rec.message for rec in caplog.records)


def test_rls_and_indexes_defined_for_postgres_and_sqlite(tmp_path: Path):
    # Verify PostgreSQL schema enforces owner-only RLS without Admin cross-user read bypass
    pg_sql = SCHEMA_POSTGRES_PATH.read_text(encoding="utf-8")
    assert "ALTER TABLE public.notifications ENABLE ROW LEVEL SECURITY;" in pg_sql
    assert "CREATE POLICY notifications_select_own" in pg_sql
    assert "CREATE POLICY notifications_update_own" in pg_sql
    assert "current_setting('app.current_user_id', true)" in pg_sql
    assert "idx_notifications_user_created" in pg_sql
    assert "idx_notifications_user_unread" in pg_sql
    assert "idx_notifications_dedup_key" in pg_sql
    # Ensure no admin bypass expression inside notifications policies
    notif_policy_section = pg_sql[pg_sql.index("CREATE POLICY notifications_select_own") : pg_sql.index("ALTER TABLE public.company_documents")]
    assert "admin" not in notif_policy_section.lower()

    # Verify idempotent SQLite migration adds table & all 3 indexes cleanly
    db_file = tmp_path / "rls_sqlite_check.db"
    seed_database(db_path=db_file, reset=True)
    conn = get_connection(db_file, readonly=False)
    try:
        res = ensure_notifications_schema(conn)
        assert res["engine"] == "sqlite"
        idx_names = {
            r["name"]
            for r in conn.execute("PRAGMA index_list(notifications)").fetchall()
        }
        assert "idx_notifications_user_created" in idx_names
        assert "idx_notifications_user_unread" in idx_names
        assert "idx_notifications_dedup_key" in idx_names
    finally:
        conn.close()
