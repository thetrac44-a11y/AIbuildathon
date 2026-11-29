from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from fastapi.testclient import TestClient
import pytest

from app.core.config import settings
from app.core.security import REVOKED_JTIS, get_db_dependency
from app.db.connection import get_connection
from app.db.seed import DEV_DEFAULT_PASSWORD, seed_database
from app.main import app


@pytest.fixture()
def sprint2_env(tmp_path: Path):
    db_file = tmp_path / "sprint2_employees.db"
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


# =============================================================================
# 1. GET /api/employees/next-id
# =============================================================================

def test_next_id_endpoint_returns_sequential_code_and_handles_rollover(sprint2_env):
    client, db_file = sprint2_env
    hr = _login(client, "hr@company.vn")

    r1 = client.get("/api/employees/next-id", headers=hr)
    assert r1.status_code == 200, r1.text
    body1 = r1.json()
    assert body1 == {
        "next_employee_id": "NV081",
        "prefix": "NV",
        "next_number": 81,
        "auto_assigned": True,
    }

    # Insert NV999 directly to verify numeric max parsing (NV999 -> NV1000, not string-order bugs)
    conn = get_connection(db_file, readonly=False)
    try:
        conn.execute(
            """
            INSERT INTO employees (
                employee_id, full_name, department_id, position, manager_id,
                start_date, annual_leave_balance, role, employment_status, email
            ) VALUES ('NV999', 'Rollover Test', 'DEPT_TECH', 'Kỹ sư', 'NV003', '2026-11-01', 12, 'employee', 'active', 'nv999@company.vn')
            """
        )
        conn.commit()
    finally:
        conn.close()

    r2 = client.get("/api/employees/next-id", headers=hr)
    assert r2.status_code == 200
    assert r2.json()["next_employee_id"] == "NV1000"
    assert r2.json()["next_number"] == 1000


# =============================================================================
# 2. POST /api/employees AUTO-GENERATION (OMITTED OR BLANK)
# =============================================================================

def test_post_employee_auto_generates_id_when_omitted_or_blank(sprint2_env):
    client, _ = sprint2_env
    hr = _login(client, "hr@company.vn")

    # Omit employee_id completely
    r1 = client.post(
        "/api/employees",
        headers=hr,
        json={
            "full_name": "Lê Minh Hoàng",
            "department_id": "DEPT_TECH",
            "position": "Kỹ sư Phần mềm",
            "manager_id": "NV003",
            "start_date": "2026-11-15",
            "annual_leave_balance": 12,
            "role": "employee",
        },
    )
    assert r1.status_code == 201, r1.text
    d1 = r1.json()
    assert d1["employee_id"] == "NV081"
    assert d1["auto_generated"] is True

    # Verify detail & auto-generated default email
    det1 = client.get("/api/employees/NV081", headers=hr)
    assert det1.status_code == 200
    assert det1.json()["email"] == "nv081@company.vn"
    assert det1.json()["manager_id"] == "NV003"

    # Blank whitespace employee_id also auto-generates next sequential ID (NV082)
    r2 = client.post(
        "/api/employees",
        headers=hr,
        json={
            "employee_id": "   ",
            "full_name": "Phạm Thu Hà",
            "department_id": "DEPT_SALES",
            "position": "Chuyên viên Kinh doanh",
            "manager_id": "NV001",
            "start_date": "2026-11-16",
            "role": "employee",
        },
    )
    assert r2.status_code == 201, r2.text
    assert r2.json()["employee_id"] == "NV082"
    assert r2.json()["auto_generated"] is True


# =============================================================================
# 3. CONCURRENT MULTI-HR EMPLOYEE CREATION (ANTI-COLLISION)
# =============================================================================

def test_concurrent_employee_creation_allocates_unique_sequential_ids(sprint2_env):
    client, db_file = sprint2_env
    hr1 = _login(client, "hr@company.vn")
    hr2 = _login(client, "hr2@company.vn")

    def _create_worker(idx: int):
        headers = hr1 if idx % 2 == 0 else hr2
        return client.post(
            "/api/employees",
            headers=headers,
            json={
                "full_name": f"Nhân viên Đồng thời {idx}",
                "department_id": "DEPT_TECH",
                "position": "Kỹ sư Phần mềm",
                "manager_id": "NV003",
                "start_date": "2026-11-20",
                "role": "employee",
            },
        )

    worker_count = 8
    with ThreadPoolExecutor(max_workers=worker_count) as pool:
        responses = list(pool.map(_create_worker, range(worker_count)))

    statuses = [r.status_code for r in responses]
    assert all(code == 201 for code in statuses), [(r.status_code, r.text) for r in responses]

    allocated_ids = [r.json()["employee_id"] for r in responses]
    assert len(set(allocated_ids)) == worker_count
    assert sorted(allocated_ids) == [f"NV{n:03d}" for n in range(81, 81 + worker_count)]

    # Verify all 8 persisted cleanly in DB with zero duplicates
    conn = get_connection(db_file, readonly=True)
    try:
        cnt = conn.execute("SELECT COUNT(*) FROM employees").fetchone()[0]
        assert cnt == 80 + worker_count
    finally:
        conn.close()


# =============================================================================
# 4. DUPLICATE COLLISION & MANAGER VALIDATION GUARDS
# =============================================================================

def test_duplicate_code_duplicate_email_and_invalid_manager_rejected(sprint2_env):
    client, db_file = sprint2_env
    hr = _login(client, "hr@company.vn")

    # Duplicate explicit employee_id -> 409
    dup_id = client.post(
        "/api/employees",
        headers=hr,
        json={
            "employee_id": "NV007",
            "full_name": "Trùng mã",
            "department_id": "DEPT_SALES",
            "position": "Chuyên viên",
            "start_date": "2026-11-20",
            "role": "employee",
        },
    )
    assert dup_id.status_code == 409

    # Duplicate email -> clean 409 (never 500)
    dup_email = client.post(
        "/api/employees",
        headers=hr,
        json={
            "full_name": "Trùng email",
            "department_id": "DEPT_SALES",
            "position": "Chuyên viên",
            "start_date": "2026-11-20",
            "role": "employee",
            "email": "nv007@company.vn",
        },
    )
    assert dup_email.status_code == 409

    # Self-manager on POST -> 400
    self_mgr = client.post(
        "/api/employees",
        headers=hr,
        json={
            "employee_id": "NV150",
            "full_name": "Tự quản lý",
            "department_id": "DEPT_SALES",
            "position": "Chuyên viên",
            "manager_id": "NV150",
            "start_date": "2026-11-20",
            "role": "employee",
        },
    )
    assert self_mgr.status_code == 400

    # Admin technical account cannot be assigned as direct business manager -> 400
    admin_mgr = client.post(
        "/api/employees",
        headers=hr,
        json={
            "full_name": "Admin làm quản lý",
            "department_id": "DEPT_SALES",
            "position": "Chuyên viên",
            "manager_id": "NV080",
            "start_date": "2026-11-20",
            "role": "employee",
        },
    )
    assert admin_mgr.status_code == 400

    # Inactive employee & locked-account manager rejected on POST & PATCH
    conn = get_connection(db_file, readonly=False)
    try:
        conn.execute("UPDATE employees SET employment_status = 'inactive' WHERE employee_id = 'NV004'")
        conn.execute("UPDATE users SET is_active = 0 WHERE employee_id = 'NV005'")
        conn.commit()
    finally:
        conn.close()

    for bad_mgr in ("NV004", "NV005"):
        r_post = client.post(
            "/api/employees",
            headers=hr,
            json={
                "full_name": "Quản lý không hợp lệ",
                "department_id": "DEPT_SALES",
                "position": "Chuyên viên",
                "manager_id": bad_mgr,
                "start_date": "2026-11-20",
                "role": "employee",
            },
        )
        assert r_post.status_code == 400, (bad_mgr, r_post.status_code)
        r_patch = client.patch("/api/employees/NV007", headers=hr, json={"manager_id": bad_mgr})
        assert r_patch.status_code == 400, (bad_mgr, r_patch.status_code)


# =============================================================================
# 5. GET /api/employees/managers ELIGIBILITY & PAYLOAD CONTRACT
# =============================================================================

def test_managers_endpoint_returns_required_fields_and_filters_ineligible(sprint2_env):
    client, db_file = sprint2_env
    hr = _login(client, "hr@company.vn")

    # Deactivate NV004 (Marketing manager) and lock NV005 (Ops manager) to prove they are excluded
    conn = get_connection(db_file, readonly=False)
    try:
        conn.execute("UPDATE employees SET employment_status = 'inactive' WHERE employee_id = 'NV004'")
        conn.execute("UPDATE users SET is_active = 0 WHERE employee_id = 'NV005'")
        conn.commit()
    finally:
        conn.close()

    res = client.get("/api/employees/managers", headers=hr)
    assert res.status_code == 200, res.text
    items = res.json()["items"]
    assert len(items) >= 4

    expected_keys = {"employee_id", "full_name", "position", "department_id", "department_name", "role"}
    for item in items:
        assert expected_keys.issubset(item.keys())
        assert item["role"] in ("manager", "hr", "executive")

    ids = {i["employee_id"] for i in items}
    assert "NV001" in ids  # Active Sales manager
    assert "NV003" in ids  # Active Tech manager
    assert "NV079" in ids  # Active Executive
    assert "NV004" not in ids  # Inactive -> excluded
    assert "NV005" not in ids  # Locked account -> excluded
    assert "NV080" not in ids  # Technical Admin -> excluded
    assert "NV007" not in ids  # Regular employee -> excluded

    # exclude_employee_id excludes self
    ex = client.get("/api/employees/managers?exclude_employee_id=NV001", headers=hr)
    assert ex.status_code == 200
    assert "NV001" not in {i["employee_id"] for i in ex.json()["items"]}

    # department_id filter
    sales_only = client.get("/api/employees/managers?department_id=DEPT_SALES", headers=hr)
    assert sales_only.status_code == 200
    assert [i["employee_id"] for i in sales_only.json()["items"]] == ["NV001"]


# =============================================================================
# 6. 5-ROLE RBAC VERIFICATION FOR SPRINT 2 ENDPOINTS (PRESERVING SPRINT 1)
# =============================================================================

def test_sprint2_endpoints_rbac_for_all_5_roles(sprint2_env, monkeypatch):
    client, _ = sprint2_env
    emp = _login(client, "nv007@company.vn")
    mgr = _login(client, "manager.sales@company.vn")
    hr = _login(client, "hr@company.vn")
    exe = _login(client, "director@company.vn")
    adm = _login(client, "admin@company.vn")

    # GET /api/employees/next-id -> ONLY HR (employee.manage) allowed
    assert client.get("/api/employees/next-id", headers=hr).status_code == 200
    assert client.get("/api/employees/next-id", headers=emp).status_code == 403
    assert client.get("/api/employees/next-id", headers=mgr).status_code == 403
    assert client.get("/api/employees/next-id", headers=exe).status_code == 403
    assert client.get("/api/employees/next-id", headers=adm).status_code == 403

    # GET /api/employees/managers -> 5-role scoped
    assert client.get("/api/employees/managers", headers=emp).status_code == 403
    assert client.get("/api/employees/managers", headers=adm).status_code == 403
    assert client.get("/api/employees/managers", headers=hr).status_code == 200
    assert client.get("/api/employees/managers", headers=exe).status_code == 200

    mgr_res = client.get("/api/employees/managers", headers=mgr)
    assert mgr_res.status_code == 200
    assert all(i["department_id"] == "DEPT_SALES" for i in mgr_res.json()["items"])
    assert client.get("/api/employees/managers?department_id=DEPT_TECH", headers=mgr).status_code == 403

    monkeypatch.setattr(settings, "allow_manager_employee_read", False)
    assert client.get("/api/employees/managers", headers=mgr).status_code == 403
    monkeypatch.setattr(settings, "allow_manager_employee_read", True)

    # Sprint 1 RBAC invariants preserved: HR cannot create admin/executive or patch NV080/NV079
    for forbidden_role in ("admin", "executive"):
        r = client.post(
            "/api/employees",
            headers=hr,
            json={
                "full_name": "Blocked Priv",
                "department_id": "DEPT_TECH",
                "position": "Giám đốc",
                "start_date": "2026-11-20",
                "role": forbidden_role,
            },
        )
        assert r.status_code == 403
    assert client.patch("/api/employees/NV080", headers=hr, json={"position": "Hack"}).status_code == 403
    assert client.patch("/api/employees/NV079", headers=hr, json={"position": "Hack"}).status_code == 403
