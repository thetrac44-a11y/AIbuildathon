from __future__ import annotations

import datetime
import hashlib
import logging
import sqlite3
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from app.db.connection import DB_INTEGRITY_ERRORS, is_postgres_connection

logger = logging.getLogger(__name__)

VALID_PRIORITIES = frozenset({"low", "normal", "high", "urgent"})

LEAVE_TYPE_LABELS_VN: Dict[str, str] = {
    "annual": "nghỉ phép năm",
    "sick": "nghỉ ốm",
    "personal": "nghỉ việc riêng",
    "unpaid": "nghỉ không lương",
}

RULE_LABELS_VN: Dict[str, str] = {
    "R1": "Đi muộn lặp lại",
    "R2": "Thiếu chấm công",
    "R3": "Làm thiếu giờ chuẩn",
    "R4": "Nghỉ sát ngày lễ",
    "R5": "Nghỉ trùng cụm phòng ban",
    "R6": "Giờ chấm trùng từng giây",
    "R7": "Chấm công ngày nghỉ/lễ",
    "R8": "Vượt quỹ phép năm",
}


def _now_str() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _select_notification_columns(pg: bool) -> str:
    if pg:
        return (
            "notification_id, user_id, notification_type, title, message, "
            "link_path, related_entity_type, related_entity_id, priority, is_read, "
            "CASE WHEN read_at IS NOT NULL "
            "THEN TO_CHAR(read_at AT TIME ZONE 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS\"Z\"') ELSE NULL END AS read_at, "
            "TO_CHAR(created_at AT TIME ZONE 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS\"Z\"') AS created_at"
        )
    return (
        "notification_id, user_id, notification_type, title, message, "
        "link_path, related_entity_type, related_entity_id, priority, is_read, "
        "read_at, created_at"
    )


def _unread_sql_cond(pg: bool) -> str:
    return "is_read = FALSE" if pg else "is_read = 0"


def _read_db_val(pg: bool) -> Any:
    return True if pg else 1


def _unread_db_val(pg: bool) -> Any:
    return False if pg else 0


def _set_pg_rls_user_context(conn: Any, user_id: str) -> None:
    """Bind transaction-local PostgreSQL session setting `app.current_user_id` for owner-only RLS."""
    if is_postgres_connection(conn):
        conn.execute("SELECT set_config('app.current_user_id', ?, true)", (user_id,))


def serialize_notification(row: Any) -> Dict[str, Any]:
    """Serialize DB notification row into the canonical Sprint 3 API contract."""
    return {
        "id": int(row["notification_id"]),
        "recipient_user_id": str(row["user_id"]),
        "event_type": str(row["notification_type"]),
        "title": str(row["title"]),
        "message": str(row["message"]),
        "link_path": row["link_path"],
        "entity_type": row["related_entity_type"],
        "entity_id": row["related_entity_id"],
        "priority": str(row["priority"] or "normal"),
        "is_read": bool(row["is_read"]),
        "read_at": row["read_at"],
        "created_at": str(row["created_at"]),
    }


# =============================================================================
# 1. DYNAMIC DATABASE RECIPIENT RESOLVERS (ZERO HARDCODED USER IDS)
# =============================================================================

def resolve_employee_user_id(conn: Any, employee_id: Optional[str]) -> Optional[str]:
    if not employee_id:
        return None
    row = conn.execute(
        """
        SELECT u.user_id
        FROM users u
        JOIN employees e ON e.employee_id = u.employee_id
        WHERE u.employee_id = ?
          AND u.is_active = 1
          AND e.employment_status = 'active'
        LIMIT 1
        """,
        (employee_id,),
    ).fetchone()
    return str(row["user_id"]) if row else None


def resolve_active_role_user_ids(
    conn: Any,
    role_code: str,
    exclude_user_ids: Iterable[str] = (),
) -> List[str]:
    excluded = {uid for uid in exclude_user_ids if uid}
    rows = conn.execute(
        """
        SELECT u.user_id
        FROM users u
        JOIN employees e ON e.employee_id = u.employee_id
        WHERE e.role = ?
          AND u.is_active = 1
          AND e.employment_status = 'active'
        ORDER BY u.user_id ASC
        """,
        (role_code,),
    ).fetchall()
    return [str(r["user_id"]) for r in rows if str(r["user_id"]) not in excluded]


def resolve_department_manager_user_ids(
    conn: Any,
    department_id: Optional[str],
    exclude_employee_id: Optional[str] = None,
    exclude_user_ids: Iterable[str] = (),
) -> List[str]:
    if not department_id:
        return []
    excluded = {uid for uid in exclude_user_ids if uid}
    sql = """
        SELECT u.user_id
        FROM users u
        JOIN employees e ON e.employee_id = u.employee_id
        WHERE e.department_id = ?
          AND e.role = 'manager'
          AND u.is_active = 1
          AND e.employment_status = 'active'
    """
    params: List[Any] = [department_id]
    if exclude_employee_id:
        sql += " AND e.employee_id != ?"
        params.append(exclude_employee_id)
    sql += " ORDER BY u.user_id ASC"
    rows = conn.execute(sql, params).fetchall()
    return [str(r["user_id"]) for r in rows if str(r["user_id"]) not in excluded]


def resolve_direct_manager_user_ids(
    conn: Any,
    employee_id: str,
    department_id: Optional[str] = None,
    exclude_user_ids: Iterable[str] = (),
) -> List[str]:
    """Resolve employee's direct manager user_id (excluding technical admin); fallback to department active manager."""
    excluded = {uid for uid in exclude_user_ids if uid}
    emp = conn.execute(
        "SELECT manager_id, department_id FROM employees WHERE employee_id = ?",
        (employee_id,),
    ).fetchone()
    eff_dept = department_id or (emp["department_id"] if emp else None)

    direct_ids: List[str] = []
    if emp and emp["manager_id"]:
        mgr = conn.execute(
            """
            SELECT u.user_id, e.role
            FROM users u
            JOIN employees e ON e.employee_id = u.employee_id
            WHERE u.employee_id = ?
              AND u.is_active = 1
              AND e.employment_status = 'active'
              AND e.role != 'admin'
            LIMIT 1
            """,
            (emp["manager_id"],),
        ).fetchone()
        if mgr and str(mgr["user_id"]) not in excluded:
            direct_ids.append(str(mgr["user_id"]))

    if direct_ids:
        return direct_ids

    return resolve_department_manager_user_ids(
        conn,
        eff_dept,
        exclude_employee_id=employee_id,
        exclude_user_ids=excluded,
    )


def _is_executive_in_manager_approval_flow(
    conn: Any,
    employee_id: str,
    requires_executive_approval: bool,
) -> bool:
    if requires_executive_approval:
        return True
    row = conn.execute(
        """
        SELECT m.role AS manager_role
        FROM employees e
        JOIN employees m ON m.employee_id = e.manager_id
        WHERE e.employee_id = ?
          AND m.employment_status = 'active'
        """,
        (employee_id,),
    ).fetchone()
    return bool(row and row["manager_role"] == "executive")


def _unique_preserve_order(items: Iterable[Optional[str]], exclude: Iterable[str] = ()) -> List[str]:
    excluded = {x for x in exclude if x}
    seen: Set[str] = set()
    out: List[str] = []
    for item in items:
        if not item or item in excluded or item in seen:
            continue
        seen.add(item)
        out.append(item)
    return out


# =============================================================================
# 2. CORE NOTIFICATION STORAGE & QUERY OPERATIONS
# =============================================================================

def create_notification(
    conn: Any,
    *,
    recipient_user_id: str,
    event_type: str,
    title: str,
    message: str,
    link_path: Optional[str] = None,
    entity_type: Optional[str] = None,
    entity_id: Optional[str] = None,
    priority: str = "normal",
    dedup_key: Optional[str] = None,
    commit: bool = False,
) -> Optional[int]:
    """Insert a single notification idempotently. Returns notification_id or None if deduplicated."""
    uid = (recipient_user_id or "").strip()
    if not uid:
        return None
    norm_priority = priority if priority in VALID_PRIORITIES else "normal"
    norm_dedup = dedup_key.strip() if dedup_key and dedup_key.strip() else None
    pg = is_postgres_connection(conn)

    if norm_dedup:
        existing = conn.execute(
            "SELECT notification_id FROM notifications WHERE dedup_key = ?",
            (norm_dedup,),
        ).fetchone()
        if existing is not None:
            return None

    created_id: Optional[int] = None
    try:
        if pg:
            cur = conn.execute(
                """
                INSERT INTO public.notifications (
                    user_id, notification_type, title, message,
                    link_path, related_entity_type, related_entity_id,
                    priority, is_read, dedup_key
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, FALSE, ?)
                ON CONFLICT (dedup_key) WHERE dedup_key IS NOT NULL DO NOTHING
                RETURNING notification_id
                """,
                (
                    uid,
                    event_type,
                    title,
                    message,
                    link_path,
                    entity_type,
                    str(entity_id) if entity_id is not None else None,
                    norm_priority,
                    norm_dedup,
                ),
            )
            row = cur.fetchone()
            created_id = int(row[0]) if row else None
        else:
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO notifications (
                    user_id, notification_type, title, message,
                    link_path, related_entity_type, related_entity_id,
                    priority, is_read, dedup_key
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
                """,
                (
                    uid,
                    event_type,
                    title,
                    message,
                    link_path,
                    entity_type,
                    str(entity_id) if entity_id is not None else None,
                    norm_priority,
                    norm_dedup,
                ),
            )
            if cur.rowcount and cur.rowcount > 0:
                created_id = int(cur.lastrowid) if cur.lastrowid is not None else None
    except DB_INTEGRITY_ERRORS:
        logger.warning(
            "Notification insert skipped due to integrity/dedup conflict (recipient=%s event=%s dedup=%s)",
            uid,
            event_type,
            norm_dedup,
        )
        return None

    if commit:
        conn.commit()
    return created_id


def create_notifications_bulk(
    conn: Any,
    specs: Sequence[Dict[str, Any]],
    *,
    commit: bool = True,
) -> List[int]:
    """Insert multiple notifications safely & idempotently."""
    created_ids: List[int] = []
    seen_pairs: Set[Tuple[str, Optional[str]]] = set()
    for spec in specs:
        uid = str(spec.get("recipient_user_id") or "").strip()
        dkey = spec.get("dedup_key")
        if not uid:
            continue
        pair = (uid, dkey)
        if dkey and pair in seen_pairs:
            continue
        seen_pairs.add(pair)
        nid = create_notification(
            conn,
            recipient_user_id=uid,
            event_type=str(spec["event_type"]),
            title=str(spec["title"]),
            message=str(spec["message"]),
            link_path=spec.get("link_path"),
            entity_type=spec.get("entity_type"),
            entity_id=spec.get("entity_id"),
            priority=str(spec.get("priority") or "normal"),
            dedup_key=dkey,
            commit=False,
        )
        if nid is not None:
            created_ids.append(nid)
    if commit:
        conn.commit()
    return created_ids


def _safe_dispatch(
    conn: Any,
    event_label: str,
    build_specs_fn: Callable[[], List[Dict[str, Any]]],
) -> List[int]:
    """Dispatch notifications AFTER primary business commit.

    Logs any failure and rolls back ONLY the isolated notification attempt —
    never rolls back or fails the already-committed business operation.
    """
    try:
        specs = build_specs_fn()
        if not specs:
            return []
        return create_notifications_bulk(conn, specs, commit=True)
    except Exception:
        logger.exception("Failed to dispatch notifications for event '%s'", event_label)
        try:
            conn.rollback()
        except Exception:
            logger.exception("Failed to rollback failed notification transaction for event '%s'", event_label)
        return []


def list_notifications(
    conn: Any,
    *,
    user_id: str,
    page: int = 1,
    page_size: int = 20,
    unread_only: bool = False,
) -> Dict[str, Any]:
    """Return paginated newest-first notifications strictly scoped to authenticated `user_id`."""
    pg = is_postgres_connection(conn)
    _set_pg_rls_user_context(conn, user_id)

    unread_cond = _unread_sql_cond(pg)
    where_clauses = ["user_id = ?"]
    params: List[Any] = [user_id]
    if unread_only:
        where_clauses.append(unread_cond)
    where_sql = " AND ".join(where_clauses)

    total = int(
        conn.execute(f"SELECT COUNT(*) FROM notifications WHERE {where_sql}", params).fetchone()[0]
    )
    unread_count = int(
        conn.execute(
            f"SELECT COUNT(*) FROM notifications WHERE user_id = ? AND {unread_cond}",
            (user_id,),
        ).fetchone()[0]
    )

    offset = (page - 1) * page_size
    cols_sql = _select_notification_columns(pg)
    rows = conn.execute(
        f"""
        SELECT {cols_sql}
        FROM notifications
        WHERE {where_sql}
        ORDER BY created_at DESC, notification_id DESC
        LIMIT ? OFFSET ?
        """,
        [*params, page_size, offset],
    ).fetchall()

    items = [serialize_notification(r) for r in rows]
    total_pages = max(1, (total + page_size - 1) // page_size)
    return {
        "total": total,
        "unread_count": unread_count,
        "page": page,
        "page_size": page_size,
        "total_pages": total_pages,
        "has_more": (offset + len(items)) < total,
        "items": items,
    }


def get_unread_count(conn: Any, *, user_id: str) -> int:
    pg = is_postgres_connection(conn)
    _set_pg_rls_user_context(conn, user_id)
    unread_cond = _unread_sql_cond(pg)
    row = conn.execute(
        f"SELECT COUNT(*) FROM notifications WHERE user_id = ? AND {unread_cond}",
        (user_id,),
    ).fetchone()
    return int(row[0] or 0)


def mark_notification_read(
    conn: Any,
    *,
    notification_id: int,
    user_id: str,
) -> Dict[str, Any]:
    """Mark one notification as read ONLY if owned by `user_id`.

    Raises LookupError if not found, PermissionError if owned by another user (including for Admin!).
    """
    pg = is_postgres_connection(conn)
    _set_pg_rls_user_context(conn, user_id)

    row = conn.execute(
        """
        SELECT notification_id, user_id, is_read, read_at
        FROM notifications
        WHERE notification_id = ?
        """,
        (notification_id,),
    ).fetchone()
    if row is None:
        raise LookupError("Không tìm thấy thông báo.")
    if str(row["user_id"]) != user_id:
        raise PermissionError("Bạn không có quyền truy cập hoặc cập nhật thông báo của người dùng khác.")

    if not bool(row["is_read"]):
        now_str = _now_str()
        conn.execute(
            """
            UPDATE notifications
            SET is_read = ?, read_at = ?
            WHERE notification_id = ? AND user_id = ?
            """,
            (_read_db_val(pg), now_str, notification_id, user_id),
        )
        conn.commit()

    cols_sql = _select_notification_columns(pg)
    refreshed = conn.execute(
        f"""
        SELECT {cols_sql}
        FROM notifications
        WHERE notification_id = ? AND user_id = ?
        """,
        (notification_id, user_id),
    ).fetchone()
    return {
        "status": "ok",
        "notification": serialize_notification(refreshed),
        "unread_count": get_unread_count(conn, user_id=user_id),
    }


def mark_all_notifications_read(conn: Any, *, user_id: str) -> Dict[str, Any]:
    """Mark all unread notifications owned by `user_id` as read."""
    pg = is_postgres_connection(conn)
    _set_pg_rls_user_context(conn, user_id)
    now_str = _now_str()
    unread_cond = _unread_sql_cond(pg)

    cur = conn.execute(
        f"""
        UPDATE notifications
        SET is_read = ?, read_at = ?
        WHERE user_id = ? AND {unread_cond}
        """,
        (_read_db_val(pg), now_str, user_id),
    )
    updated_count = int(cur.rowcount or 0)
    conn.commit()
    return {
        "status": "ok",
        "updated_count": updated_count,
        "unread_count": get_unread_count(conn, user_id=user_id),
    }


# =============================================================================
# 3. BUSINESS EVENT DISPATCHERS (MATRIX A - F)
# =============================================================================

def notify_leave_created(
    conn: Any,
    *,
    request_id: int,
    requester_employee_id: str,
    requester_user_id: str,
    requester_name: str,
    requester_role: str,
    department_id: str,
    leave_type: str,
    from_date: str,
    to_date: str,
    leave_days: float,
    requires_executive_approval: bool = False,
    leave_unit: str = "full_day",
    start_time: Optional[str] = None,
    end_time: Optional[str] = None,
    leave_hours: Optional[float] = None,
) -> List[int]:
    """Matrix A & B: Employee/Manager creates leave request."""

    def _build() -> List[Dict[str, Any]]:
        leave_label = LEAVE_TYPE_LABELS_VN.get(leave_type, leave_type)
        recipients: List[str] = []

        if requester_role == "employee":
            # A. Employee -> Direct Manager + active HR (+ Executive if executive approval required)
            recipients.extend(
                resolve_direct_manager_user_ids(
                    conn, requester_employee_id, department_id, exclude_user_ids=(requester_user_id,)
                )
            )
            recipients.extend(resolve_active_role_user_ids(conn, "hr", exclude_user_ids=(requester_user_id,)))
            if requires_executive_approval:
                recipients.extend(
                    resolve_active_role_user_ids(conn, "executive", exclude_user_ids=(requester_user_id,))
                )
        elif requester_role == "manager":
            # B. Manager -> active HR + Executive if in approval workflow
            recipients.extend(resolve_active_role_user_ids(conn, "hr", exclude_user_ids=(requester_user_id,)))
            if _is_executive_in_manager_approval_flow(conn, requester_employee_id, requires_executive_approval):
                recipients.extend(
                    resolve_active_role_user_ids(conn, "executive", exclude_user_ids=(requester_user_id,))
                )
        else:
            # HR / others creating leave -> other active HR + direct manager (+ Executive if required)
            recipients.extend(
                resolve_direct_manager_user_ids(
                    conn, requester_employee_id, department_id, exclude_user_ids=(requester_user_id,)
                )
            )
            recipients.extend(resolve_active_role_user_ids(conn, "hr", exclude_user_ids=(requester_user_id,)))
            if requires_executive_approval:
                recipients.extend(
                    resolve_active_role_user_ids(conn, "executive", exclude_user_ids=(requester_user_id,))
                )

        unique_recipients = _unique_preserve_order(recipients, exclude=(requester_user_id,))
        exec_note = " (cần phê duyệt cấp lãnh đạo)" if requires_executive_approval else ""
        title = f"Đơn nghỉ phép mới cần duyệt (#{request_id})"
        if leave_unit == "hourly" and start_time and end_time and leave_hours is not None:
            hours_text = f"{int(leave_hours)}" if abs(leave_hours - round(leave_hours)) < 1e-6 else f"{leave_hours:g}"
            days_text = f"{round(float(leave_days), 4):g}"
            message = (
                f"{requester_name} ({requester_employee_id}) vừa gửi đơn {leave_label} theo giờ "
                f"ngày {from_date} ({start_time}–{end_time}, {hours_text} giờ ≈ {days_text} ngày phép){exec_note}."
            )
        else:
            days_text = f"{int(round(leave_days))}" if abs(leave_days - round(leave_days)) < 1e-6 else f"{leave_days:g}"
            message = (
                f"{requester_name} ({requester_employee_id}) vừa gửi đơn {leave_label} "
                f"từ {from_date} đến {to_date} ({days_text} ngày){exec_note}."
            )
        priority = "high" if requires_executive_approval else "normal"
        return [
            {
                "recipient_user_id": uid,
                "event_type": "leave_created",
                "title": title,
                "message": message,
                "link_path": f"/leaves?request_id={request_id}",
                "entity_type": "leave_request",
                "entity_id": str(request_id),
                "priority": priority,
                "dedup_key": f"leave_created:{request_id}:{uid}",
            }
            for uid in unique_recipients
        ]

    return _safe_dispatch(conn, f"leave_created:{request_id}", _build)


def notify_leave_reviewed(
    conn: Any,
    *,
    request_id: int,
    requester_employee_id: str,
    requester_name: str,
    requester_role: str,
    department_id: str,
    decision: str,
    reviewer_user_id: str,
    reviewer_name: str,
    reviewer_role: str,
    from_date: str,
    to_date: str,
    decision_note: Optional[str] = None,
    leave_unit: str = "full_day",
    start_time: Optional[str] = None,
    end_time: Optional[str] = None,
    leave_hours: Optional[float] = None,
) -> List[int]:
    """Matrix C: Leave approved or rejected -> Requester + Department Manager if HR handled department employee's leave."""

    def _build() -> List[Dict[str, Any]]:
        is_approved = decision == "approved"
        event_type = "leave_approved" if is_approved else "leave_rejected"
        status_vn = "được phê duyệt" if is_approved else "bị từ chối"
        note_suffix = f" Ghi chú: {decision_note.strip()}." if decision_note and decision_note.strip() else ""
        if leave_unit == "hourly" and start_time and end_time:
            hrs = f", {leave_hours:g} giờ" if leave_hours is not None else ""
            period_label = f"theo giờ ngày {from_date} ({start_time}–{end_time}{hrs})"
        else:
            period_label = f"({from_date} đến {to_date})"

        specs: List[Dict[str, Any]] = []
        requester_uid = resolve_employee_user_id(conn, requester_employee_id)
        if requester_uid and requester_uid != reviewer_user_id:
            specs.append(
                {
                    "recipient_user_id": requester_uid,
                    "event_type": event_type,
                    "title": f"Đơn nghỉ phép #{request_id} đã {status_vn}",
                    "message": (
                        f"Đơn nghỉ phép {period_label} của bạn đã {status_vn} bởi {reviewer_name}."
                        f"{note_suffix}"
                    ),
                    "link_path": f"/leaves?request_id={request_id}",
                    "entity_type": "leave_request",
                    "entity_id": str(request_id),
                    "priority": "normal" if is_approved else "high",
                    "dedup_key": f"{event_type}:{request_id}:{requester_uid}",
                }
            )

        # If HR processed a department employee's leave on behalf of the department manager, notify department manager(s)
        if reviewer_role == "hr" and requester_role == "employee":
            mgr_uids = _unique_preserve_order(
                [
                    *resolve_direct_manager_user_ids(conn, requester_employee_id, department_id),
                    *resolve_department_manager_user_ids(
                        conn, department_id, exclude_employee_id=requester_employee_id
                    ),
                ],
                exclude=(reviewer_user_id, requester_uid or ""),
            )
            for muid in mgr_uids:
                specs.append(
                    {
                        "recipient_user_id": muid,
                        "event_type": event_type,
                        "title": f"HR đã xử lý đơn nghỉ phép #{request_id} thuộc phòng ban",
                        "message": (
                            f"HR ({reviewer_name}) đã xử lý đơn nghỉ phép {period_label} của "
                            f"{requester_name} ({requester_employee_id}) — kết quả: {status_vn}.{note_suffix}"
                        ),
                        "link_path": f"/leaves?request_id={request_id}",
                        "entity_type": "leave_request",
                        "entity_id": str(request_id),
                        "priority": "normal",
                        "dedup_key": f"{event_type}:{request_id}:{muid}",
                    }
                )
        return specs

    return _safe_dispatch(conn, f"leave_{decision}:{request_id}", _build)


def notify_leave_cancelled(
    conn: Any,
    *,
    request_id: int,
    requester_employee_id: str,
    requester_user_id: str,
    requester_name: str,
    requester_role: str,
    department_id: str,
    from_date: str,
    to_date: str,
    requires_executive_approval: bool = False,
) -> List[int]:
    """Matrix D: Employee cancels leave -> Direct/Department Manager + active HR (+ Executive if applicable)."""

    def _build() -> List[Dict[str, Any]]:
        recipients: List[str] = []
        if requester_role == "employee":
            recipients.extend(
                resolve_direct_manager_user_ids(
                    conn, requester_employee_id, department_id, exclude_user_ids=(requester_user_id,)
                )
            )
            recipients.extend(
                resolve_department_manager_user_ids(
                    conn, department_id, exclude_employee_id=requester_employee_id, exclude_user_ids=(requester_user_id,)
                )
            )
        recipients.extend(resolve_active_role_user_ids(conn, "hr", exclude_user_ids=(requester_user_id,)))
        if requires_executive_approval or (
            requester_role == "manager"
            and _is_executive_in_manager_approval_flow(conn, requester_employee_id, requires_executive_approval)
        ):
            recipients.extend(
                resolve_active_role_user_ids(conn, "executive", exclude_user_ids=(requester_user_id,))
            )

        unique_recipients = _unique_preserve_order(recipients, exclude=(requester_user_id,))
        return [
            {
                "recipient_user_id": uid,
                "event_type": "leave_cancelled",
                "title": f"Đơn nghỉ phép #{request_id} đã bị hủy",
                "message": (
                    f"{requester_name} ({requester_employee_id}) đã hủy đơn nghỉ phép "
                    f"từ {from_date} đến {to_date}."
                ),
                "link_path": f"/leaves?request_id={request_id}",
                "entity_type": "leave_request",
                "entity_id": str(request_id),
                "priority": "normal",
                "dedup_key": f"leave_cancelled:{request_id}:{uid}",
            }
            for uid in unique_recipients
        ]

    return _safe_dispatch(conn, f"leave_cancelled:{request_id}", _build)


def notify_anomalies_detected(
    conn: Any,
    anomalies: Sequence[Dict[str, Any]],
) -> List[int]:
    """Matrix E: R1–R8 anomaly detected -> Affected Employee + Manager + HR + Executive (when high or R5)."""

    def _build() -> List[Dict[str, Any]]:
        if not anomalies:
            return []
        hr_uids = resolve_active_role_user_ids(conn, "hr")
        exec_uids = resolve_active_role_user_ids(conn, "executive")
        specs: List[Dict[str, Any]] = []

        for anom in anomalies:
            anomaly_id = anom.get("anomaly_id")
            if anomaly_id is None:
                continue
            rule_code = str(anom.get("rule_code") or "").upper()
            severity = str(anom.get("severity") or "medium").lower()
            scope_type = str(anom.get("scope_type") or "employee")
            emp_id = anom.get("employee_id")
            dept_id = anom.get("department_id")
            period = str(anom.get("period") or "")
            dedup_base = str(anom.get("dedup_key") or f"{rule_code}:{anomaly_id}")
            explanation = str(anom.get("explanation") or "").strip()
            rule_label = RULE_LABELS_VN.get(rule_code, rule_code)

            recipients: List[str] = []
            if scope_type == "employee" and emp_id:
                emp_uid = resolve_employee_user_id(conn, str(emp_id))
                if emp_uid:
                    recipients.append(emp_uid)
                recipients.extend(resolve_direct_manager_user_ids(conn, str(emp_id), dept_id))
            if dept_id:
                recipients.extend(
                    resolve_department_manager_user_ids(
                        conn, str(dept_id), exclude_employee_id=str(emp_id) if emp_id else None
                    )
                )
            recipients.extend(hr_uids)
            if severity == "high" or rule_code == "R5":
                recipients.extend(exec_uids)

            unique_recipients = _unique_preserve_order(recipients)
            priority = "high" if (severity == "high" or rule_code == "R5") else "normal"
            sev_vn = "Cao" if severity == "high" else ("Trung bình" if severity == "medium" else "Thấp")
            title = f"Cảnh báo {rule_code} – {rule_label} (Mức {sev_vn})"
            short_msg = explanation[:240] + ("…" if len(explanation) > 240 else "")
            if not short_msg:
                short_msg = f"Phát hiện dấu hiệu bất thường {rule_code} ({rule_label}) trong kỳ {period}."

            for uid in unique_recipients:
                specs.append(
                    {
                        "recipient_user_id": uid,
                        "event_type": "anomaly_detected",
                        "title": title,
                        "message": short_msg,
                        "link_path": f"/anomalies/{anomaly_id}",
                        "entity_type": "anomaly",
                        "entity_id": str(anomaly_id),
                        "priority": priority,
                        "dedup_key": f"anomaly_detected:{dedup_base}:{uid}",
                    }
                )
        return specs

    return _safe_dispatch(conn, f"anomalies_detected:{len(anomalies)}", _build)


def notify_account_created(
    conn: Any,
    *,
    new_user_id: str,
    username: str,
    employee_id: str,
    employee_name: str,
    role_code: str,
    actor_user_id: str,
    actor_name: str,
) -> List[int]:
    """Matrix F (Accounts): Notify affected employee's new account + relevant HR/Admin within business scope."""

    def _build() -> List[Dict[str, Any]]:
        specs: List[Dict[str, Any]] = [
            {
                "recipient_user_id": new_user_id,
                "event_type": "account_created",
                "title": "Tài khoản đăng nhập của bạn đã được kích hoạt",
                "message": (
                    f"Tài khoản {username} (mã NV {employee_id}) đã được tạo bởi {actor_name}. "
                    "Vui lòng kiểm tra thông tin hồ sơ và đổi mật khẩu khi đăng nhập lần đầu."
                ),
                "link_path": "/profile",
                "entity_type": "user",
                "entity_id": new_user_id,
                "priority": "normal",
                "dedup_key": f"account_created:{new_user_id}:{new_user_id}",
            }
        ]

        # Notify active Admins (excluding actor) + active HR for business roles (excluding actor)
        oversight_uids: List[str] = []
        oversight_uids.extend(resolve_active_role_user_ids(conn, "admin", exclude_user_ids=(actor_user_id, new_user_id)))
        if role_code in ("employee", "manager", "hr"):
            oversight_uids.extend(
                resolve_active_role_user_ids(conn, "hr", exclude_user_ids=(actor_user_id, new_user_id))
            )

        for uid in _unique_preserve_order(oversight_uids, exclude=(actor_user_id, new_user_id)):
            specs.append(
                {
                    "recipient_user_id": uid,
                    "event_type": "account_created",
                    "title": f"Tài khoản mới được tạo: {username}",
                    "message": (
                        f"{actor_name} vừa cấp tài khoản đăng nhập {username} cho {employee_name} "
                        f"({employee_id}, nhóm quyền: {role_code})."
                    ),
                    "link_path": "/admin/accounts",
                    "entity_type": "user",
                    "entity_id": new_user_id,
                    "priority": "normal",
                    "dedup_key": f"account_created:{new_user_id}:{uid}",
                }
            )
        return specs

    return _safe_dispatch(conn, f"account_created:{new_user_id}", _build)


def notify_attendance_updated(
    conn: Any,
    *,
    record_id: int,
    employee_id: str,
    employee_name: str,
    department_id: str,
    work_date: str,
    status_val: str,
    check_in: Optional[str],
    check_out: Optional[str],
    reason: str,
    actor_user_id: str,
    actor_name: str,
) -> List[int]:
    """Matrix F (Attendance adjust): Notify affected employee + HR/Department Manager within business scope."""

    def _build() -> List[Dict[str, Any]]:
        fp_raw = f"{record_id}|{work_date}|{status_val}|{check_in or ''}|{check_out or ''}|{reason.strip()}"
        fp = hashlib.sha256(fp_raw.encode("utf-8")).hexdigest()[:12]

        specs: List[Dict[str, Any]] = []
        emp_uid = resolve_employee_user_id(conn, employee_id)
        if emp_uid and emp_uid != actor_user_id:
            specs.append(
                {
                    "recipient_user_id": emp_uid,
                    "event_type": "attendance_updated",
                    "title": f"Dữ liệu chấm công ngày {work_date} đã được cập nhật",
                    "message": (
                        f"HR ({actor_name}) đã điều chỉnh bản ghi chấm công ngày {work_date} của bạn "
                        f"(trạng thái: {status_val}). Lý do: {reason.strip()}."
                    ),
                    "link_path": "/attendance",
                    "entity_type": "attendance",
                    "entity_id": str(record_id),
                    "priority": "normal",
                    "dedup_key": f"attendance_updated:{record_id}:{fp}:{emp_uid}",
                }
            )

        # Related HR + department manager in business scope (Admin excluded since Admin has no attendance scope)
        oversight = _unique_preserve_order(
            [
                *resolve_active_role_user_ids(conn, "hr", exclude_user_ids=(actor_user_id,)),
                *resolve_direct_manager_user_ids(
                    conn, employee_id, department_id, exclude_user_ids=(actor_user_id,)
                ),
                *resolve_department_manager_user_ids(
                    conn, department_id, exclude_employee_id=employee_id, exclude_user_ids=(actor_user_id,)
                ),
            ],
            exclude=(actor_user_id, emp_uid or ""),
        )
        for uid in oversight:
            specs.append(
                {
                    "recipient_user_id": uid,
                    "event_type": "attendance_updated",
                    "title": f"Cập nhật chấm công nhân viên {employee_id} ({work_date})",
                    "message": (
                        f"{actor_name} đã điều chỉnh dữ liệu chấm công ngày {work_date} của "
                        f"{employee_name} ({employee_id}). Lý do: {reason.strip()}."
                    ),
                    "link_path": "/attendance",
                    "entity_type": "attendance",
                    "entity_id": str(record_id),
                    "priority": "normal",
                    "dedup_key": f"attendance_updated:{record_id}:{fp}:{uid}",
                }
            )
        return specs

    return _safe_dispatch(conn, f"attendance_updated:{record_id}", _build)


def notify_attendance_import_completed(
    conn: Any,
    *,
    batch_id: str,
    file_name: str,
    affected_employee_ids: Iterable[str],
    inserted: int,
    updated: int,
    actor_user_id: str,
) -> List[int]:
    """Matrix F (Attendance Excel/CSV import): Summary notification to affected employees and other active HR."""

    def _build() -> List[Dict[str, Any]]:
        if inserted + updated <= 0:
            return []
        specs: List[Dict[str, Any]] = []
        unique_emps = sorted({e.strip().upper() for e in affected_employee_ids if e and e.strip()})
        for emp_id in unique_emps:
            emp_uid = resolve_employee_user_id(conn, emp_id)
            if not emp_uid or emp_uid == actor_user_id:
                continue
            specs.append(
                {
                    "recipient_user_id": emp_uid,
                    "event_type": "attendance_updated",
                    "title": "Dữ liệu chấm công của bạn vừa được cập nhật",
                    "message": (
                        f"Bộ phận Nhân sự đã hoàn tất nhập dữ liệu chấm công từ tệp {file_name}. "
                        "Vui lòng kiểm tra bảng công cá nhân của bạn."
                    ),
                    "link_path": "/attendance",
                    "entity_type": "import",
                    "entity_id": batch_id,
                    "priority": "normal",
                    "dedup_key": f"attendance_import:{batch_id}:{emp_uid}",
                }
            )

        for hr_uid in resolve_active_role_user_ids(conn, "hr", exclude_user_ids=(actor_user_id,)):
            specs.append(
                {
                    "recipient_user_id": hr_uid,
                    "event_type": "attendance_updated",
                    "title": f"Hoàn tất nhập dữ liệu chấm công ({file_name})",
                    "message": (
                        f"Phiên nhập {batch_id} đã thêm {inserted} và cập nhật {updated} bản ghi chấm công "
                        f"cho {len(unique_emps)} nhân viên."
                    ),
                    "link_path": "/admin/import",
                    "entity_type": "import",
                    "entity_id": batch_id,
                    "priority": "normal",
                    "dedup_key": f"attendance_import_hr:{batch_id}:{hr_uid}",
                }
            )
        return specs

    return _safe_dispatch(conn, f"attendance_import:{batch_id}", _build)
