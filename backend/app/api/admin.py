from __future__ import annotations

import re
import sqlite3
import time
import uuid
from typing import Any, Dict, List, Optional, Tuple
from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.core.config import settings
from app.core.permissions import PRIVILEGED_SYSTEM_ROLES
from app.core.security import (
    AuthenticatedUser,
    assert_department_access,
    assert_employee_access,
    assert_scoped_record_access,
    begin_write_transaction,
    build_effective_scope_filter,
    build_scope_filter,
    get_current_user,
    get_db_dependency,
    hash_password,
    require_permissions,
    resolve_domain_effective_scope,
    resolve_scoped_department_filter,
    sync_user_role_mapping,
    write_activity_log,
)
from app.db.connection import DB_INTEGRITY_ERRORS, is_postgres_connection
from app.schemas.auth import (
    AccountChangeEmailRequest,
    AccountCreateRequest,
    AccountRevokeInvitationRequest,
    AccountUpdateRequest,
    EmployeeCreateRequest,
    EmployeeUpdateRequest,
    LinkExistingAuthUserRequest,
    MigrationBulkInviteRequest,
    MigrationSingleInviteRequest,
)
from app.schemas.common import RoleEnum
from app.services.account_invitation_service import (
    build_migration_dry_run,
    change_account_email,
    create_account_for_employee_and_invite,
    execute_bulk_migration_invites,
    is_valid_email,
    link_existing_auth_user,
    list_account_invitations_history,
    normalize_email,
    revoke_account_invitation,
    send_account_invitation,
    sync_expired_invitations,
)
from app.services.metrics_service import compute_attendance_rates
from app.services.notification_service import notify_account_created
from app.services.supabase_auth_service import get_supabase_auth_service

router = APIRouter(prefix="/api", tags=["dashboard-and-admin"])

TECHNICAL_AUDIT_ACTIONS = ("update_system_config", "update_role_permissions", "manage_kiosk_device")
_EMP_ID_NUM_PATTERN = re.compile(r"^NV(\d+)$", re.IGNORECASE)
_ELIGIBLE_MANAGER_ROLES = ("manager", "hr", "executive")


def _compute_next_employee_id(conn: sqlite3.Connection) -> Tuple[str, int]:
    """Compute the next sequential NVxxx employee_id, skipping any pre-existing code."""
    rows = conn.execute("SELECT employee_id FROM employees").fetchall()
    existing_upper = set()
    max_num = 0
    for r in rows:
        code = str(r["employee_id"] or "").strip().upper()
        if code:
            existing_upper.add(code)
            m = _EMP_ID_NUM_PATTERN.match(code)
            if m:
                num = int(m.group(1))
                if num > max_num:
                    max_num = num

    next_num = max_num + 1
    candidate = f"NV{next_num:03d}"
    while candidate in existing_upper or conn.execute(
        "SELECT 1 FROM employees WHERE employee_id = ?", (candidate,)
    ).fetchone():
        next_num += 1
        candidate = f"NV{next_num:03d}"
    return candidate, next_num


def _acquire_employee_id_allocation_lock(conn: sqlite3.Connection) -> None:
    """Serialize concurrent employee_id allocation safely on both PostgreSQL and SQLite.

    - PostgreSQL: transaction-scoped advisory lock (auto-released on commit/rollback; zero DDL).
    - SQLite: BEGIN IMMEDIATE acquires RESERVED write lock across all concurrent connections.
    """
    if is_postgres_connection(conn):
        conn.execute("SELECT pg_advisory_xact_lock(hashtext('hr_attendance_employees_next_id'))")
    else:
        begin_write_transaction(conn)


def _validate_direct_manager(
    conn: sqlite3.Connection,
    manager_id: Optional[str],
    self_employee_id: str,
) -> Optional[str]:
    """Validate direct manager exists, is active, not self, not locked, and not technical Admin."""
    if not manager_id:
        return None
    mgr_id = manager_id.strip().upper()
    if not mgr_id:
        return None
    if mgr_id == self_employee_id.strip().upper():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Nhân viên không thể tự làm quản lý trực tiếp của chính mình.",
        )
    mgr = conn.execute(
        """
        SELECT e.employee_id, e.employment_status, e.role, u.is_active AS account_active
        FROM employees e
        LEFT JOIN users u ON u.employee_id = e.employee_id
        WHERE e.employee_id = ?
        """,
        (mgr_id,),
    ).fetchone()
    if not mgr:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Quản lý trực tiếp không tồn tại.")
    if mgr["employment_status"] != "active":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Không thể chọn nhân sự đã nghỉ việc hoặc ngừng hoạt động làm quản lý trực tiếp.",
        )
    if mgr["account_active"] is not None and int(mgr["account_active"]) != 1:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Không thể chọn nhân sự có tài khoản đang bị khóa làm quản lý trực tiếp.",
        )
    if mgr["role"] == RoleEnum.admin.value:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Không thể chọn tài khoản Quản trị kỹ thuật (Admin) làm quản lý trực tiếp nghiệp vụ.",
        )
    return mgr_id


def _count_active_accounts_by_role(
    conn: sqlite3.Connection,
    role_code: str,
    exclude_user_id: Optional[str] = None,
    for_update: bool = False,
) -> int:
    if for_update and is_postgres_connection(conn):
        rows = conn.execute(
            """
            SELECT u.user_id
            FROM users u
            JOIN employees e ON e.employee_id = u.employee_id
            WHERE e.role = ? AND u.is_active = 1 AND e.employment_status = 'active'
            FOR UPDATE
            """,
            (role_code,),
        ).fetchall()
        return sum(1 for r in rows if exclude_user_id is None or r["user_id"] != exclude_user_id)

    sql = """
        SELECT COUNT(*)
        FROM users u
        JOIN employees e ON e.employee_id = u.employee_id
        WHERE e.role = ? AND u.is_active = 1 AND e.employment_status = 'active'
    """
    params: List[Any] = [role_code]
    if exclude_user_id:
        sql += " AND u.user_id != ?"
        params.append(exclude_user_id)
    return int(conn.execute(sql, params).fetchone()[0])


# =============================================================================
# 1. DASHBOARD SUMMARY (5-ROLE RBAC-SCOPED; ADMIN BLOCKED FROM HR BUSINESS DATA)
# =============================================================================

@router.get("/dashboard/summary")
def get_dashboard_summary(
    period: str = Query(default="2026-10", pattern=r"^\d{4}-\d{2}$"),
    department_id: Optional[str] = Query(default=None),
    current_user: AuthenticatedUser = Depends(
        require_permissions("dashboard.self", "dashboard.department", "dashboard.all", "dashboard.executive")
    ),
    conn: sqlite3.Connection = Depends(get_db_dependency),
) -> Dict[str, Any]:
    effective_dept = assert_department_access(current_user, department_id)
    scope_sql, scope_params = build_scope_filter(current_user, "employee_id", "department_id")
    is_company_scope = current_user.role in (RoleEnum.hr, RoleEnum.executive) and current_user.has_any_permission(
        "dashboard.all", "dashboard.executive"
    )
    if current_user.role in (RoleEnum.hr, RoleEnum.executive) and not is_company_scope:
        effective_dept = current_user.department_id
        scope_sql, scope_params = "department_id = ?", [current_user.department_id]

    where_clauses = [scope_sql, "period = ?"]
    params: List[Any] = [*scope_params, period]
    if effective_dept and is_company_scope:
        where_clauses.append("department_id = ?")
        params.append(effective_dept)
    where_str = " AND ".join(where_clauses)

    # Employee count in scope
    emp_where, emp_params = build_scope_filter(current_user, "employee_id", "department_id")
    if effective_dept and is_company_scope:
        emp_where = f"{emp_where} AND department_id = ?"
        emp_params = [*emp_params, effective_dept]

    total_employees = conn.execute(
        f"SELECT COUNT(*) FROM employees WHERE employment_status = 'active' AND {emp_where}",
        emp_params,
    ).fetchone()[0]

    att_row = conn.execute(
        f"""
        SELECT
            COALESCE(SUM(work_hours), 0) AS total_work_hours,
            SUM(CASE WHEN status = 'present' THEN 1 ELSE 0 END) AS present_days,
            SUM(CASE WHEN is_late = 1 THEN 1 ELSE 0 END) AS late_days,
            SUM(CASE WHEN status = 'on_leave' THEN 1 ELSE 0 END) AS leave_days,
            SUM(CASE WHEN status = 'absent' THEN 1 ELSE 0 END) AS absent_days,
            SUM(CASE WHEN status = 'present' AND (check_in IS NULL OR check_out IS NULL) THEN 1 ELSE 0 END) AS missing_punch_days
        FROM v_attendance_daily
        WHERE {where_str}
        """,
        params,
    ).fetchone()

    present_days = int(att_row["present_days"] or 0)
    late_days = int(att_row["late_days"] or 0)
    leave_days = int(att_row["leave_days"] or 0)
    absent_days = int(att_row["absent_days"] or 0)
    total_work_hours = round(float(att_row["total_work_hours"] or 0.0), 1)
    overall_rates = compute_attendance_rates(present_days, late_days, leave_days, absent_days)
    late_rate = overall_rates["late_rate"]
    on_time_days = overall_rates["on_time_days"]
    on_time_rate = overall_rates["on_time_rate"]
    leave_rate = overall_rates["leave_rate"]

    # Pending leaves in scope: distinguish active pending queue (all periods) vs period-specific pending
    pending_leaves = conn.execute(
        f"SELECT COUNT(*) FROM v_leave_requests WHERE {emp_where} AND status = 'pending'",
        emp_params,
    ).fetchone()[0]
    pending_leaves_in_period = conn.execute(
        f"SELECT COUNT(*) FROM v_leave_requests WHERE {emp_where} AND status = 'pending' AND period = ?",
        [*emp_params, period],
    ).fetchone()[0]
    executive_pending_leaves = conn.execute(
        f"SELECT COUNT(*) FROM v_leave_requests WHERE {emp_where} AND status = 'pending' AND requires_executive_approval = 1",
        emp_params,
    ).fetchone()[0]

    # Open anomalies in scope (explicitly enforce scope_type='employee' for Employee role)
    if current_user.role == RoleEnum.employee:
        anom_where_clauses = ["scope_type = 'employee'", "employee_id = ?", "period = ?", "review_status = 'open'"]
        anom_params: List[Any] = [current_user.employee_id, period]
    elif current_user.role == RoleEnum.manager:
        anom_where_clauses = ["department_id = ?", "period = ?", "review_status = 'open'"]
        anom_params = [current_user.department_id, period]
    else:
        anom_where_clauses = ["1 = 1", "period = ?", "review_status = 'open'"]
        anom_params = [period]
        if effective_dept:
            anom_where_clauses.append("department_id = ?")
            anom_params.append(effective_dept)
    anom_where_str = " AND ".join(anom_where_clauses)

    open_anomalies = conn.execute(
        f"SELECT COUNT(*) FROM v_anomalies WHERE {anom_where_str}",
        anom_params,
    ).fetchone()[0]

    high_anomalies = conn.execute(
        f"SELECT COUNT(*) FROM v_anomalies WHERE {anom_where_str} AND severity = 'high'",
        anom_params,
    ).fetchone()[0]

    # Anomaly counts by department (for Executive/HR department comparison)
    dept_anom_map: Dict[str, Dict[str, int]] = {}
    if current_user.role != RoleEnum.employee:
        dept_anom_where = ["period = ?"]
        dept_anom_params: List[Any] = [period]
        if current_user.role == RoleEnum.manager:
            dept_anom_where.append("department_id = ?")
            dept_anom_params.append(current_user.department_id)
        elif effective_dept:
            dept_anom_where.append("department_id = ?")
            dept_anom_params.append(effective_dept)
        for ar in conn.execute(
            f"""
            SELECT department_id,
                   COUNT(*) AS total_anomalies,
                   SUM(CASE WHEN review_status = 'open' THEN 1 ELSE 0 END) AS open_anomalies
            FROM v_anomalies
            WHERE {' AND '.join(dept_anom_where)}
            GROUP BY department_id
            """,
            dept_anom_params,
        ).fetchall():
            dept_anom_map[ar["department_id"]] = {
                "total_anomalies": int(ar["total_anomalies"] or 0),
                "open_anomalies": int(ar["open_anomalies"] or 0),
            }

    # Department breakdown (only departments in scope, using shared metrics_service formulas)
    dept_breakdown_rows = conn.execute(
        f"""
        SELECT
            department_id,
            department_name,
            COUNT(DISTINCT employee_id) AS employee_count,
            SUM(CASE WHEN status = 'present' THEN 1 ELSE 0 END) AS present_days,
            SUM(CASE WHEN is_late = 1 THEN 1 ELSE 0 END) AS late_days,
            SUM(CASE WHEN status = 'on_leave' THEN 1 ELSE 0 END) AS leave_days,
            SUM(CASE WHEN status = 'absent' THEN 1 ELSE 0 END) AS absent_days
        FROM v_attendance_daily
        WHERE {where_str}
        GROUP BY department_id, department_name
        ORDER BY department_name
        """,
        params,
    ).fetchall()

    department_chart = []
    for r in dept_breakdown_rows:
        p_d = int(r["present_days"] or 0)
        l_d = int(r["late_days"] or 0)
        lv_d = int(r["leave_days"] or 0)
        ab_d = int(r["absent_days"] or 0)
        dept_rates = compute_attendance_rates(p_d, l_d, lv_d, ab_d)
        anom_info = dept_anom_map.get(r["department_id"], {"total_anomalies": 0, "open_anomalies": 0})
        department_chart.append(
            {
                "department_id": r["department_id"],
                "department_name": r["department_name"],
                "employee_count": int(r["employee_count"]),
                "present_days": p_d,
                "late_days": l_d,
                "leave_days": lv_d,
                "absent_days": ab_d,
                "leave_rate": dept_rates["leave_rate"],
                "late_rate": dept_rates["late_rate"],
                "on_time_rate": dept_rates["on_time_rate"],
                "total_anomalies": anom_info["total_anomalies"],
                "open_anomalies": anom_info["open_anomalies"],
            }
        )

    # Monthly attendance trend (used for Executive/HR/Manager trend analytics)
    trend_where = [scope_sql]
    trend_params: List[Any] = [*scope_params]
    if effective_dept and is_company_scope:
        trend_where.append("department_id = ?")
        trend_params.append(effective_dept)
    trend_rows = conn.execute(
        f"""
        SELECT
            period,
            SUM(CASE WHEN status = 'present' THEN 1 ELSE 0 END) AS present_days,
            SUM(CASE WHEN is_late = 1 THEN 1 ELSE 0 END) AS late_days,
            SUM(CASE WHEN status = 'on_leave' THEN 1 ELSE 0 END) AS leave_days,
            SUM(CASE WHEN status = 'absent' THEN 1 ELSE 0 END) AS absent_days
        FROM v_attendance_daily
        WHERE {' AND '.join(trend_where)}
        GROUP BY period
        ORDER BY period ASC
        """,
        trend_params,
    ).fetchall()
    monthly_trend = []
    for tr in trend_rows:
        tp = int(tr["present_days"] or 0)
        tl = int(tr["late_days"] or 0)
        tlv = int(tr["leave_days"] or 0)
        tab = int(tr["absent_days"] or 0)
        t_rates = compute_attendance_rates(tp, tl, tlv, tab)
        monthly_trend.append(
            {
                "period": tr["period"],
                "present_days": tp,
                "late_days": tl,
                "leave_days": tlv,
                "absent_days": tab,
                "late_rate": t_rates["late_rate"],
                "on_time_rate": t_rates["on_time_rate"],
                "leave_rate": t_rates["leave_rate"],
            }
        )

    # Personal leave remaining for Employee dashboard
    used_annual = conn.execute(
        """
        SELECT COALESCE(SUM(leave_days), 0)
        FROM v_leave_requests
        WHERE employee_id = ? AND leave_type = 'annual' AND status = 'approved'
        """,
        (current_user.employee_id,),
    ).fetchone()[0]
    remaining_annual_leave = max(0.0, round(current_user.annual_leave_balance - float(used_annual or 0), 1))

    # Top open alerts in scope
    top_alerts = [
        dict(r)
        for r in conn.execute(
            f"""
            SELECT anomaly_id, employee_id, full_name, department_name, scope_type, rule_code, anomaly_type, severity, review_status
            FROM v_anomalies
            WHERE {anom_where_str}
            ORDER BY CASE severity WHEN 'high' THEN 1 WHEN 'medium' THEN 2 ELSE 3 END, anomaly_id DESC
            LIMIT 5
            """,
            anom_params,
        ).fetchall()
    ]

    # Personal daily calendar for Employee
    calendar_days = []
    if current_user.role == RoleEnum.employee:
        cal_rows = conn.execute(
            """
            SELECT work_date, status, is_late, late_minutes, work_hours, check_in, check_out
            FROM v_attendance_daily
            WHERE employee_id = ? AND period = ?
            ORDER BY work_date
            """,
            (current_user.employee_id, period),
        ).fetchall()
        calendar_days = [dict(r) for r in cal_rows]

    return {
        "period": period,
        "role": current_user.role.value,
        "scope": {
            "employee_id": current_user.employee_id if current_user.role == RoleEnum.employee else None,
            "department_id": effective_dept,
        },
        "kpis": {
            "total_employees": int(total_employees),
            "total_work_hours": total_work_hours,
            "present_days": present_days,
            "on_time_days": on_time_days,
            "on_time_rate": on_time_rate,
            "late_days": late_days,
            "late_rate": late_rate,
            "leave_days": leave_days,
            "leave_rate": leave_rate,
            "absent_days": absent_days,
            "missing_punch_days": int(att_row["missing_punch_days"] or 0),
            "pending_leaves": int(pending_leaves),
            "pending_leaves_in_period": int(pending_leaves_in_period),
            "executive_pending_leaves": int(executive_pending_leaves),
            "open_anomalies": int(open_anomalies),
            "high_anomalies": int(high_anomalies),
            "remaining_annual_leave": remaining_annual_leave,
        },
        "status_distribution": [
            {"name": "Đúng giờ", "value": on_time_days},
            {"name": "Đi muộn", "value": late_days},
            {"name": "Nghỉ phép", "value": leave_days},
            {"name": "Vắng", "value": absent_days},
        ],
        "department_chart": department_chart,
        "monthly_trend": monthly_trend,
        "top_alerts": top_alerts,
        "calendar_days": calendar_days,
    }


# =============================================================================
# 2. DEPARTMENTS & EMPLOYEES MANAGEMENT (HR CRUD, MANAGER/EXECUTIVE READ-ONLY)
# =============================================================================

@router.get("/departments")
def list_departments(
    current_user: AuthenticatedUser = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db_dependency),
):
    if current_user.role in (RoleEnum.hr, RoleEnum.executive):
        rows = conn.execute("SELECT department_id, name FROM departments ORDER BY name").fetchall()
    elif current_user.role in (RoleEnum.manager, RoleEnum.employee):
        rows = conn.execute(
            "SELECT department_id, name FROM departments WHERE department_id = ?",
            (current_user.department_id,),
        ).fetchall()
    else:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Quản trị hệ thống (Admin) không mặc định truy cập danh mục nghiệp vụ phòng ban.",
        )
    return {"items": [dict(r) for r in rows]}


@router.get("/employees")
def list_employees(
    search: Optional[str] = Query(default=None),
    department_id: Optional[str] = Query(default=None),
    employment_status: Optional[str] = Query(default=None),
    current_user: AuthenticatedUser = Depends(
        require_permissions("employee.read.department", "employee.read.all", "employee.manage")
    ),
    conn: sqlite3.Connection = Depends(get_db_dependency),
):
    # Hard defense-in-depth: Employee must NEVER list company/department employees even if misconfigured
    if current_user.role == RoleEnum.employee:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Nhân viên chỉ được xem hồ sơ cá nhân, không được truy cập danh sách nhân sự.",
        )
    if current_user.role == RoleEnum.manager and not settings.allow_manager_employee_read:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Chức năng xem danh sách nhân viên không bật cho Trưởng phòng.",
        )

    # Unconditionally enforce server-side RBAC effective scope (role ∩ permissions)
    effective_scope = resolve_domain_effective_scope(
        current_user,
        dept_perms=("employee.read.department",),
        all_perms=("employee.read.all", "employee.manage"),
    )
    effective_dept = resolve_scoped_department_filter(current_user, effective_scope, department_id)
    scope_sql, scope_params = build_effective_scope_filter(
        current_user,
        effective_scope,
        "e.employee_id",
        "e.department_id",
    )

    where_clauses = [scope_sql]
    params: List[Any] = [*scope_params]

    if effective_scope == "all" and effective_dept:
        where_clauses.append("e.department_id = ?")
        params.append(effective_dept)
    if employment_status and employment_status != "all":
        where_clauses.append("e.employment_status = ?")
        params.append(employment_status)
    if search:
        like = f"%{search.strip()}%"
        where_clauses.append("(e.employee_id LIKE ? OR e.full_name LIKE ? OR e.position LIKE ?)")
        params.extend([like, like, like])

    rows = conn.execute(
        f"""
        SELECT
            e.employee_id,
            e.full_name,
            e.department_id,
            d.name AS department_name,
            e.position,
            e.manager_id,
            m.full_name AS manager_name,
            e.start_date,
            e.annual_leave_balance,
            e.role,
            e.employment_status,
            e.email,
            e.phone,
            COALESCE((
                SELECT SUM(lr.leave_days)
                FROM v_leave_requests lr
                WHERE lr.employee_id = e.employee_id
                  AND lr.leave_type = 'annual'
                  AND lr.status = 'approved'
            ), 0) AS used_annual_leave
        FROM employees e
        JOIN departments d ON d.department_id = e.department_id
        LEFT JOIN employees m ON m.employee_id = e.manager_id
        WHERE {' AND '.join(where_clauses)}
        ORDER BY e.employee_id
        """,
        params,
    ).fetchall()

    items = []
    for r in rows:
        item = dict(r)
        item["remaining_annual_leave"] = max(
            0.0, round(float(item["annual_leave_balance"]) - float(item["used_annual_leave"] or 0), 1)
        )
        items.append(item)
    return {"total": len(items), "can_edit": current_user.has_permission("employee.manage"), "items": items}


@router.get("/employees/next-id")
def get_next_employee_id(
    current_user: AuthenticatedUser = Depends(require_permissions("employee.manage")),
    conn: sqlite3.Connection = Depends(get_db_dependency),
):
    """Preview next sequential NVxxx code for HR employee creation form."""
    effective_scope = resolve_domain_effective_scope(
        current_user,
        all_perms=("employee.manage",),
    )
    if effective_scope == "none":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Tài khoản hiện tại không có quyền cấp mã nhân viên mới.",
        )
    next_id, next_num = _compute_next_employee_id(conn)
    return {
        "next_employee_id": next_id,
        "prefix": "NV",
        "next_number": next_num,
        "auto_assigned": True,
    }


@router.get("/employees/managers")
def list_eligible_managers(
    department_id: Optional[str] = Query(default=None),
    exclude_employee_id: Optional[str] = Query(default=None),
    current_user: AuthenticatedUser = Depends(
        require_permissions("employee.manage", "employee.read.department", "employee.read.all")
    ),
    conn: sqlite3.Connection = Depends(get_db_dependency),
):
    """Return active eligible direct managers (manager/hr/executive with active accounts), RBAC-scoped."""
    if current_user.role == RoleEnum.employee:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Nhân viên không có quyền truy cập danh sách quản lý trực tiếp.",
        )
    if current_user.role == RoleEnum.manager and not settings.allow_manager_employee_read:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Chức năng xem danh sách quản lý không bật cho Trưởng phòng.",
        )

    effective_scope = resolve_domain_effective_scope(
        current_user,
        dept_perms=("employee.read.department",),
        all_perms=("employee.read.all", "employee.manage"),
    )
    effective_dept = resolve_scoped_department_filter(current_user, effective_scope, department_id)
    scope_sql, scope_params = build_effective_scope_filter(
        current_user,
        effective_scope,
        "e.employee_id",
        "e.department_id",
    )

    role_placeholders = ", ".join("?" for _ in _ELIGIBLE_MANAGER_ROLES)
    where_clauses = [
        scope_sql,
        "e.employment_status = 'active'",
        f"e.role IN ({role_placeholders})",
        "(u.user_id IS NULL OR u.is_active = 1)",
    ]
    params: List[Any] = [*scope_params, *_ELIGIBLE_MANAGER_ROLES]

    if effective_scope == "all" and effective_dept:
        where_clauses.append("e.department_id = ?")
        params.append(effective_dept)

    if exclude_employee_id and exclude_employee_id.strip():
        where_clauses.append("e.employee_id != ?")
        params.append(exclude_employee_id.strip().upper())

    rows = conn.execute(
        f"""
        SELECT
            e.employee_id,
            e.full_name,
            e.position,
            e.department_id,
            d.name AS department_name,
            e.role
        FROM employees e
        JOIN departments d ON d.department_id = e.department_id
        LEFT JOIN users u ON u.employee_id = e.employee_id
        WHERE {' AND '.join(where_clauses)}
        ORDER BY
            CASE e.role WHEN 'manager' THEN 1 WHEN 'executive' THEN 2 WHEN 'hr' THEN 3 ELSE 4 END,
            d.name ASC,
            e.employee_id ASC
        """,
        params,
    ).fetchall()

    items = [dict(r) for r in rows]
    return {"total": len(items), "items": items}


@router.get("/employees/{employee_id}")
def get_employee_detail(
    employee_id: str,
    current_user: AuthenticatedUser = Depends(
        require_permissions("profile.read.self", "employee.read.department", "employee.read.all", "employee.manage")
    ),
    conn: sqlite3.Connection = Depends(get_db_dependency),
):
    is_self_lookup = employee_id == current_user.employee_id
    if not is_self_lookup:
        if current_user.role == RoleEnum.manager and not settings.allow_manager_employee_read:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Chức năng xem hồ sơ nhân viên không bật cho Trưởng phòng.",
            )
        effective_scope = resolve_domain_effective_scope(
            current_user,
            dept_perms=("employee.read.department",),
            all_perms=("employee.read.all", "employee.manage"),
        )
        if effective_scope in ("none", "self"):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Bạn không có quyền truy cập hồ sơ của nhân viên khác.",
            )
    else:
        effective_scope = "self"

    row = conn.execute(
        """
        SELECT
            e.employee_id, e.full_name, e.department_id, d.name AS department_name,
            e.position, e.manager_id, m.full_name AS manager_name,
            e.start_date, e.annual_leave_balance, e.role, e.employment_status, e.email, e.phone
        FROM employees e
        JOIN departments d ON d.department_id = e.department_id
        LEFT JOIN employees m ON m.employee_id = e.manager_id
        WHERE e.employee_id = ?
        """,
        (employee_id,),
    ).fetchone()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy nhân viên.")
    if not is_self_lookup:
        assert_scoped_record_access(
            current_user,
            effective_scope,
            record_employee_id=row["employee_id"],
            record_department_id=row["department_id"],
        )
    return dict(row)


@router.post("/employees", status_code=status.HTTP_201_CREATED)
def create_employee(
    payload: EmployeeCreateRequest,
    current_user: AuthenticatedUser = Depends(require_permissions("employee.manage")),
    conn: sqlite3.Connection = Depends(get_db_dependency),
):
    effective_scope = resolve_domain_effective_scope(
        current_user,
        all_perms=("employee.manage",),
    )
    if effective_scope == "none":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Tài khoản hiện tại không có quyền tạo hồ sơ nhân viên nghiệp vụ.",
        )

    # HR MUST NOT create admin or executive roles (only Admin with role.manage can assign privileged roles)
    if payload.role.value in PRIVILEGED_SYSTEM_ROLES and not current_user.has_permission("role.manage"):
        write_activity_log(
            conn,
            actor_user_id=current_user.user_id,
            action="deny_privileged_employee_create",
            entity_type="employee",
            entity_id=payload.employee_id or "AUTO",
            before_obj={"actor_role": current_user.role.value},
            after_obj={"denied": True, "attempted_role": payload.role.value},
        )
        conn.commit()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Nhân sự (HR) không được phép gán vai trò Quản trị hệ thống (admin) hoặc Cấp lãnh đạo (executive).",
        )

    is_auto_generated = payload.employee_id is None
    max_attempts = 6
    last_emp_id = payload.employee_id or ""

    for attempt in range(max_attempts):
        try:
            _acquire_employee_id_allocation_lock(conn)

            if is_auto_generated:
                emp_id, _ = _compute_next_employee_id(conn)
            else:
                emp_id = str(payload.employee_id).strip().upper()
                exists = conn.execute("SELECT 1 FROM employees WHERE employee_id = ?", (emp_id,)).fetchone()
                if exists:
                    conn.rollback()
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail=f"Mã nhân viên {emp_id} đã tồn tại.",
                    )
            last_emp_id = emp_id

            dept = conn.execute(
                "SELECT 1 FROM departments WHERE department_id = ?",
                (payload.department_id,),
            ).fetchone()
            if not dept:
                conn.rollback()
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Phòng ban không hợp lệ.")

            validated_manager_id = _validate_direct_manager(conn, payload.manager_id, emp_id)

            raw_email = normalize_email(payload.email)
            if payload.create_account_and_invite:
                if raw_email is not None and not is_valid_email(raw_email):
                    conn.rollback()
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail="Email không đúng định dạng hợp lệ để tạo tài khoản và gửi lời mời kích hoạt.",
                    )
                email = raw_email
            else:
                email = raw_email if raw_email else f"{emp_id.lower()}@company.vn"

            if email:
                email_exists = conn.execute(
                    "SELECT 1 FROM employees WHERE LOWER(email) = ?",
                    (email,),
                ).fetchone()
                if email_exists:
                    conn.rollback()
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail=f"Email {email} đã được sử dụng bởi nhân viên khác.",
                    )
                if payload.create_account_and_invite:
                    user_email_exists = conn.execute(
                        "SELECT 1 FROM users WHERE LOWER(username) = ?",
                        (email,),
                    ).fetchone()
                    if user_email_exists:
                        conn.rollback()
                        raise HTTPException(
                            status_code=status.HTTP_409_CONFLICT,
                            detail=f"Email {email} đã thuộc một tài khoản đăng nhập khác trong hệ thống.",
                        )

            conn.execute(
                """
                INSERT INTO employees (
                    employee_id, full_name, department_id, position, manager_id,
                    start_date, annual_leave_balance, role, employment_status, email, phone
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, ?)
                """,
                (
                    emp_id,
                    payload.full_name.strip(),
                    payload.department_id,
                    payload.position.strip(),
                    validated_manager_id,
                    payload.start_date,
                    payload.annual_leave_balance,
                    payload.role.value,
                    email,
                    payload.phone,
                ),
            )
            audit_after = {
                **payload.model_dump(mode="json"),
                "employee_id": emp_id,
                "manager_id": validated_manager_id,
                "email": email,
                "auto_generated": is_auto_generated,
            }
            write_activity_log(
                conn,
                actor_user_id=current_user.user_id,
                action="create_employee",
                entity_type="employee",
                entity_id=emp_id,
                after_obj=audit_after,
            )
            conn.commit()

            response_payload: Dict[str, Any] = {
                "status": "ok",
                "employee_id": emp_id,
                "auto_generated": is_auto_generated,
                "email": email,
            }
            if payload.create_account_and_invite:
                account_res = create_account_for_employee_and_invite(
                    conn,
                    actor=current_user,
                    employee_id=emp_id,
                    send_invite=True,
                    raise_on_provider_error=False,
                )
                if account_res.get("account_created"):
                    notify_account_created(
                        conn,
                        new_user_id=account_res["user_id"],
                        username=account_res["username"],
                        employee_id=emp_id,
                        employee_name=payload.full_name.strip(),
                        role_code=payload.role.value,
                        actor_user_id=current_user.user_id,
                        actor_name=current_user.full_name,
                    )
                response_payload["account"] = account_res
                response_payload["invitation"] = account_res.get("invitation")
            return response_payload
        except HTTPException:
            conn.rollback()
            raise
        except DB_INTEGRITY_ERRORS:
            conn.rollback()
            if payload.email:
                cand_email = payload.email.strip().lower()
                if conn.execute("SELECT 1 FROM employees WHERE LOWER(email) = ?", (cand_email,)).fetchone():
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail=f"Email {cand_email} đã được sử dụng bởi nhân viên khác.",
                    )
            if is_auto_generated and attempt < max_attempts - 1:
                time.sleep(0.02 * (attempt + 1))
                continue
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Mã nhân viên {last_emp_id} đã tồn tại hoặc xung đột khi tạo đồng thời. Vui lòng thử lại.",
            )
        except sqlite3.OperationalError as exc:
            conn.rollback()
            if "locked" in str(exc).lower() and attempt < max_attempts - 1:
                time.sleep(0.03 * (attempt + 1))
                continue
            raise
        except Exception:
            conn.rollback()
            raise

    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail="Không thể cấp mã nhân viên duy nhất do tranh chấp đồng thời. Vui lòng thử lại.",
    )


@router.patch("/employees/{employee_id}")
def update_employee(
    employee_id: str,
    payload: EmployeeUpdateRequest,
    current_user: AuthenticatedUser = Depends(require_permissions("employee.manage")),
    conn: sqlite3.Connection = Depends(get_db_dependency),
):
    updates = payload.model_dump(exclude_unset=True, mode="json")

    begin_write_transaction(conn)
    try:
        emp_lock_suffix = " FOR UPDATE" if is_postgres_connection(conn) else ""
        existing = conn.execute(
            f"SELECT * FROM employees WHERE employee_id = ?{emp_lock_suffix}",
            (employee_id,),
        ).fetchone()
        if not existing:
            conn.rollback()
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy nhân viên.")

        before_dict = dict(existing)

        # BUG-02: Unconditionally block HR (callers without role.manage) from modifying ANY field
        # of an Admin or Executive employee profile, and audit-log the denied attempt.
        if before_dict["role"] in PRIVILEGED_SYSTEM_ROLES and not current_user.has_permission("role.manage"):
            conn.rollback()
            write_activity_log(
                conn,
                actor_user_id=current_user.user_id,
                action="deny_privileged_employee_update",
                entity_type="employee",
                entity_id=employee_id,
                before_obj={"target_role": before_dict["role"], "actor_role": current_user.role.value},
                after_obj={
                    "denied": True,
                    "reason": "hr_cannot_modify_privileged_employee",
                    "attempted_fields": sorted(updates.keys()),
                },
            )
            conn.commit()
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Nhân sự (HR) không có quyền chỉnh sửa hồ sơ nhân sự thuộc vai trò Admin hoặc Executive.",
            )

        # BUG-02 Req #5: Role changes are forbidden via employee profile PATCH outside account governance.
        # Keep unchanged same-role values as no-op for backward compatibility with existing edit modal.
        if "role" in updates:
            requested_role = updates["role"]
            if requested_role == before_dict["role"]:
                updates.pop("role", None)
            else:
                conn.rollback()
                write_activity_log(
                    conn,
                    actor_user_id=current_user.user_id,
                    action="deny_employee_role_change",
                    entity_type="employee",
                    entity_id=employee_id,
                    before_obj={"current_role": before_dict["role"], "actor_role": current_user.role.value},
                    after_obj={
                        "denied": True,
                        "reason": "role_change_outside_account_management",
                        "attempted_role": requested_role,
                    },
                )
                conn.commit()
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Không cho phép thay đổi vai trò (role) qua API hồ sơ nhân viên. Vui lòng thực hiện qua luồng Quản trị tài khoản.",
                )

        if not updates:
            conn.rollback()
            return {"status": "ok", "employee_id": employee_id, "employee": before_dict}

        linked_user = conn.execute(
            f"SELECT user_id, username, is_active, auth_user_id FROM users WHERE employee_id = ?{emp_lock_suffix}",
            (employee_id,),
        ).fetchone()

        # Protect the last active Admin and last active HR account atomically
        if linked_user and linked_user["is_active"] == 1:
            for protected_role, label in [("admin", "Quản trị viên (Admin)"), ("hr", "HR")]:
                if before_dict["role"] == protected_role:
                    demoting = "role" in updates and updates["role"] != protected_role
                    deactivating = "employment_status" in updates and updates["employment_status"] != "active"
                    if (demoting or deactivating) and _count_active_accounts_by_role(
                        conn, protected_role, exclude_user_id=linked_user["user_id"], for_update=True
                    ) == 0:
                        conn.rollback()
                        raise HTTPException(
                            status_code=status.HTTP_400_BAD_REQUEST,
                            detail=f"Không thể hạ quyền hoặc ngừng hoạt động tài khoản {label} cuối cùng còn hoạt động.",
                        )

        if "department_id" in updates:
            dept = conn.execute("SELECT 1 FROM departments WHERE department_id = ?", (updates["department_id"],)).fetchone()
            if not dept:
                conn.rollback()
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Phòng ban không hợp lệ.")

        if "manager_id" in updates:
            try:
                updates["manager_id"] = _validate_direct_manager(conn, updates["manager_id"], employee_id)
            except HTTPException:
                conn.rollback()
                raise

        set_clauses = [f"{col} = ?" for col in updates.keys()]
        values = list(updates.values()) + [employee_id]
        conn.execute(f"UPDATE employees SET {', '.join(set_clauses)} WHERE employee_id = ?", values)

        if "role" in updates and linked_user:
            sync_user_role_mapping(conn, linked_user["user_id"], updates["role"], assigned_by_user_id=current_user.user_id)

        after_row = conn.execute("SELECT * FROM employees WHERE employee_id = ?", (employee_id,)).fetchone()
        after_emp = dict(after_row)
        email_mismatch = False
        email_mismatch_warning = None
        if linked_user:
            emp_email_norm = normalize_email(after_emp.get("email"))
            user_email_norm = normalize_email(linked_user["username"])
            if emp_email_norm and user_email_norm and emp_email_norm != user_email_norm:
                email_mismatch = True
                email_mismatch_warning = (
                    f"Email hồ sơ nhân viên ({emp_email_norm}) đang khác email đăng nhập ({user_email_norm}). "
                    "Hệ thống không tự ý đổi email Supabase Auth — vui lòng dùng chức năng Đổi email trong Quản lý tài khoản để đồng bộ an toàn."
                )

        write_activity_log(
            conn,
            actor_user_id=current_user.user_id,
            action="update_employee",
            entity_type="employee",
            entity_id=employee_id,
            before_obj=before_dict,
            after_obj={**after_emp, "email_mismatch_detected": email_mismatch},
        )
        conn.commit()
        return {
            "status": "ok",
            "employee": after_emp,
            "email_mismatch": email_mismatch,
            "email_mismatch_warning": email_mismatch_warning,
        }
    except HTTPException:
        raise
    except Exception:
        conn.rollback()
        raise


# =============================================================================
# 3. ACCOUNTS MANAGEMENT (ADMIN FULL 5-ROLE + LAST-ADMIN PROTECTION; HR SCOPED)
# =============================================================================

@router.get("/accounts")
def list_accounts(
    search: Optional[str] = Query(default=None),
    role: Optional[str] = Query(default=None),
    auth_status: Optional[str] = Query(default=None),
    current_user: AuthenticatedUser = Depends(require_permissions("account.manage", "account.manage.business")),
    conn: sqlite3.Connection = Depends(get_db_dependency),
):
    sync_expired_invitations(conn)
    is_system_admin = current_user.has_permission("account.manage")
    where_clauses = ["1 = 1"]
    params: List[Any] = []

    if not is_system_admin:
        # HR business scope strictly excludes admin & executive system accounts
        where_clauses.append("e.role IN ('employee', 'manager', 'hr')")
    if role and role != "all":
        if not is_system_admin and role in PRIVILEGED_SYSTEM_ROLES:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Nhân sự (HR) không có quyền truy cập tài khoản Admin hoặc Executive.",
            )
        where_clauses.append("e.role = ?")
        params.append(role)
    if auth_status and auth_status != "all":
        where_clauses.append("u.auth_status = ?")
        params.append(auth_status)
    if search:
        like = f"%{search.strip()}%"
        where_clauses.append("(u.username LIKE ? OR e.employee_id LIKE ? OR e.full_name LIKE ? OR e.email LIKE ?)")
        params.extend([like, like, like, like])

    rows = conn.execute(
        f"""
        SELECT
            u.user_id,
            u.username,
            u.employee_id,
            e.full_name,
            e.department_id,
            d.name AS department_name,
            e.role,
            e.email AS employee_email,
            u.is_active,
            e.employment_status,
            u.must_change_password,
            u.auth_user_id,
            u.auth_status,
            u.invited_at,
            u.invite_expires_at,
            u.activated_at,
            u.auth_last_error,
            u.legacy_login_disabled_at,
            u.last_login_at,
            u.created_at
        FROM users u
        JOIN employees e ON e.employee_id = u.employee_id
        JOIN departments d ON d.department_id = e.department_id
        WHERE {' AND '.join(where_clauses)}
        ORDER BY u.user_id
        """,
        params,
    ).fetchall()

    latest_inv_by_user: Dict[str, Dict[str, Any]] = {}
    for inv in conn.execute(
        """
        SELECT invitation_id, user_id, invitation_status, sent_at, expires_at,
               accepted_at, revoked_at, resend_count, last_error
        FROM account_invitations
        ORDER BY invitation_id DESC
        """
    ).fetchall():
        uid = str(inv["user_id"])
        if uid not in latest_inv_by_user:
            d_inv = dict(inv)
            for k in ("sent_at", "expires_at", "accepted_at", "revoked_at"):
                v = d_inv.get(k)
                d_inv[k] = v.isoformat() if hasattr(v, "isoformat") else (str(v) if v is not None else None)
            latest_inv_by_user[uid] = d_inv

    items = []
    for r in rows:
        item = dict(r)
        if item.get("auth_user_id"):
            item["auth_user_id"] = str(item["auth_user_id"])
        for k in ("invited_at", "invite_expires_at", "activated_at", "legacy_login_disabled_at", "last_login_at", "created_at"):
            v = item.get(k)
            item[k] = v.isoformat() if hasattr(v, "isoformat") else (str(v) if v is not None else None)
        st = str(item.get("auth_status") or "legacy")
        item["auth_status"] = st
        item["auth_provider"] = "supabase" if (st == "active" or item.get("auth_user_id")) else "legacy"
        u_em = normalize_email(item.get("username"))
        e_em = normalize_email(item.get("employee_email"))
        item["email_mismatch"] = bool(u_em and e_em and u_em != e_em)
        item["latest_invitation"] = latest_inv_by_user.get(item["user_id"])
        items.append(item)

    return {
        "total": len(items),
        "can_manage_all_roles": is_system_admin,
        "auth_migration_mode": settings.auth_migration_mode,
        "supabase_auth_enabled": settings.supabase_auth_enabled,
        "smtp_configured": settings.supabase_smtp_configured,
        "assignable_roles": (
            ["employee", "manager", "hr", "executive", "admin"]
            if is_system_admin
            else ["employee", "manager", "hr"]
        ),
        "items": items,
    }


@router.get("/accounts/unlinked-employees")
def list_unlinked_employees_for_accounts(
    current_user: AuthenticatedUser = Depends(require_permissions("account.manage", "account.manage.business")),
    conn: sqlite3.Connection = Depends(get_db_dependency),
):
    """Minimal identity list of employees without login accounts so Admin never needs HR business /api/employees access."""
    is_system_admin = current_user.has_permission("account.manage")
    role_filter = "" if is_system_admin else "AND e.role IN ('employee', 'manager', 'hr')"
    rows = conn.execute(
        f"""
        SELECT e.employee_id, e.full_name, e.email, d.name AS department_name, e.role
        FROM employees e
        JOIN departments d ON d.department_id = e.department_id
        LEFT JOIN users u ON u.employee_id = e.employee_id
        WHERE u.user_id IS NULL
          AND e.employment_status = 'active'
          {role_filter}
        ORDER BY e.employee_id
        """
    ).fetchall()
    return {"total": len(rows), "items": [dict(r) for r in rows]}


@router.post("/employees/{employee_id}/create-and-invite-account", status_code=status.HTTP_201_CREATED)
def create_and_invite_account_for_employee(
    employee_id: str,
    current_user: AuthenticatedUser = Depends(require_permissions("account.manage", "account.manage.business")),
    conn: sqlite3.Connection = Depends(get_db_dependency),
):
    """Create a passwordless Supabase Auth account for an existing unlinked employee and send invite email."""
    res = create_account_for_employee_and_invite(
        conn,
        actor=current_user,
        employee_id=employee_id,
        send_invite=True,
        raise_on_provider_error=False,
    )
    if res.get("account_created"):
        emp = conn.execute("SELECT full_name FROM employees WHERE employee_id = ?", (employee_id,)).fetchone()
        notify_account_created(
            conn,
            new_user_id=res["user_id"],
            username=res["username"],
            employee_id=employee_id,
            employee_name=str(emp["full_name"] if emp else employee_id),
            role_code=res["role"],
            actor_user_id=current_user.user_id,
            actor_name=current_user.full_name,
        )
    return {"status": "ok", **res}


@router.post("/accounts", status_code=status.HTTP_201_CREATED)
def create_account(
    payload: AccountCreateRequest,
    current_user: AuthenticatedUser = Depends(require_permissions("account.manage", "account.manage.business")),
    conn: sqlite3.Connection = Depends(get_db_dependency),
):
    is_system_admin = current_user.has_permission("account.manage")
    username = payload.username.strip().lower()
    emp = conn.execute(
        "SELECT employee_id, full_name, role, email FROM employees WHERE employee_id = ?",
        (payload.employee_id,),
    ).fetchone()
    if not emp:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy nhân viên để liên kết tài khoản.")

    target_role = payload.role.value if payload.role else emp["role"]
    if not is_system_admin and (emp["role"] in PRIVILEGED_SYSTEM_ROLES or target_role in PRIVILEGED_SYSTEM_ROLES):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Nhân sự (HR) không có quyền tạo tài khoản với vai trò Admin hoặc Executive.",
        )

    if conn.execute("SELECT 1 FROM users WHERE LOWER(username) = ?", (username,)).fetchone():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Tên đăng nhập đã tồn tại.")
    if conn.execute("SELECT 1 FROM users WHERE employee_id = ?", (payload.employee_id,)).fetchone():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Nhân viên này đã có tài khoản đăng nhập.")

    effective_mode = payload.auth_mode or ("legacy" if payload.password else "supabase_invite")
    if effective_mode == "legacy":
        if settings.auth_migration_mode == "supabase_only":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Hệ thống đã bật chế độ supabase_only — không được phép tạo tài khoản legacy mới.",
            )
        if not payload.password:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Tài khoản legacy yêu cầu mật khẩu tối thiểu 6 ký tự.",
            )
    else:
        if not is_valid_email(username):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Tài khoản Supabase Auth yêu cầu tên đăng nhập là địa chỉ email hợp lệ.",
            )

    if payload.role and payload.role.value != emp["role"]:
        conn.execute("UPDATE employees SET role = ? WHERE employee_id = ?", (target_role, payload.employee_id))

    user_id = f"USR-{uuid.uuid4().hex[:8].upper()}"
    if effective_mode == "legacy":
        pwd_hash = hash_password(payload.password or "")
        conn.execute(
            """
            INSERT INTO users (user_id, username, password_hash, employee_id, is_active, must_change_password, auth_status)
            VALUES (?, ?, ?, ?, 1, ?, 'legacy')
            """,
            (user_id, username, pwd_hash, payload.employee_id, 1 if payload.must_change_password else 0),
        )
    else:
        if not emp["email"]:
            conn.execute("UPDATE employees SET email = ? WHERE employee_id = ?", (username, payload.employee_id))
        conn.execute(
            """
            INSERT INTO users (user_id, username, password_hash, employee_id, is_active, must_change_password, auth_status)
            VALUES (?, ?, NULL, ?, 1, 0, 'invitation_pending')
            """,
            (user_id, username, payload.employee_id),
        )

    sync_user_role_mapping(conn, user_id, target_role, assigned_by_user_id=current_user.user_id)
    write_activity_log(
        conn,
        actor_user_id=current_user.user_id,
        action="create_account",
        entity_type="user",
        entity_id=user_id,
        after_obj={
            "username": username,
            "employee_id": payload.employee_id,
            "role": target_role,
            "auth_mode": effective_mode,
        },
    )
    conn.commit()

    invitation_result = None
    final_auth_status = "legacy" if effective_mode == "legacy" else "invitation_pending"
    if effective_mode == "supabase_invite":
        invitation_result = send_account_invitation(
            conn,
            actor=current_user,
            user_id=user_id,
            is_resend=False,
            raise_on_provider_error=False,
        )
        final_auth_status = invitation_result.get("auth_status", "invitation_pending")

    notify_account_created(
        conn,
        new_user_id=user_id,
        username=username,
        employee_id=payload.employee_id,
        employee_name=str(emp["full_name"] or payload.employee_id),
        role_code=target_role,
        actor_user_id=current_user.user_id,
        actor_name=current_user.full_name,
    )
    return {
        "status": "ok",
        "user_id": user_id,
        "username": username,
        "employee_id": payload.employee_id,
        "role": target_role,
        "auth_mode": effective_mode,
        "auth_status": final_auth_status,
        "invitation": invitation_result,
    }


@router.get("/accounts/migration/dry-run")
def get_account_migration_dry_run(
    current_user: AuthenticatedUser = Depends(require_permissions("account.manage")),
    conn: sqlite3.Connection = Depends(get_db_dependency),
):
    """Admin-only dry-run audit for migrating legacy accounts to Supabase Auth (sends ZERO emails)."""
    return build_migration_dry_run(conn)


@router.post("/accounts/migration/invite")
def invite_single_migration_account(
    payload: MigrationSingleInviteRequest,
    current_user: AuthenticatedUser = Depends(require_permissions("account.manage")),
    conn: sqlite3.Connection = Depends(get_db_dependency),
):
    """Admin-only single-account migration invitation (supports existing user_id or unlinked employee_id)."""
    if payload.user_id:
        res = send_account_invitation(
            conn,
            actor=current_user,
            user_id=payload.user_id,
            is_resend=False,
            raise_on_provider_error=False,
        )
        return {"status": "ok" if res.get("sent") else "failed", **res}
    if payload.employee_id:
        res = create_account_for_employee_and_invite(
            conn,
            actor=current_user,
            employee_id=payload.employee_id,
            send_invite=True,
            raise_on_provider_error=False,
        )
        return {"status": "ok", **res}
    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="Cần truyền user_id hoặc employee_id để gửi lời mời di chuyển tài khoản.",
    )


@router.post("/accounts/migration/bulk-invite")
def bulk_invite_migration_accounts(
    payload: MigrationBulkInviteRequest,
    current_user: AuthenticatedUser = Depends(require_permissions("account.manage")),
    conn: sqlite3.Connection = Depends(get_db_dependency),
):
    """Admin-only controlled batch invitation (requires confirm=true to dispatch emails)."""
    return execute_bulk_migration_invites(
        conn,
        actor=current_user,
        user_ids=payload.user_ids,
        confirm=payload.confirm,
        max_batch_size=payload.max_batch_size,
        delay_ms=payload.delay_ms,
    )


@router.post("/accounts/{user_id}/invite")
def invite_account(
    user_id: str,
    current_user: AuthenticatedUser = Depends(require_permissions("account.manage", "account.manage.business")),
    conn: sqlite3.Connection = Depends(get_db_dependency),
):
    res = send_account_invitation(
        conn,
        actor=current_user,
        user_id=user_id,
        is_resend=False,
        raise_on_provider_error=False,
    )
    return {"status": "ok" if res.get("sent") else "failed", **res}


@router.post("/accounts/{user_id}/resend-invitation")
def resend_invitation(
    user_id: str,
    current_user: AuthenticatedUser = Depends(require_permissions("account.manage", "account.manage.business")),
    conn: sqlite3.Connection = Depends(get_db_dependency),
):
    res = send_account_invitation(
        conn,
        actor=current_user,
        user_id=user_id,
        is_resend=True,
        raise_on_provider_error=False,
    )
    return {"status": "ok" if res.get("sent") else "failed", **res}


@router.post("/accounts/{user_id}/revoke-invitation")
def revoke_invitation_endpoint(
    user_id: str,
    payload: AccountRevokeInvitationRequest = AccountRevokeInvitationRequest(),
    current_user: AuthenticatedUser = Depends(require_permissions("account.manage", "account.manage.business")),
    conn: sqlite3.Connection = Depends(get_db_dependency),
):
    return revoke_account_invitation(
        conn,
        actor=current_user,
        user_id=user_id,
        delete_pending_auth_user=payload.delete_pending_auth_user,
        reason=payload.reason,
    )


@router.get("/accounts/{user_id}/invitations")
def get_account_invitations(
    user_id: str,
    current_user: AuthenticatedUser = Depends(require_permissions("account.manage", "account.manage.business")),
    conn: sqlite3.Connection = Depends(get_db_dependency),
):
    return list_account_invitations_history(conn, actor=current_user, user_id=user_id)


@router.post("/accounts/{user_id}/link-auth-user")
def link_auth_user_endpoint(
    user_id: str,
    payload: LinkExistingAuthUserRequest,
    current_user: AuthenticatedUser = Depends(require_permissions("account.manage")),
    conn: sqlite3.Connection = Depends(get_db_dependency),
):
    return link_existing_auth_user(
        conn,
        actor=current_user,
        user_id=user_id,
        auth_user_id=payload.auth_user_id,
        confirm_identity_verified=payload.confirm_identity_verified,
    )


@router.post("/accounts/{user_id}/change-email")
def change_account_email_endpoint(
    user_id: str,
    payload: AccountChangeEmailRequest,
    current_user: AuthenticatedUser = Depends(require_permissions("account.manage", "account.manage.business")),
    conn: sqlite3.Connection = Depends(get_db_dependency),
):
    return change_account_email(
        conn,
        actor=current_user,
        user_id=user_id,
        new_email=payload.new_email,
        sync_supabase_auth=payload.sync_supabase_auth,
    )


@router.patch("/accounts/{user_id}")
def update_account(
    user_id: str,
    payload: AccountUpdateRequest,
    current_user: AuthenticatedUser = Depends(require_permissions("account.manage", "account.manage.business")),
    conn: sqlite3.Connection = Depends(get_db_dependency),
):
    is_system_admin = current_user.has_permission("account.manage")
    begin_write_transaction(conn)
    try:
        lock_suffix = " FOR UPDATE" if is_postgres_connection(conn) else ""
        existing = conn.execute(
            f"""
            SELECT u.user_id, u.username, u.employee_id, u.is_active, u.must_change_password,
                   u.auth_user_id, u.auth_status, u.activated_at, u.legacy_login_disabled_at,
                   e.role, e.employment_status
            FROM users u
            JOIN employees e ON e.employee_id = u.employee_id
            WHERE u.user_id = ?{lock_suffix}
            """,
            (user_id,),
        ).fetchone()
        if not existing:
            conn.rollback()
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy tài khoản.")

        # HR MUST NOT modify admin/executive accounts or promote anyone to admin/executive
        if not is_system_admin:
            if existing["role"] in PRIVILEGED_SYSTEM_ROLES:
                conn.rollback()
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Nhân sự (HR) không có quyền chỉnh sửa hoặc khóa tài khoản Admin/Executive.",
                )
            if payload.role is not None and payload.role.value in PRIVILEGED_SYSTEM_ROLES:
                conn.rollback()
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Nhân sự (HR) không được phép nâng quyền tài khoản lên Admin hoặc Executive.",
                )

        if payload.reset_password is not None and (
            existing["auth_status"] == "active" or existing["legacy_login_disabled_at"] is not None
        ):
            conn.rollback()
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Tài khoản đã chuyển sang Supabase Auth — không đặt mật khẩu cục bộ. Hãy dùng luồng Quên mật khẩu (Password Recovery).",
            )

        before_obj = {
            "user_id": existing["user_id"],
            "username": existing["username"],
            "employee_id": existing["employee_id"],
            "is_active": existing["is_active"],
            "must_change_password": existing["must_change_password"],
            "auth_status": existing["auth_status"],
            "role": existing["role"],
        }

        # Protect last active Admin account (including self-lock) AND last active HR account atomically
        if existing["is_active"] == 1:
            for protected_role, label in [("admin", "Quản trị viên (Admin)"), ("hr", "HR")]:
                if existing["role"] == protected_role:
                    locking = payload.is_active is False
                    demoting = payload.role is not None and payload.role.value != protected_role
                    if (locking or demoting) and _count_active_accounts_by_role(
                        conn, protected_role, exclude_user_id=user_id, for_update=True
                    ) == 0:
                        conn.rollback()
                        raise HTTPException(
                            status_code=status.HTTP_400_BAD_REQUEST,
                            detail=f"Không thể khóa hoặc hạ quyền tài khoản {label} cuối cùng còn hoạt động.",
                        )

        if payload.role is not None:
            conn.execute(
                "UPDATE employees SET role = ? WHERE employee_id = ?",
                (payload.role.value, existing["employee_id"]),
            )
            sync_user_role_mapping(conn, user_id, payload.role.value, assigned_by_user_id=current_user.user_id)
        if payload.is_active is not None:
            if not payload.is_active:
                next_auth_status = "disabled"
            elif existing["activated_at"] is not None:
                next_auth_status = "active"
            elif existing["auth_user_id"] is not None:
                next_auth_status = "invitation_pending"
            else:
                next_auth_status = "legacy"
            conn.execute(
                "UPDATE users SET is_active = ?, auth_status = ? WHERE user_id = ?",
                (1 if payload.is_active else 0, next_auth_status, user_id),
            )
        if payload.reset_password is not None:
            new_hash = hash_password(payload.reset_password)
            must_change = 1 if (payload.must_change_password is None or payload.must_change_password) else 0
            conn.execute(
                "UPDATE users SET password_hash = ?, must_change_password = ? WHERE user_id = ?",
                (new_hash, must_change, user_id),
            )
        elif payload.must_change_password is not None:
            conn.execute(
                "UPDATE users SET must_change_password = ? WHERE user_id = ?",
                (1 if payload.must_change_password else 0, user_id),
            )

        after_row = conn.execute(
            """
            SELECT u.user_id, u.username, u.employee_id, u.is_active, u.must_change_password,
                   u.auth_user_id, u.auth_status, e.role
            FROM users u
            JOIN employees e ON e.employee_id = u.employee_id
            WHERE u.user_id = ?
            """,
            (user_id,),
        ).fetchone()

        after_dict = dict(after_row)
        if after_dict.get("auth_user_id"):
            after_dict["auth_user_id"] = str(after_dict["auth_user_id"])
        after_obj = dict(after_dict)
        if payload.reset_password is not None:
            after_obj["password_reset"] = True  # Never log plaintext password!

        action_name = "change_role" if (payload.role is not None and payload.role.value != existing["role"]) else "update_account"
        write_activity_log(
            conn,
            actor_user_id=current_user.user_id,
            action=action_name,
            entity_type="user",
            entity_id=user_id,
            before_obj=before_obj,
            after_obj=after_obj,
        )
        conn.commit()

        # Sync Supabase Auth ban state cleanly outside DB transaction when linked
        if payload.is_active is not None and existing["auth_user_id"]:
            sb = get_supabase_auth_service()
            if sb.is_admin_configured():
                try:
                    sb.set_user_banned(str(existing["auth_user_id"]), banned=not payload.is_active)
                except Exception:
                    pass

        return {"status": "ok", "account": after_dict}
    except HTTPException:
        raise
    except Exception:
        conn.rollback()
        raise


# =============================================================================
# 4. ACTIVITY AUDIT LOGS (ADMIN FULL; HR BUSINESS AUDIT ONLY)
# =============================================================================

@router.get("/audit/activity")
def list_activity_logs(
    action: Optional[str] = Query(default=None),
    entity_type: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    current_user: AuthenticatedUser = Depends(require_permissions("audit.read", "audit.read.business")),
    conn: sqlite3.Connection = Depends(get_db_dependency),
):
    is_full_audit = current_user.has_permission("audit.read")
    where_clauses = ["1 = 1"]
    params: List[Any] = []

    if not is_full_audit:
        placeholders = ", ".join("?" for _ in TECHNICAL_AUDIT_ACTIONS)
        where_clauses.append(f"al.action NOT IN ({placeholders})")
        params.extend(TECHNICAL_AUDIT_ACTIONS)
    if action and action != "all":
        where_clauses.append("al.action = ?")
        params.append(action)
    if entity_type and entity_type != "all":
        where_clauses.append("al.entity_type = ?")
        params.append(entity_type)

    rows = conn.execute(
        f"""
        SELECT al.id, al.actor_user_id, u.username AS actor_username, al.action,
               al.entity_type, al.entity_id, al.before_json, al.after_json, al.created_at
        FROM activity_logs al
        LEFT JOIN users u ON u.user_id = al.actor_user_id
        WHERE {' AND '.join(where_clauses)}
        ORDER BY al.id DESC
        LIMIT ?
        """,
        [*params, limit],
    ).fetchall()
    return {"total": len(rows), "scope": "system" if is_full_audit else "business", "items": [dict(r) for r in rows]}
