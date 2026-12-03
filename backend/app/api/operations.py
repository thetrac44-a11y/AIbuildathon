from __future__ import annotations

import datetime
import logging
import sqlite3
from typing import Any, Dict, List, Optional, Tuple
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import Response

from app.core.security import (
    AuthenticatedUser,
    assert_scoped_record_access,
    begin_write_transaction,
    build_effective_scope_filter,
    get_current_user,
    get_db_dependency,
    require_permissions,
    require_roles,
    resolve_domain_effective_scope,
    resolve_scoped_department_filter,
    write_activity_log,
)
from app.db.connection import is_postgres_connection
from app.schemas.common import RoleEnum
from app.schemas.operations import (
    AttendanceAdjustRequest,
    ImportConfirmRequest,
    LeaveCreateRequest,
    LeaveReviewRequest,
)
from app.services.import_service import (
    ImportConflictError,
    confirm_staged_import,
    ensure_import_logs_columns,
    export_batch_errors_csv,
    generate_template_xlsx,
    get_import_log_detail,
    stage_and_validate_import,
)
from app.services.attendance_evidence_service import (
    get_attendance_evidence_summary_map,
    write_review_audit_log,
)
from app.services.leave_service import (
    calculate_hourly_leave_duration,
    check_leave_overlap,
    format_days_vn,
    get_employee_shift_policy,
    round_leave_days,
)
from app.services.notification_service import (
    notify_attendance_updated,
    notify_leave_cancelled,
    notify_leave_created,
    notify_leave_reviewed,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["attendance-leave-import"])


def _parse_attendance_timestamp(raw_value: Optional[str], field_name: str) -> Tuple[Optional[str], Optional[datetime.datetime]]:
    """Validate and normalize attendance timestamp to 'YYYY-MM-DD HH:MM:SS' (empty string clears to None)."""
    if raw_value is None:
        return None, None
    cleaned = raw_value.strip()
    if cleaned == "":
        return None, None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            dt = datetime.datetime.strptime(cleaned, fmt)
            return dt.strftime("%Y-%m-%d %H:%M:%S"), dt
        except ValueError:
            continue
    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail=f"Định dạng {field_name} không hợp lệ (yêu cầu YYYY-MM-DD HH:MM:SS).",
    )


# =============================================================================
# 1. ATTENDANCE HISTORY (READ-ONLY, RBAC-SCOPED)
# =============================================================================

@router.get("/attendance")
def list_attendance(
    period: Optional[str] = Query(default=None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
    date_from: Optional[str] = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    date_to: Optional[str] = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    status_filter: Optional[str] = Query(default="all", alias="status"),
    source: Optional[str] = Query(default=None),
    department_id: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=200),
    current_user: AuthenticatedUser = Depends(
        require_permissions("attendance.read.self", "attendance.read.department", "attendance.read.all")
    ),
    conn: sqlite3.Connection = Depends(get_db_dependency),
) -> Dict[str, Any]:
    effective_scope = resolve_domain_effective_scope(
        current_user,
        self_perms=("attendance.read.self",),
        dept_perms=("attendance.read.department",),
        all_perms=("attendance.read.all",),
    )
    effective_dept = resolve_scoped_department_filter(current_user, effective_scope, department_id)
    scope_sql, scope_params = build_effective_scope_filter(
        current_user, effective_scope, "employee_id", "department_id"
    )

    where_clauses = [scope_sql]
    params: List[Any] = [*scope_params]

    if effective_scope == "all" and effective_dept:
        where_clauses.append("department_id = ?")
        params.append(effective_dept)
    if period:
        where_clauses.append("period = ?")
        params.append(period)
    if date_from:
        where_clauses.append("work_date >= ?")
        params.append(date_from)
    if date_to:
        where_clauses.append("work_date <= ?")
        params.append(date_to)
    if source and source != "all":
        where_clauses.append("source = ?")
        params.append(source.strip())

    if status_filter and status_filter != "all":
        if status_filter == "on_time":
            where_clauses.append("status = 'present' AND is_late = 0 AND check_in IS NOT NULL AND check_out IS NOT NULL")
        elif status_filter == "late":
            where_clauses.append("is_late = 1")
        elif status_filter == "missing_punch":
            where_clauses.append("status = 'present' AND (check_in IS NULL OR check_out IS NULL)")
        elif status_filter in ("present", "absent", "on_leave", "holiday", "weekend"):
            where_clauses.append("status = ?")
            params.append(status_filter)

    if search and effective_scope != "self":
        like = f"%{search.strip()}%"
        where_clauses.append("(employee_id LIKE ? OR full_name LIKE ?)")
        params.extend([like, like])

    where_str = " AND ".join(where_clauses)
    total = int(conn.execute(f"SELECT COUNT(*) FROM v_attendance_daily WHERE {where_str}", params).fetchone()[0])

    offset = (page - 1) * page_size
    rows = conn.execute(
        f"""
        SELECT
            id, employee_id, full_name, department_id, department_name,
            work_date, period, check_in, check_out, work_hours, late_minutes,
            is_late, status, source, is_weekend, is_holiday,
            EXISTS(SELECT 1 FROM v_unexcused_absences u WHERE u.employee_id=v_attendance_daily.employee_id
                   AND u.work_date=v_attendance_daily.work_date) AS unexcused
        FROM v_attendance_daily
        WHERE {where_str}
        ORDER BY work_date DESC, employee_id ASC
        LIMIT ? OFFSET ?
        """,
        [*params, page_size, offset],
    ).fetchall()

    items = [dict(r) for r in rows]
    ev_map = get_attendance_evidence_summary_map(conn, [int(it["id"]) for it in items])

    # Batch-check related R1–R8 anomaly counts per (employee_id, period)
    emp_periods = {(str(it["employee_id"]), str(it["period"])) for it in items}
    anom_counts: Dict[Tuple[str, str], int] = {}
    if emp_periods:
        emp_ids = sorted({ep[0] for ep in emp_periods})
        periods = sorted({ep[1] for ep in emp_periods})
        e_ph = ", ".join(["?"] * len(emp_ids))
        p_ph = ", ".join(["?"] * len(periods))
        a_rows = conn.execute(
            f"""
            SELECT employee_id, period, COUNT(*) AS cnt
            FROM anomalies
            WHERE employee_id IN ({e_ph}) AND period IN ({p_ph})
            GROUP BY employee_id, period
            """,
            [*emp_ids, *periods],
        ).fetchall()
        for ar in a_rows:
            anom_counts[(str(ar["employee_id"]), str(ar["period"]))] = int(ar["cnt"])

    for it in items:
        ev_info = ev_map.get(int(it["id"]), {"evidence_status": "none", "evidence_count": 0})
        it["evidence_status"] = ev_info["evidence_status"]
        it["evidence_count"] = ev_info["evidence_count"]
        it["anomaly_count"] = anom_counts.get((str(it["employee_id"]), str(it["period"])), 0)
        it["is_immutable"] = True

    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": max(1, (total + page_size - 1) // page_size),
        "items": items,
    }


@router.get("/attendance/{record_id}")
def get_attendance_detail(
    record_id: int,
    current_user: AuthenticatedUser = Depends(
        require_permissions("attendance.read.self", "attendance.read.department", "attendance.read.all")
    ),
    conn: sqlite3.Connection = Depends(get_db_dependency),
):
    effective_scope = resolve_domain_effective_scope(
        current_user,
        self_perms=("attendance.read.self",),
        dept_perms=("attendance.read.department",),
        all_perms=("attendance.read.all",),
    )
    if effective_scope == "none":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Tài khoản hiện tại không có quyền xem dữ liệu chấm công nghiệp vụ.",
        )
    row = conn.execute("SELECT * FROM v_attendance_daily WHERE id = ?", (record_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy bản ghi chấm công.")
    assert_scoped_record_access(
        current_user,
        effective_scope,
        record_employee_id=row["employee_id"],
        record_department_id=row["department_id"],
    )
    detail = dict(row)
    ev_info = get_attendance_evidence_summary_map(conn, [int(detail["id"])]).get(
        int(detail["id"]), {"evidence_status": "none", "evidence_count": 0}
    )
    detail["evidence_status"] = ev_info["evidence_status"]
    detail["evidence_count"] = ev_info["evidence_count"]
    anom_cnt = conn.execute(
        "SELECT COUNT(*) FROM anomalies WHERE employee_id = ? AND period = ?",
        (detail["employee_id"], detail["period"]),
    ).fetchone()[0]
    detail["anomaly_count"] = int(anom_cnt or 0)
    detail["is_immutable"] = True
    return detail


@router.patch("/attendance/{record_id}")
def adjust_attendance_record(
    record_id: int,
    payload: AttendanceAdjustRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db_dependency),
):
    """IMMUTABILITY GUARD: Original attendance records CANNOT be edited through the HR/Admin interface.

    Preserves original check-in/check-out timestamps, employee IDs, and event types.
    HR/Manager must use Anomaly Review workflow & Employee Explanation instead.
    """
    try:
        write_review_audit_log(
            conn,
            actor_user_id=current_user.user_id,
            actor_role=current_user.role.value,
            action="attendance_edit_blocked",
            attendance_id=record_id,
            note="Từ chối yêu cầu chỉnh sửa bản ghi chấm công gốc (dữ liệu bất biến).",
            metadata={"attempted_fields": [k for k, v in payload.model_dump().items() if v is not None and k != "reason"]},
        )
        conn.commit()
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail=(
            "Bản ghi chấm công gốc là dữ liệu bất biến và không được phép chỉnh sửa qua giao diện HR/Admin. "
            "Vui lòng sử dụng quy trình Xem xét cảnh báo (Anomaly Review) hoặc Yêu cầu giải trình nhân viên."
        ),
    )


# =============================================================================
# 2. LEAVE MANAGEMENT (CREATE, CANCEL, APPROVE/REJECT + AUDIT)
# =============================================================================

def _serialize_leave_item(raw: Any) -> Dict[str, Any]:
    item = dict(raw)
    item["requires_executive_approval"] = bool(item.get("requires_executive_approval", 0))
    item["leave_unit"] = str(item.get("leave_unit") or "full_day")
    if item.get("leave_days") is not None:
        item["leave_days"] = round_leave_days(float(item["leave_days"]))
    if item.get("leave_hours") is not None:
        item["leave_hours"] = round(float(item["leave_hours"]), 2)
    else:
        item["leave_hours"] = None
    item["start_time"] = str(item["start_time"])[:5] if item.get("start_time") else None
    item["end_time"] = str(item["end_time"])[:5] if item.get("end_time") else None
    return item


def _get_annual_leave_balance_info(conn: sqlite3.Connection, employee_id: str) -> Dict[str, float]:
    emp = conn.execute("SELECT annual_leave_balance FROM employees WHERE employee_id = ?", (employee_id,)).fetchone()
    quota = float(emp["annual_leave_balance"]) if emp else 12.0
    used = conn.execute(
        """
        SELECT COALESCE(SUM(leave_days), 0)
        FROM v_leave_requests
        WHERE employee_id = ? AND leave_type = 'annual' AND status = 'approved'
        """,
        (employee_id,),
    ).fetchone()[0]
    used_f = round_leave_days(float(used or 0.0))
    return {
        "annual_leave_balance": quota,
        "used_annual_leave": used_f,
        "remaining_annual_leave": max(0.0, round_leave_days(quota - used_f)),
    }


def _is_executive_approval_enabled(conn: sqlite3.Connection) -> bool:
    try:
        row = conn.execute(
            "SELECT setting_value FROM system_settings WHERE setting_key = 'workflow.executive_approval_enabled'"
        ).fetchone()
        if row is not None:
            return str(row["setting_value"]).strip().lower() in ("true", "1", "yes", "on")
        return True
    except Exception as exc:
        msg = str(exc).lower()
        if "no such table" in msg or "does not exist" in msg or "undefinedtable" in msg:
            if is_postgres_connection(conn):
                conn.rollback()
            return True
        logger.exception("Failed reading workflow.executive_approval_enabled from system_settings")
        raise


@router.get("/leaves")
def list_leaves(
    status_filter: Optional[str] = Query(default="all", alias="status"),
    leave_type: Optional[str] = Query(default="all"),
    leave_unit: Optional[str] = Query(default="all", pattern="^(all|full_day|hourly)$"),
    period: Optional[str] = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
    department_id: Optional[str] = Query(default=None),
    requires_executive_approval: Optional[bool] = Query(default=None),
    search: Optional[str] = Query(default=None),
    current_user: AuthenticatedUser = Depends(
        require_permissions("leave.read.self", "leave.read.department", "leave.read.all")
    ),
    conn: sqlite3.Connection = Depends(get_db_dependency),
) -> Dict[str, Any]:
    effective_scope = resolve_domain_effective_scope(
        current_user,
        self_perms=("leave.read.self",),
        dept_perms=("leave.read.department",),
        all_perms=("leave.read.all",),
    )
    effective_dept = resolve_scoped_department_filter(current_user, effective_scope, department_id)
    scope_sql, scope_params = build_effective_scope_filter(
        current_user, effective_scope, "v.employee_id", "v.department_id"
    )

    base_clauses = [scope_sql]
    base_params: List[Any] = [*scope_params]
    if effective_scope == "all" and effective_dept:
        base_clauses.append("v.department_id = ?")
        base_params.append(effective_dept)
    base_where = " AND ".join(base_clauses)

    # Summary KPIs in scope (distinguish period-scoped KPIs vs all-time active pending queue)
    kpi_clauses = [*base_clauses]
    kpi_params: List[Any] = [*base_params]
    if period:
        kpi_clauses.append("v.period = ?")
        kpi_params.append(period)
    kpi_where = " AND ".join(kpi_clauses)

    kpi_row = conn.execute(
        f"""
        SELECT
            SUM(CASE WHEN v.status = 'pending' THEN 1 ELSE 0 END) AS pending_count,
            SUM(CASE WHEN v.status = 'approved' THEN 1 ELSE 0 END) AS approved_count,
            SUM(CASE WHEN v.status = 'rejected' THEN 1 ELSE 0 END) AS rejected_count
        FROM v_leave_requests v
        WHERE {kpi_where}
        """,
        kpi_params,
    ).fetchone()

    pending_all = int(
        conn.execute(
            f"SELECT COUNT(*) FROM v_leave_requests v WHERE {base_where} AND v.status = 'pending'",
            base_params,
        ).fetchone()[0]
    )

    where_clauses = [*base_clauses]
    params = [*base_params]
    if status_filter and status_filter != "all":
        where_clauses.append("v.status = ?")
        params.append(status_filter)
    if leave_type and leave_type != "all":
        where_clauses.append("v.leave_type = ?")
        params.append(leave_type)
    if leave_unit and leave_unit != "all":
        where_clauses.append("COALESCE(v.leave_unit, 'full_day') = ?")
        params.append(leave_unit)
    if period:
        where_clauses.append("v.period = ?")
        params.append(period)
    if requires_executive_approval is not None:
        where_clauses.append("v.requires_executive_approval = ?")
        params.append(1 if requires_executive_approval else 0)
    if search and effective_scope != "self":
        like = f"%{search.strip()}%"
        where_clauses.append("(v.employee_id LIKE ? OR v.full_name LIKE ? OR v.reason LIKE ?)")
        params.extend([like, like, like])

    rows = conn.execute(
        f"""
        SELECT v.*, e.role AS requester_role
        FROM v_leave_requests v
        JOIN employees e ON e.employee_id = v.employee_id
        WHERE {' AND '.join(where_clauses)}
        ORDER BY v.created_at DESC, v.request_id DESC
        """,
        params,
    ).fetchall()

    exec_approval_enabled = _is_executive_approval_enabled(conn)
    items = []
    for r in rows:
        item = _serialize_leave_item(r)
        # Sync UI can_review strictly with POST /api/leaves/{id}/review rules across all 5 roles
        can_review = False
        if item["status"] == "pending" and item["employee_id"] != current_user.employee_id:
            if current_user.has_permission("leave.approve.all"):
                can_review = True
            elif (
                current_user.has_permission("leave.approve.department")
                and item["department_id"] == current_user.department_id
                and item["requester_role"] == "employee"
            ):
                can_review = True
            elif (
                current_user.has_permission("leave.approve.executive")
                and exec_approval_enabled
                and item["requires_executive_approval"]
            ):
                can_review = True
        item["can_review"] = can_review
        item["can_cancel"] = (
            item["status"] == "pending"
            and item["employee_id"] == current_user.employee_id
            and current_user.has_permission("leave.create.self")
        )
        items.append(item)

    return {
        "total": len(items),
        "period": period or "all",
        "kpis": {
            "pending": int(kpi_row["pending_count"] or 0),
            "pending_all": pending_all,
            "approved": int(kpi_row["approved_count"] or 0),
            "rejected": int(kpi_row["rejected_count"] or 0),
        },
        "my_balance": _get_annual_leave_balance_info(conn, current_user.employee_id),
        "shift_policy": get_employee_shift_policy(conn, current_user.employee_id),
        "items": items,
    }


@router.get("/leaves/{request_id}")
def get_leave_detail(
    request_id: int,
    current_user: AuthenticatedUser = Depends(
        require_permissions("leave.read.self", "leave.read.department", "leave.read.all")
    ),
    conn: sqlite3.Connection = Depends(get_db_dependency),
):
    effective_scope = resolve_domain_effective_scope(
        current_user,
        self_perms=("leave.read.self",),
        dept_perms=("leave.read.department",),
        all_perms=("leave.read.all",),
    )
    if effective_scope == "none":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Tài khoản hiện tại không có quyền xem đơn nghỉ phép nghiệp vụ.",
        )
    row = conn.execute("SELECT * FROM v_leave_requests WHERE request_id = ?", (request_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy đơn nghỉ phép.")
    assert_scoped_record_access(
        current_user,
        effective_scope,
        record_employee_id=row["employee_id"],
        record_department_id=row["department_id"],
    )

    logs = conn.execute(
        """
        SELECT l.id, l.action, l.note, l.created_at, u.username AS actor_username, e.full_name AS actor_name
        FROM leave_approval_logs l
        LEFT JOIN users u ON u.user_id = l.actor_user_id
        LEFT JOIN employees e ON e.employee_id = u.employee_id
        WHERE l.request_id = ?
        ORDER BY l.id ASC
        """,
        (request_id,),
    ).fetchall()
    return {"request": _serialize_leave_item(row), "timeline": [dict(l) for l in logs]}


@router.post("/leaves", status_code=status.HTTP_201_CREATED)
def create_leave_request(
    payload: LeaveCreateRequest,
    current_user: AuthenticatedUser = Depends(require_permissions("leave.create.self")),
    conn: sqlite3.Connection = Depends(get_db_dependency),
):
    leave_unit = payload.leave_unit or "full_day"
    effective_to_date = payload.to_date if payload.to_date else (payload.from_date if leave_unit == "hourly" else None)
    if not effective_to_date:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Bắt buộc phải nhập ngày kết thúc cho đơn nghỉ nguyên ngày.")

    try:
        f_dt = datetime.date.fromisoformat(payload.from_date)
        t_dt = datetime.date.fromisoformat(effective_to_date)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Ngày nghỉ không hợp lệ.")

    if t_dt < f_dt:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Ngày kết thúc phải lớn hơn hoặc bằng ngày bắt đầu.")

    shift_policy = get_employee_shift_policy(conn, current_user.employee_id, payload.from_date)
    target_work_hours = float(shift_policy["target_work_hours"])

    start_time_val: Optional[str] = None
    end_time_val: Optional[str] = None
    leave_hours_val: Optional[float] = None

    if leave_unit == "hourly":
        if t_dt != f_dt:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Đơn xin nghỉ theo giờ chỉ áp dụng trong cùng một ngày.",
            )
        if not payload.start_time or not payload.end_time:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Đơn xin nghỉ theo giờ bắt buộc phải chọn giờ bắt đầu và giờ kết thúc.",
            )
        start_time_val = payload.start_time.strip()
        end_time_val = payload.end_time.strip()
        try:
            leave_hours_val, requested_days = calculate_hourly_leave_duration(
                start_time_val,
                end_time_val,
                work_start=shift_policy["work_start"],
                work_end=shift_policy["work_end"],
                lunch_start=shift_policy["lunch_start"],
                lunch_end=shift_policy["lunch_end"],
                target_work_hours=target_work_hours,
            )
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    else:
        if payload.start_time or payload.end_time:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Đơn nghỉ nguyên ngày không được truyền giờ bắt đầu hoặc giờ kết thúc.",
            )
        # Calendar days inclusive (matching PDF specification)
        requested_days = float((t_dt - f_dt).days + 1)

    begin_write_transaction(conn)
    try:
        if is_postgres_connection(conn):
            # Serialize concurrent leave submissions per employee on PostgreSQL
            conn.execute(
                "SELECT employee_id FROM employees WHERE employee_id = ? FOR UPDATE",
                (current_user.employee_id,),
            ).fetchone()

        # Overlap & daily hourly cap check against pending/approved leaves
        overlap_err = check_leave_overlap(
            conn,
            employee_id=current_user.employee_id,
            from_date=payload.from_date,
            to_date=effective_to_date,
            leave_unit=leave_unit,
            start_time=start_time_val,
            end_time=end_time_val,
            requested_hours=leave_hours_val,
            target_work_hours=target_work_hours,
        )
        if overlap_err:
            conn.rollback()
            err_status, err_msg = overlap_err
            raise HTTPException(status_code=err_status, detail=err_msg)

        # Validate annual leave balance (do NOT deduct yet while pending)
        if payload.leave_type == "annual":
            bal = _get_annual_leave_balance_info(conn, current_user.employee_id)
            if requested_days > bal["remaining_annual_leave"] + 1e-6:
                conn.rollback()
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=(
                        f"Số ngày phép năm còn lại ({format_days_vn(bal['remaining_annual_leave'])}) "
                        f"không đủ cho đơn {format_days_vn(requested_days)}."
                    ),
                )

        req_exec_flag = 1 if payload.requires_executive_approval else 0
        cur = conn.execute(
            """
            INSERT INTO leave_requests (
                employee_id, leave_type, from_date, to_date, reason, status,
                requires_executive_approval, leave_unit, start_time, end_time, leave_hours
            )
            VALUES (?, ?, ?, ?, ?, 'pending', ?, ?, ?, ?, ?)
            """,
            (
                current_user.employee_id,
                payload.leave_type,
                payload.from_date,
                effective_to_date,
                payload.reason.strip(),
                req_exec_flag,
                leave_unit,
                start_time_val,
                end_time_val,
                leave_hours_val,
            ),
        )
        req_id = cur.lastrowid

        conn.execute(
            """
            INSERT INTO leave_approval_logs (request_id, actor_user_id, action, note)
            VALUES (?, ?, 'submit', ?)
            """,
            (req_id, current_user.user_id, payload.reason.strip()),
        )
        write_activity_log(
            conn,
            actor_user_id=current_user.user_id,
            action="create_leave_request",
            entity_type="leave_request",
            entity_id=str(req_id),
            after_obj={
                "employee_id": current_user.employee_id,
                "leave_unit": leave_unit,
                "from_date": payload.from_date,
                "to_date": effective_to_date,
                "start_time": start_time_val,
                "end_time": end_time_val,
                "leave_hours": leave_hours_val,
                "leave_days": requested_days,
            },
        )
        conn.commit()
    except HTTPException:
        raise
    except Exception:
        conn.rollback()
        raise

    created = conn.execute("SELECT * FROM v_leave_requests WHERE request_id = ?", (req_id,)).fetchone()
    created_dict = _serialize_leave_item(created)
    notify_leave_created(
        conn,
        request_id=int(req_id),
        requester_employee_id=current_user.employee_id,
        requester_user_id=current_user.user_id,
        requester_name=current_user.full_name,
        requester_role=current_user.role.value,
        department_id=current_user.department_id,
        leave_type=payload.leave_type,
        from_date=payload.from_date,
        to_date=effective_to_date,
        leave_days=requested_days,
        requires_executive_approval=bool(req_exec_flag),
        leave_unit=leave_unit,
        start_time=start_time_val,
        end_time=end_time_val,
        leave_hours=leave_hours_val,
    )
    return {"status": "ok", "request": created_dict}


@router.post("/leaves/{request_id}/cancel")
def cancel_leave_request(
    request_id: int,
    current_user: AuthenticatedUser = Depends(require_permissions("leave.create.self")),
    conn: sqlite3.Connection = Depends(get_db_dependency),
):
    begin_write_transaction(conn)
    try:
        lock_suffix = " FOR UPDATE" if is_postgres_connection(conn) else ""
        row = conn.execute(f"SELECT * FROM leave_requests WHERE request_id = ?{lock_suffix}", (request_id,)).fetchone()
        if not row:
            conn.rollback()
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy đơn nghỉ phép.")
        if row["employee_id"] != current_user.employee_id:
            conn.rollback()
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Bạn chỉ có thể hủy đơn nghỉ phép của chính mình.")
        if row["status"] != "pending":
            conn.rollback()
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Chỉ có thể hủy đơn khi đang ở trạng thái chờ duyệt (pending).")

        now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        upd = conn.execute(
            "UPDATE leave_requests SET status = 'cancelled', cancelled_at = ? WHERE request_id = ? AND status = 'pending'",
            (now_str, request_id),
        )
        if upd.rowcount != 1:
            conn.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Đơn nghỉ phép đã thay đổi trạng thái trong lúc xử lý. Vui lòng tải lại.",
            )
        conn.execute(
            "INSERT INTO leave_approval_logs (request_id, actor_user_id, action, note) VALUES (?, ?, 'cancel', 'Nhân viên tự hủy đơn')",
            (request_id, current_user.user_id),
        )
        write_activity_log(
            conn,
            actor_user_id=current_user.user_id,
            action="cancel_leave_request",
            entity_type="leave_request",
            entity_id=str(request_id),
            before_obj={"status": "pending"},
            after_obj={"status": "cancelled"},
        )
        cancelled_from = str(row["from_date"])[:10]
        cancelled_to = str(row["to_date"])[:10]
        cancelled_exec = bool(row["requires_executive_approval"])
        conn.commit()
    except HTTPException:
        raise
    except Exception:
        conn.rollback()
        raise

    notify_leave_cancelled(
        conn,
        request_id=request_id,
        requester_employee_id=current_user.employee_id,
        requester_user_id=current_user.user_id,
        requester_name=current_user.full_name,
        requester_role=current_user.role.value,
        department_id=current_user.department_id,
        from_date=cancelled_from,
        to_date=cancelled_to,
        requires_executive_approval=cancelled_exec,
    )
    return {"status": "ok", "request_id": request_id, "new_status": "cancelled"}


@router.post("/leaves/{request_id}/review")
def review_leave_request(
    request_id: int,
    payload: LeaveReviewRequest,
    current_user: AuthenticatedUser = Depends(
        require_permissions("leave.approve.department", "leave.approve.all", "leave.approve.executive")
    ),
    conn: sqlite3.Connection = Depends(get_db_dependency),
):
    note = (payload.decision_note or "").strip()
    if payload.decision == "rejected" and not note:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Bắt buộc phải nhập lý do khi từ chối đơn nghỉ phép.",
        )

    begin_write_transaction(conn)
    try:
        lock_suffix = " FOR UPDATE OF lr" if is_postgres_connection(conn) else ""
        row = conn.execute(
            f"""
            SELECT lr.*, e.department_id, e.role AS requester_role
            FROM leave_requests lr
            JOIN employees e ON e.employee_id = lr.employee_id
            WHERE lr.request_id = ?{lock_suffix}
            """,
            (request_id,),
        ).fetchone()
        if not row:
            conn.rollback()
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy đơn nghỉ phép.")

        # Never allow self-approval
        if row["employee_id"] == current_user.employee_id:
            conn.rollback()
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Không được phép tự duyệt đơn nghỉ phép của chính mình.",
            )

        # Manager can only review employees in their own department (and not other managers/HR)
        if current_user.role == RoleEnum.manager:
            if row["department_id"] != current_user.department_id:
                conn.rollback()
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Trưởng phòng chỉ được duyệt đơn nghỉ phép của nhân viên thuộc phòng ban mình.",
                )
            if row["requester_role"] != "employee":
                conn.rollback()
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Đơn nghỉ phép của cấp quản lý cần được bộ phận Nhân sự (HR) phê duyệt.",
                )
        elif current_user.role == RoleEnum.executive:
            if not _is_executive_approval_enabled(conn):
                conn.rollback()
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Chức năng phê duyệt cấp điều hành hiện đang tắt trong cấu hình hệ thống.",
                )
            if not bool(row["requires_executive_approval"]):
                conn.rollback()
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Cấp lãnh đạo chỉ được phê duyệt các đơn được đánh dấu yêu cầu phê duyệt cấp cao (requires_executive_approval = true).",
                )
        elif not current_user.has_permission("leave.approve.all"):
            conn.rollback()
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Bạn không có quyền phê duyệt đơn nghỉ phép này.",
            )

        if row["status"] != "pending":
            conn.rollback()
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Đơn nghỉ phép đang ở trạng thái '{row['status']}', không thể phê duyệt lại.",
            )

        now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        upd = conn.execute(
            """
            UPDATE leave_requests
            SET status = ?, reviewed_by = ?, reviewed_at = ?, decision_note = ?
            WHERE request_id = ? AND status = 'pending'
            """,
            (payload.decision, current_user.employee_id, now_str, note or "Đã phê duyệt", request_id),
        )
        if upd.rowcount != 1:
            conn.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Đơn nghỉ phép đã được xử lý đồng thời bởi người khác. Vui lòng tải lại.",
            )

        # Only when approved AND full_day: sync weekdays (non-holidays) to attendance table as on_leave if not present.
        # CRITICAL: Hourly leave MUST NEVER mark the whole day as 'on_leave' or mutate original attendance timestamps!
        row_leave_unit = str(row["leave_unit"] or "full_day")
        if payload.decision == "approved" and row_leave_unit == "full_day":
            holiday_set = {str(r[0])[:10] for r in conn.execute("SELECT holiday_date FROM holidays").fetchall()}
            cur_d = datetime.date.fromisoformat(str(row["from_date"])[:10])
            end_d = datetime.date.fromisoformat(str(row["to_date"])[:10])
            while cur_d <= end_d:
                d_str = cur_d.isoformat()
                if cur_d.weekday() < 5 and d_str not in holiday_set:
                    existing_att = conn.execute(
                        "SELECT id, status FROM attendance WHERE employee_id = ? AND work_date = ?",
                        (row["employee_id"], d_str),
                    ).fetchone()
                    if not existing_att:
                        conn.execute(
                            """
                            INSERT INTO attendance (employee_id, work_date, check_in, check_out, status, source)
                            VALUES (?, ?, NULL, NULL, 'on_leave', 'leave_system')
                            """,
                            (row["employee_id"], d_str),
                        )
                    elif existing_att["status"] == "absent":
                        conn.execute(
                            "UPDATE attendance SET status = 'on_leave', source = 'leave_system' WHERE id = ?",
                            (existing_att["id"],),
                        )
                cur_d += datetime.timedelta(days=1)

        if payload.decision == "approved":
            from app.services.daily_review import flag
            punches = conn.execute("""SELECT work_date,check_in,check_out FROM attendance
                WHERE employee_id=? AND work_date BETWEEN ? AND ? AND (check_in IS NOT NULL OR check_out IS NOT NULL)""",
                (row["employee_id"],row["from_date"],row["to_date"])).fetchall()
            for punch in punches:
                if row_leave_unit=="full_day" or any(str(row["start_time"])[:5]<str(t)[11:16]<str(row["end_time"])[:5]
                                                       for t in (punch["check_in"],punch["check_out"]) if t):
                    flag(conn,row["employee_id"],punch["work_date"],"leave","Có lượt chấm trong thời gian nghỉ đã duyệt")
        log_action = "approve" if payload.decision == "approved" else "reject"
        if current_user.role == RoleEnum.hr and row["department_id"] != current_user.department_id:
            log_action = "override" if payload.decision == "approved" else "reject"

        conn.execute(
            """
            INSERT INTO leave_approval_logs (request_id, actor_user_id, action, note)
            VALUES (?, ?, ?, ?)
            """,
            (request_id, current_user.user_id, log_action, note or "Đã phê duyệt"),
        )
        write_activity_log(
            conn,
            actor_user_id=current_user.user_id,
            action=f"leave_{payload.decision}",
            entity_type="leave_request",
            entity_id=str(request_id),
            before_obj={"status": "pending"},
            after_obj={
                "status": payload.decision,
                "decision_note": note,
                "leave_unit": row_leave_unit,
                "start_time": row["start_time"],
                "end_time": row["end_time"],
                "leave_hours": float(row["leave_hours"]) if row["leave_hours"] is not None else None,
            },
        )
        reviewed_requester_id = str(row["employee_id"])
        reviewed_requester_role = str(row["requester_role"])
        reviewed_dept_id = str(row["department_id"])
        reviewed_from = str(row["from_date"])[:10]
        reviewed_to = str(row["to_date"])[:10]
        reviewed_start_time = str(row["start_time"])[:5] if row["start_time"] else None
        reviewed_end_time = str(row["end_time"])[:5] if row["end_time"] else None
        reviewed_hours = float(row["leave_hours"]) if row["leave_hours"] is not None else None
        conn.commit()
    except HTTPException:
        raise
    except Exception:
        conn.rollback()
        raise

    updated = conn.execute("SELECT * FROM v_leave_requests WHERE request_id = ?", (request_id,)).fetchone()
    updated_dict = _serialize_leave_item(updated)
    notify_leave_reviewed(
        conn,
        request_id=request_id,
        requester_employee_id=reviewed_requester_id,
        requester_name=str(updated_dict.get("full_name") or reviewed_requester_id),
        requester_role=reviewed_requester_role,
        department_id=reviewed_dept_id,
        decision=payload.decision,
        reviewer_user_id=current_user.user_id,
        reviewer_name=current_user.full_name,
        reviewer_role=current_user.role.value,
        from_date=reviewed_from,
        to_date=reviewed_to,
        decision_note=note or None,
        leave_unit=row_leave_unit,
        start_time=reviewed_start_time,
        end_time=reviewed_end_time,
        leave_hours=reviewed_hours,
    )
    return {"status": "ok", "request": updated_dict}


# =============================================================================
# 3. DATA IMPORT EXCEL / CSV (HR ONLY: TEMPLATE -> PREVIEW -> CONFIRM -> LOGS)
# =============================================================================

@router.get("/imports/template/{data_type}")
def download_import_template(
    data_type: str,
    current_user: AuthenticatedUser = Depends(require_permissions("import.manage")),
):
    try:
        content = generate_template_xlsx(data_type)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="template_{data_type}.xlsx"'},
    )


@router.post("/imports/preview")
async def preview_import(
    data_type: str = Form(...),
    file: UploadFile = File(...),
    current_user: AuthenticatedUser = Depends(require_permissions("import.manage")),
    conn: sqlite3.Connection = Depends(get_db_dependency),
):
    raw_bytes = await file.read()
    try:
        result = stage_and_validate_import(
            conn=conn,
            actor_user_id=current_user.user_id,
            file_name=file.filename or "upload.csv",
            data_type=data_type,
            raw_bytes=raw_bytes,
        )
        return result
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@router.get("/imports/errors/{batch_id}")
def download_import_errors(
    batch_id: str,
    current_user: AuthenticatedUser = Depends(require_permissions("import.manage")),
    conn: sqlite3.Connection = Depends(get_db_dependency),
):
    try:
        csv_text = export_batch_errors_csv(batch_id, actor_user_id=current_user.user_id, conn=conn)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    return Response(
        content=csv_text.encode("utf-8-sig"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="errors_{batch_id}.csv"'},
    )


@router.post("/imports/confirm/{batch_id}")
def confirm_import(
    batch_id: str,
    payload: ImportConfirmRequest,
    current_user: AuthenticatedUser = Depends(require_permissions("import.manage")),
    conn: sqlite3.Connection = Depends(get_db_dependency),
):
    try:
        return confirm_staged_import(
            conn=conn,
            batch_id=batch_id,
            actor_user_id=current_user.user_id,
            duplicate_policy=payload.duplicate_policy,
            duplicate_decisions=payload.duplicate_decisions,
            allow_future_dates=payload.allow_future_dates,
        )
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    except ImportConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@router.get("/imports/logs")
def list_import_logs(
    current_user: AuthenticatedUser = Depends(require_permissions("import.manage")),
    conn: sqlite3.Connection = Depends(get_db_dependency),
):
    ensure_import_logs_columns(conn)
    rows = conn.execute(
        """
        SELECT il.id, il.batch_id, il.file_name, il.data_type, il.uploaded_by,
               u.username AS uploaded_by_username,
               il.rows_total, il.rows_valid, il.rows_error, il.rows_duplicate,
               il.status, il.created_at,
               CASE WHEN il.detail_json IS NOT NULL THEN 1 ELSE 0 END AS has_snapshot
        FROM import_logs il
        LEFT JOIN users u ON u.user_id = il.uploaded_by
        ORDER BY il.id DESC
        LIMIT 50
        """
    ).fetchall()
    items = []
    for r in rows:
        item = dict(r)
        item["has_snapshot"] = bool(item.get("has_snapshot"))
        if item.get("status") == "preview" and item.get("uploaded_by") != current_user.user_id:
            item["batch_id"] = None
        items.append(item)
    return {"total": len(items), "items": items}


@router.get("/imports/logs/{log_id}")
def get_import_log_detail_endpoint(
    log_id: int,
    current_user: AuthenticatedUser = Depends(require_permissions("import.manage")),
    conn: sqlite3.Connection = Depends(get_db_dependency),
):
    try:
        return get_import_log_detail(conn=conn, log_id=log_id, actor_user_id=current_user.user_id)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
