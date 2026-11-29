"""Atomic single-session-per-day check-in and check-out."""

from __future__ import annotations

import sqlite3
from datetime import datetime

from config import LOCAL_TZ


class AttendanceConflict(ValueError):
    pass


def mark_attendance(conn: sqlite3.Connection, employee_id: int, action: str, now: datetime | None = None) -> dict:
    if action not in {"check-in", "check-out"}:
        raise ValueError("Thao tác chấm công không hợp lệ.")
    current = now or datetime.now(LOCAL_TZ)
    work_date = current.date().isoformat()
    timestamp = current.isoformat(timespec="microseconds")
    conn.execute("BEGIN IMMEDIATE")
    try:
        employee = conn.execute(
            "SELECT id, employee_code, full_name, department, is_active FROM employees WHERE id = ?",
            (employee_id,),
        ).fetchone()
        if employee is None or not employee["is_active"]:
            raise AttendanceConflict("Nhân viên không còn hoạt động.")
        record = conn.execute(
            "SELECT id, check_in, check_out FROM attendance WHERE employee_id = ? AND work_date = ?",
            (employee_id, work_date),
        ).fetchone()
        if action == "check-in":
            if record is not None:
                raise AttendanceConflict("Hôm nay đã check-in; không thể check-in trùng.")
            conn.execute(
                "INSERT INTO attendance(employee_id, work_date, check_in, status, source, created_at) VALUES (?, ?, ?, 'checked_in', 'face', ?)",
                (employee_id, work_date, timestamp, timestamp),
            )
        else:
            if record is None:
                raise AttendanceConflict("Chưa check-in hôm nay; không thể check-out.")
            if record["check_out"] is not None:
                raise AttendanceConflict("Hôm nay đã check-out; không thể check-out trùng.")
            if timestamp <= record["check_in"]:
                raise AttendanceConflict("Giờ check-out phải sau giờ check-in.")
            conn.execute("UPDATE attendance SET check_out = ?, status = 'completed' WHERE id = ? AND check_out IS NULL", (timestamp, record["id"]))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return {
        "employee_id": employee_id,
        "employee_code": employee["employee_code"],
        "full_name": employee["full_name"],
        "department": employee["department"],
        "action": action,
        "work_date": work_date,
        "timestamp": timestamp,
    }

