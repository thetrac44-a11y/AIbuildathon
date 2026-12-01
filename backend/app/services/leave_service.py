from __future__ import annotations

import datetime
import re
from typing import Any, Dict, List, Optional, Tuple

from app.db.connection import is_postgres_connection

DEFAULT_SHIFT_START = "08:30"
DEFAULT_SHIFT_END = "17:30"
DEFAULT_LUNCH_START = "12:00"
DEFAULT_LUNCH_END = "13:00"
DEFAULT_BREAK_MINUTES = 60
DEFAULT_GRACE_LATE_MINUTES = 5
DEFAULT_TARGET_WORK_HOURS = 8.0
MIN_HOURLY_LEAVE_MINUTES = 30
HOURLY_STEP_MINUTES = 30

_HHMM_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


def parse_hhmm_to_minutes(value: str) -> int:
    text = (value or "").strip()
    match = _HHMM_RE.match(text)
    if not match:
        raise ValueError("Định dạng giờ không hợp lệ (yêu cầu HH:MM, ví dụ 09:00 hoặc 14:30).")
    return int(match.group(1)) * 60 + int(match.group(2))


def normalize_hhmm(value: Optional[str], fallback: str) -> str:
    if not value:
        return fallback
    text = str(value).strip()
    if len(text) >= 5 and _HHMM_RE.match(text[:5]):
        return text[:5]
    return fallback


def round_leave_days(value: float) -> float:
    return round(float(value), 4)


def format_hours_vn(hours: float) -> str:
    rounded = round(float(hours), 2)
    if abs(rounded - round(rounded)) < 1e-6:
        return f"{int(round(rounded))} giờ"
    return f"{rounded:g} giờ"


def format_days_vn(days: float) -> str:
    rounded = round(float(days), 4)
    if abs(rounded - round(rounded)) < 1e-6:
        return f"{int(round(rounded))} ngày"
    return f"{rounded:g} ngày"


def get_employee_shift_policy(
    conn: Any,
    employee_id: str,
    work_date: Optional[str] = None,
) -> Dict[str, Any]:
    """Load effective shift policy for an employee with safe company default fallback."""
    target_date = work_date or datetime.date.today().isoformat()
    default_policy = {
        "work_start": DEFAULT_SHIFT_START,
        "work_end": DEFAULT_SHIFT_END,
        "lunch_start": DEFAULT_LUNCH_START,
        "lunch_end": DEFAULT_LUNCH_END,
        "break_minutes": DEFAULT_BREAK_MINUTES,
        "grace_late_minutes": DEFAULT_GRACE_LATE_MINUTES,
        "target_work_hours": DEFAULT_TARGET_WORK_HOURS,
    }

    try:
        emp = conn.execute(
            "SELECT department_id FROM employees WHERE employee_id = ?",
            (employee_id,),
        ).fetchone()
        dept_id = emp["department_id"] if emp else None
        pg = is_postgres_connection(conn)
        active_cond = "is_active = TRUE" if pg else "is_active = 1"
        row = conn.execute(
            f"""
            SELECT work_start, work_end, break_minutes, grace_late_minutes, target_work_hours
            FROM attendance_policies
            WHERE {active_cond}
              AND (department_id = ? OR department_id IS NULL)
              AND effective_from <= ?
              AND (effective_to IS NULL OR effective_to >= ?)
            ORDER BY CASE WHEN department_id IS NOT NULL THEN 0 ELSE 1 END,
                     effective_from DESC,
                     policy_id DESC
            LIMIT 1
            """,
            (dept_id, target_date, target_date),
        ).fetchone()
        if not row:
            return default_policy

        work_start = normalize_hhmm(str(row["work_start"]), DEFAULT_SHIFT_START)
        work_end = normalize_hhmm(str(row["work_end"]), DEFAULT_SHIFT_END)
        break_minutes = int(row["break_minutes"] if row["break_minutes"] is not None else DEFAULT_BREAK_MINUTES)
        grace_late_minutes = int(
            row["grace_late_minutes"] if row["grace_late_minutes"] is not None else DEFAULT_GRACE_LATE_MINUTES
        )
        target_work_hours = float(
            row["target_work_hours"] if row["target_work_hours"] is not None else DEFAULT_TARGET_WORK_HOURS
        )
        if target_work_hours <= 0:
            target_work_hours = DEFAULT_TARGET_WORK_HOURS

        lunch_start = DEFAULT_LUNCH_START if break_minutes > 0 else None
        lunch_end: Optional[str] = None
        if break_minutes > 0:
            lunch_end_min = parse_hhmm_to_minutes(DEFAULT_LUNCH_START) + break_minutes
            lunch_end = f"{lunch_end_min // 60:02d}:{lunch_end_min % 60:02d}"

        return {
            "work_start": work_start,
            "work_end": work_end,
            "lunch_start": lunch_start,
            "lunch_end": lunch_end,
            "break_minutes": break_minutes,
            "grace_late_minutes": grace_late_minutes,
            "target_work_hours": target_work_hours,
        }
    except Exception as exc:
        msg = str(exc).lower()
        if "no such table" in msg or "does not exist" in msg or "undefinedtable" in msg:
            if is_postgres_connection(conn):
                conn.rollback()
            return default_policy
        raise


def calculate_hourly_leave_duration(
    start_time: str,
    end_time: str,
    *,
    work_start: str = DEFAULT_SHIFT_START,
    work_end: str = DEFAULT_SHIFT_END,
    lunch_start: Optional[str] = DEFAULT_LUNCH_START,
    lunch_end: Optional[str] = DEFAULT_LUNCH_END,
    target_work_hours: float = DEFAULT_TARGET_WORK_HOURS,
    min_minutes: int = MIN_HOURLY_LEAVE_MINUTES,
    step_minutes: int = HOURLY_STEP_MINUTES,
) -> Tuple[float, float]:
    """Validate an hourly leave window and return `(leave_hours, leave_days)` net of lunch break."""
    start_min = parse_hhmm_to_minutes(start_time)
    end_min = parse_hhmm_to_minutes(end_time)
    shift_start_min = parse_hhmm_to_minutes(work_start)
    shift_end_min = parse_hhmm_to_minutes(work_end)

    if end_min <= start_min:
        raise ValueError("Giờ kết thúc phải lớn hơn giờ bắt đầu.")

    if start_min < shift_start_min or end_min > shift_end_min:
        raise ValueError(
            f"Khoảng thời gian nghỉ theo giờ phải nằm trong ca làm việc ({work_start} – {work_end})."
        )

    lunch_overlap = 0
    if lunch_start and lunch_end:
        lunch_start_min = parse_hhmm_to_minutes(lunch_start)
        lunch_end_min = parse_hhmm_to_minutes(lunch_end)
        if lunch_end_min > lunch_start_min:
            lunch_overlap = max(0, min(end_min, lunch_end_min) - max(start_min, lunch_start_min))

    net_minutes = (end_min - start_min) - lunch_overlap
    if net_minutes <= 0:
        raise ValueError(
            f"Khoảng thời gian chọn nằm hoàn toàn trong giờ nghỉ trưa ({lunch_start} – {lunch_end})."
        )
    if net_minutes < min_minutes:
        raise ValueError(
            f"Thời gian nghỉ theo giờ tối thiểu là {min_minutes} phút ({min_minutes / 60.0:g} giờ)."
        )
    if step_minutes > 0 and (net_minutes % step_minutes) != 0:
        raise ValueError(
            f"Thời gian nghỉ theo giờ phải theo bước {step_minutes} phút (ví dụ: 0.5 giờ, 1 giờ, 1.5 giờ, 2 giờ)."
        )

    leave_hours = round(net_minutes / 60.0, 2)
    if leave_hours > target_work_hours + 1e-6:
        raise ValueError(
            f"Tổng số giờ nghỉ theo giờ trong ngày không được vượt quá {target_work_hours:g} giờ."
        )

    leave_days = round_leave_days(leave_hours / target_work_hours)
    return leave_hours, leave_days


def check_leave_overlap(
    conn: Any,
    *,
    employee_id: str,
    from_date: str,
    to_date: str,
    leave_unit: str,
    start_time: Optional[str] = None,
    end_time: Optional[str] = None,
    requested_hours: Optional[float] = None,
    target_work_hours: float = DEFAULT_TARGET_WORK_HOURS,
) -> Optional[Tuple[int, str]]:
    """Return `(http_status_code, vietnamese_message)` if request overlaps or exceeds daily cap, else None."""
    existing_rows = conn.execute(
        """
        SELECT request_id, from_date, to_date, status, leave_unit, start_time, end_time, leave_hours
        FROM leave_requests
        WHERE employee_id = ?
          AND status IN ('pending', 'approved')
          AND NOT (to_date < ? OR from_date > ?)
        ORDER BY from_date ASC, start_time ASC, request_id ASC
        """,
        (employee_id, from_date, to_date),
    ).fetchall()

    if not existing_rows:
        return None

    if leave_unit == "full_day":
        return (
            409,
            "Khoảng thời gian nghỉ bị trùng với một đơn đang chờ duyệt hoặc đã được duyệt.",
        )

    # Hourly leave (always single day: from_date == to_date)
    req_start_min = parse_hhmm_to_minutes(start_time or "")
    req_end_min = parse_hhmm_to_minutes(end_time or "")
    same_day_existing_hours = 0.0

    for row in existing_rows:
        existing_unit = str(row["leave_unit"] or "full_day")
        if existing_unit != "hourly":
            return (
                409,
                f"Ngày {from_date} đã có đơn nghỉ nguyên ngày đang chờ duyệt hoặc đã được duyệt (Đơn #{row['request_id']}).",
            )
        ex_start = str(row["start_time"] or "")
        ex_end = str(row["end_time"] or "")
        if ex_start and ex_end:
            ex_start_min = parse_hhmm_to_minutes(ex_start)
            ex_end_min = parse_hhmm_to_minutes(ex_end)
            if req_start_min < ex_end_min and req_end_min > ex_start_min:
                return (
                    409,
                    f"Khoảng giờ nghỉ ({start_time} – {end_time}) bị trùng với đơn nghỉ theo giờ #{row['request_id']} ({ex_start} – {ex_end}) trong ngày {from_date}.",
                )
        same_day_existing_hours += float(row["leave_hours"] or 0.0)

    if requested_hours is not None and (same_day_existing_hours + requested_hours) > target_work_hours + 1e-6:
        return (
            400,
            f"Tổng số giờ nghỉ trong ngày {from_date} ({same_day_existing_hours + requested_hours:g} giờ) vượt quá mức tối đa {target_work_hours:g} giờ/ngày.",
        )

    return None


def get_approved_hourly_leaves_for_date(
    conn: Any,
    employee_id: str,
    work_date: str,
) -> List[Dict[str, Any]]:
    """Fetch approved hourly leaves for an employee on a specific YYYY-MM-DD date."""
    try:
        rows = conn.execute(
            """
            SELECT request_id, leave_type, from_date, to_date, start_time, end_time, leave_hours
            FROM leave_requests
            WHERE employee_id = ?
              AND status = 'approved'
              AND leave_unit = 'hourly'
              AND from_date = ?
            ORDER BY start_time ASC, request_id ASC
            """,
            (employee_id, work_date),
        ).fetchall()
    except Exception as exc:
        msg = str(exc).lower()
        if "no such column" in msg or "does not exist" in msg:
            if is_postgres_connection(conn):
                conn.rollback()
            return []
        raise

    out: List[Dict[str, Any]] = []
    for r in rows:
        out.append(
            {
                "request_id": int(r["request_id"]),
                "leave_type": str(r["leave_type"]),
                "from_date": str(r["from_date"])[:10],
                "to_date": str(r["to_date"])[:10],
                "start_time": str(r["start_time"] or ""),
                "end_time": str(r["end_time"] or ""),
                "leave_hours": float(r["leave_hours"] or 0.0),
            }
        )
    return out
