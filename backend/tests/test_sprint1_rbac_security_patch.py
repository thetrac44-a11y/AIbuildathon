from __future__ import annotations

import json
from pathlib import Path
from fastapi.testclient import TestClient
import pytest

from app.core.config import settings
from app.core.security import REVOKED_JTIS, get_db_dependency
from app.db.connection import get_connection
from app.db.seed import DEV_DEFAULT_PASSWORD, seed_database
from app.main import app
from app.services.anomaly_service import run_anomaly_scan


@pytest.fixture()
def sprint1_env(tmp_path: Path):
    db_file = tmp_path / "sprint1_rbac_patch.db"
    seed_database(db_path=db_file, reset=True)
    conn = get_connection(db_file, readonly=False)
    run_anomaly_scan(conn, period=None)
    conn.close()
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


def _set_role_permissions(client: TestClient, admin_headers: dict[str, str], role_code: str, perms: list[str]) -> None:
    resp = client.patch(
        f"/api/rbac/roles/{role_code}/permissions",
        headers=admin_headers,
        json={"permissions": sorted(set(perms))},
    )
    assert resp.status_code == 200, resp.text


# =============================================================================
# BUG-01: EMPLOYEE SELF VS OTHER + PERMISSION REVOCATION + ROLE CEILING
# =============================================================================

def test_bug01_employee_profile_access_and_revocation(sprint1_env):
    client, _ = sprint1_env
    admin = _login(client, "admin@company.vn")
    emp = _login(client, "nv007@company.vn")

    # Employee reads own profile: PASS
    own = client.get("/api/employees/NV007", headers=emp)
    assert own.status_code == 200
    assert own.json()["employee_id"] == "NV007"

    # Employee reads another employee (existing & non-existent): blocked 403 (zero oracle)
    assert client.get("/api/employees/NV015", headers=emp).status_code == 403
    assert client.get("/api/employees/NV999", headers=emp).status_code == 403

    # Even if Admin misassigns employee.read.all to employee, role ∩ permissions caps at self
    _set_role_permissions(client, admin, "employee", ["profile.read.self", "employee.read.all"])
    assert client.get("/api/employees/NV015", headers=emp).status_code == 403
    assert client.get("/api/employees", headers=emp).status_code == 403
    assert client.get("/api/employees/NV007", headers=emp).status_code == 200

    # Revoking all permissions blocks even self-read on /api/employees/{id} and all domain APIs
    _set_role_permissions(client, admin, "employee", [])
    assert client.get("/api/employees/NV007", headers=emp).status_code == 403
    assert client.get("/api/attendance?period=2026-10", headers=emp).status_code == 403
    assert client.get("/api/leaves", headers=emp).status_code == 403
    assert client.get("/api/anomalies", headers=emp).status_code == 403


# =============================================================================
# BUG-01: MANAGER /api/employees/{id} PERMISSION + allow_manager_employee_read
# =============================================================================

def test_bug01_manager_employee_detail_enforces_permission_and_flag(sprint1_env, monkeypatch):
    client, _ = sprint1_env
    admin = _login(client, "admin@company.vn")
    mgr = _login(client, "manager.sales@company.vn")  # NV001 in DEPT_SALES

    # Manager reads own department employee: PASS; foreign dept employee: 403
    assert client.get("/api/employees/NV007", headers=mgr).status_code == 200
    assert client.get("/api/employees/NV023", headers=mgr).status_code == 403

    # When allow_manager_employee_read = False: reading subordinate NV007 MUST be blocked (403); self NV001 still 200
    monkeypatch.setattr(settings, "allow_manager_employee_read", False)
    assert client.get("/api/employees/NV007", headers=mgr).status_code == 403
    assert client.get("/api/employees", headers=mgr).status_code == 403
    assert client.get("/api/employees/NV001", headers=mgr).status_code == 200
    monkeypatch.setattr(settings, "allow_manager_employee_read", True)

    # When Admin revokes employee.read.department from manager: reading subordinate NV007 MUST be blocked (403)
    roles = client.get("/api/rbac/roles", headers=admin).json()["items"]
    mgr_perms = next(r["permissions"] for r in roles if r["role_code"] == "manager")
    _set_role_permissions(client, admin, "manager", [p for p in mgr_perms if p != "employee.read.department"])
    assert client.get("/api/employees/NV007", headers=mgr).status_code == 403
    assert client.get("/api/employees", headers=mgr).status_code == 403
    assert client.get("/api/employees/NV001", headers=mgr).status_code == 200


# =============================================================================
# BUG-01: DYNAMIC PERMISSION NARROWING (role ∩ permissions) ACROSS ALL 4 APIS
# =============================================================================

def test_bug01_dynamic_scope_narrowing_for_hr_executive_and_manager(sprint1_env):
    client, db_file = sprint1_env
    admin = _login(client, "admin@company.vn")
    hr = _login(client, "hr@company.vn")  # NV002 in DEPT_HR
    exe = _login(client, "director@company.vn")  # NV079 in DEPT_OPS
    mgr = _login(client, "manager.sales@company.vn")  # NV001 in DEPT_SALES

    conn = get_connection(db_file, readonly=True)
    try:
        sales_att_id = conn.execute(
            "SELECT id FROM v_attendance_daily WHERE department_id = 'DEPT_SALES' AND employee_id = 'NV007' LIMIT 1"
        ).fetchone()["id"]
        hr_other_att_id = conn.execute(
            "SELECT id FROM v_attendance_daily WHERE employee_id = 'NV006' LIMIT 1"
        ).fetchone()["id"]
        sales_leave_id = conn.execute(
            "SELECT request_id FROM v_leave_requests WHERE department_id = 'DEPT_SALES' LIMIT 1"
        ).fetchone()["request_id"]
        sales_anom_id = conn.execute(
            "SELECT anomaly_id FROM v_anomalies WHERE department_id = 'DEPT_SALES' LIMIT 1"
        ).fetchone()["anomaly_id"]
        sales_r5_id = conn.execute(
            "SELECT anomaly_id FROM v_anomalies WHERE department_id = 'DEPT_SALES' AND scope_type = 'department' LIMIT 1"
        ).fetchone()["anomaly_id"]
    finally:
        conn.close()

    # Baseline HR & Executive company-wide read: PASS
    assert client.get("/api/employees", headers=hr).json()["total"] == 80
    assert client.get("/api/employees", headers=exe).json()["total"] == 80
    assert client.get(f"/api/attendance/{sales_att_id}", headers=hr).status_code == 200
    assert client.get(f"/api/attendance/{sales_att_id}", headers=exe).status_code == 200

    # --- 1. Narrow HR from *.read.all -> *.read.department ---
    _set_role_permissions(
        client,
        admin,
        "hr",
        [
            "profile.read.self",
            "employee.read.department",
            "attendance.read.department",
            "leave.read.department",
            "anomaly.read.department",
        ],
    )
    hr_emps = client.get("/api/employees", headers=hr)
    assert hr_emps.status_code == 200
    assert hr_emps.json()["total"] > 0
    assert all(e["department_id"] == "DEPT_HR" for e in hr_emps.json()["items"])
    assert client.get("/api/employees?department_id=DEPT_SALES", headers=hr).status_code == 403
    assert client.get("/api/employees/NV007", headers=hr).status_code == 403  # DEPT_SALES
    assert client.get("/api/employees/NV006", headers=hr).status_code == 200  # DEPT_HR

    hr_att = client.get("/api/attendance?period=2026-10", headers=hr)
    assert hr_att.status_code == 200
    assert all(r["department_id"] == "DEPT_HR" for r in hr_att.json()["items"])
    assert client.get("/api/attendance?period=2026-10&department_id=DEPT_SALES", headers=hr).status_code == 403
    assert client.get(f"/api/attendance/{sales_att_id}", headers=hr).status_code == 403
    assert client.get(f"/api/attendance/{hr_other_att_id}", headers=hr).status_code == 200

    hr_lv = client.get("/api/leaves", headers=hr)
    assert hr_lv.status_code == 200
    assert all(r["department_id"] == "DEPT_HR" for r in hr_lv.json()["items"])
    assert client.get("/api/leaves?department_id=DEPT_SALES", headers=hr).status_code == 403
    assert client.get(f"/api/leaves/{sales_leave_id}", headers=hr).status_code == 403

    hr_anom = client.get("/api/anomalies", headers=hr)
    assert hr_anom.status_code == 200
    assert all(r["department_id"] == "DEPT_HR" for r in hr_anom.json()["items"])
    assert client.get("/api/anomalies?department_id=DEPT_SALES", headers=hr).status_code == 403
    assert client.get(f"/api/anomalies/{sales_anom_id}", headers=hr).status_code == 403

    # --- 2. Narrow HR further to *.read.self ---
    _set_role_permissions(
        client,
        admin,
        "hr",
        ["profile.read.self", "attendance.read.self", "leave.read.self", "anomaly.read.self"],
    )
    hr_att_self = client.get("/api/attendance?period=2026-10", headers=hr)
    assert hr_att_self.status_code == 200
    assert all(r["employee_id"] == "NV002" for r in hr_att_self.json()["items"])
    assert client.get("/api/attendance?period=2026-10&department_id=DEPT_HR", headers=hr).status_code == 403
    assert client.get(f"/api/attendance/{hr_other_att_id}", headers=hr).status_code == 403

    hr_lv_self = client.get("/api/leaves", headers=hr)
    assert hr_lv_self.status_code == 200
    assert all(r["employee_id"] == "NV002" for r in hr_lv_self.json()["items"])

    hr_anom_self = client.get("/api/anomalies", headers=hr)
    assert hr_anom_self.status_code == 200
    assert all(r["scope_type"] == "employee" and r["employee_id"] == "NV002" for r in hr_anom_self.json()["items"])

    # --- 3. Narrow Executive from *.read.all -> *.read.department (DEPT_OPS) ---
    _set_role_permissions(
        client,
        admin,
        "executive",
        [
            "profile.read.self",
            "employee.read.department",
            "attendance.read.department",
            "leave.read.department",
            "anomaly.read.department",
        ],
    )
    exe_att = client.get("/api/attendance?period=2026-10", headers=exe)
    assert exe_att.status_code == 200
    assert all(r["department_id"] == "DEPT_OPS" for r in exe_att.json()["items"])
    assert client.get("/api/attendance?period=2026-10&department_id=DEPT_SALES", headers=exe).status_code == 403
    assert client.get(f"/api/attendance/{sales_att_id}", headers=exe).status_code == 403
    assert client.get(f"/api/leaves/{sales_leave_id}", headers=exe).status_code == 403
    assert client.get(f"/api/anomalies/{sales_anom_id}", headers=exe).status_code == 403
    assert client.get("/api/employees/NV007", headers=exe).status_code == 403

    # --- 4. Narrow Manager from *.read.department -> *.read.self ---
    _set_role_permissions(
        client,
        admin,
        "manager",
        ["profile.read.self", "attendance.read.self", "leave.read.self", "anomaly.read.self"],
    )
    mgr_att = client.get("/api/attendance?period=2026-10", headers=mgr)
    assert mgr_att.status_code == 200
    assert all(r["employee_id"] == "NV001" for r in mgr_att.json()["items"])
    assert client.get("/api/attendance?period=2026-10&department_id=DEPT_SALES", headers=mgr).status_code == 403
    assert client.get(f"/api/attendance/{sales_att_id}", headers=mgr).status_code == 403
    assert client.get(f"/api/leaves/{sales_leave_id}", headers=mgr).status_code == 403
    # Department R5 anomaly MUST be blocked when Manager is narrowed to anomaly.read.self
    assert client.get(f"/api/anomalies/{sales_r5_id}", headers=mgr).status_code == 403
    mgr_anoms = client.get("/api/anomalies", headers=mgr).json()["items"]
    assert all(a["scope_type"] == "employee" and a["employee_id"] == "NV001" for a in mgr_anoms)


# =============================================================================
# BUG-01: ADMIN TECHNICAL ISOLATION & NO DEFAULT HR BUSINESS WRITE ACCESS
# =============================================================================

def test_bug01_admin_default_hr_write_and_misconfig_blocked(sprint1_env):
    client, _ = sprint1_env
    admin = _login(client, "admin@company.vn")

    # Admin can read own profile via /api/employees/{self}, blocked on others & HR writes by default
    assert client.get("/api/employees/NV080", headers=admin).status_code == 200
    assert client.get("/api/employees/NV007", headers=admin).status_code == 403
    assert client.patch("/api/employees/NV007", headers=admin, json={"position": "Admin Edit"}).status_code == 403
    assert client.post("/api/employees", headers=admin, json={}).status_code == 403
    assert client.get("/api/attendance?period=2026-10", headers=admin).status_code == 403
    assert client.get("/api/leaves", headers=admin).status_code == 403
    assert client.get("/api/anomalies", headers=admin).status_code == 403

    # Even if HR business read permissions are misassigned to admin, role ceiling keeps HR business reads blocked
    roles = client.get("/api/rbac/roles", headers=admin).json()["items"]
    admin_orig = next(r["permissions"] for r in roles if r["role_code"] == "admin")
    _set_role_permissions(
        client,
        admin,
        "admin",
        [*admin_orig, "attendance.read.all", "leave.read.all", "anomaly.read.all", "employee.read.all"],
    )
    assert client.get("/api/attendance?period=2026-10", headers=admin).status_code == 403
    assert client.get("/api/leaves", headers=admin).status_code == 403
    assert client.get("/api/anomalies", headers=admin).status_code == 403
    assert client.get("/api/employees/NV007", headers=admin).status_code == 403


# =============================================================================
# BUG-02: HR CANNOT PATCH ADMIN OR EXECUTIVE PROFILES + AUDIT TRAIL
# =============================================================================

def test_bug02_hr_blocked_from_patching_admin_and_executive_with_audit_log(sprint1_env):
    client, db_file = sprint1_env
    hr = _login(client, "hr@company.vn")

    conn = get_connection(db_file, readonly=True)
    before_admin = dict(conn.execute("SELECT * FROM employees WHERE employee_id = 'NV080'").fetchone())
    before_exec = dict(conn.execute("SELECT * FROM employees WHERE employee_id = 'NV079'").fetchone())
    conn.close()

    # HR attempts direct HTTP PATCH on Admin (NV080) with various payloads -> ALL blocked 403
    for body in [
        {"full_name": "Hacked Admin"},
        {"department_id": "DEPT_SALES", "position": "Nhân viên"},
        {"email": "hacked.admin@company.vn", "phone": "0999000000"},
        {"annual_leave_balance": 0},
        {"employment_status": "inactive"},
        {},
    ]:
        resp = client.patch("/api/employees/NV080", headers=hr, json=body)
        assert resp.status_code == 403, f"Expected 403 for NV080 body={body}, got {resp.status_code}: {resp.text}"

    # HR attempts direct HTTP PATCH on Executive (NV079) with various payloads -> ALL blocked 403
    for body in [
        {"full_name": "Hacked Executive"},
        {"department_id": "DEPT_TECH", "position": "Intern"},
        {"phone": "0988777666"},
        {"annual_leave_balance": 1},
        {"employment_status": "inactive"},
        {},
    ]:
        resp = client.patch("/api/employees/NV079", headers=hr, json=body)
        assert resp.status_code == 403, f"Expected 403 for NV079 body={body}, got {resp.status_code}: {resp.text}"

    # Verify Admin & Executive records are 100% untouched AND denials were persisted to activity_logs
    conn = get_connection(db_file, readonly=True)
    try:
        after_admin = dict(conn.execute("SELECT * FROM employees WHERE employee_id = 'NV080'").fetchone())
        after_exec = dict(conn.execute("SELECT * FROM employees WHERE employee_id = 'NV079'").fetchone())
        assert after_admin == before_admin
        assert after_exec == before_exec

        denials = conn.execute(
            """
            SELECT actor_user_id, action, entity_type, entity_id, after_json
            FROM activity_logs
            WHERE action = 'deny_privileged_employee_update'
            ORDER BY id ASC
            """
        ).fetchall()
        assert len(denials) == 12
        assert {d["entity_id"] for d in denials} == {"NV079", "NV080"}
        assert all(d["actor_user_id"] == "USR002" for d in denials)
        first_after = json.loads(denials[0]["after_json"])
        assert first_after["denied"] is True
    finally:
        conn.close()


# =============================================================================
# BUG-02: DISALLOW ROLE CHANGE & EXTRA FIELDS VIA EMPLOYEE PROFILE PATCH
# =============================================================================

def test_bug02_role_change_and_extra_fields_blocked_on_employee_patch(sprint1_env):
    client, db_file = sprint1_env
    hr = _login(client, "hr@company.vn")

    # Attempting to change ANY role via PATCH /api/employees/{id} outside /api/accounts is blocked 403 & audited
    for target_role in ("admin", "executive", "manager", "hr"):
        r = client.patch("/api/employees/NV007", headers=hr, json={"role": target_role})
        assert r.status_code == 403, f"role={target_role} got {r.status_code}: {r.text}"

    # Injecting extra/unknown fields into PATCH /api/employees/{id} is rejected 422 (extra=forbid)
    for bad_body in [
        {"position": "Senior", "permissions": ["role.manage"]},
        {"position": "Senior", "user_role": "admin"},
        {"position": "Senior", "is_active": 0},
    ]:
        r = client.patch("/api/employees/NV007", headers=hr, json=bad_body)
        assert r.status_code == 422, f"bad_body={bad_body} got {r.status_code}"

    # Legitimate HR profile update (including unchanged same-role payload from EmployeesPage.tsx) still PASSES 200
    ok = client.patch(
        "/api/employees/NV007",
        headers=hr,
        json={"position": "Chuyên viên Kinh doanh cao cấp", "role": "employee"},
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["employee"]["position"] == "Chuyên viên Kinh doanh cao cấp"
    assert ok.json()["employee"]["role"] == "employee"

    # Verify denied role-change attempts logged in activity_logs
    conn = get_connection(db_file, readonly=True)
    try:
        role_denials = conn.execute(
            "SELECT COUNT(*) FROM activity_logs WHERE action = 'deny_employee_role_change' AND entity_id = 'NV007'"
        ).fetchone()[0]
        assert role_denials == 4
    finally:
        conn.close()
