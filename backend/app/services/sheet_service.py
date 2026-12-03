import calendar
import datetime as dt
import hashlib
import json
import re
from uuid import uuid4

from fastapi import HTTPException
from app.db.connection import is_postgres_connection
from app.services.leave_service import get_employee_shift_policy
from app.services.notification_service import create_notification, resolve_active_role_user_ids, resolve_employee_user_id


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="microseconds")


def month_bounds(period):
    if not re.fullmatch(r"(?:19|20)\d{2}-(?:0[1-9]|1[0-2])", period):
        raise HTTPException(422, "Kỳ công không hợp lệ")
    year, month = map(int, period.split("-"))
    return period + "-01", f"{period}-{calendar.monthrange(year,month)[1]}"


def lock_period(conn, period):
    month_bounds(period)
    conn.execute("BEGIN IMMEDIATE")
    conn.execute("INSERT INTO sheet_periods(period) VALUES (?) ON CONFLICT(period) DO NOTHING", (period,))
    suffix = " FOR UPDATE" if is_postgres_connection(conn) else ""
    return conn.execute("SELECT * FROM sheet_periods WHERE period=?" + suffix, (period,)).fetchone()


def staff(conn, period):
    return conn.execute("""SELECT employee_id, full_name,start_date FROM employees WHERE start_date<=?
        AND (employment_status='active' OR EXISTS(SELECT 1 FROM attendance a WHERE a.employee_id=employees.employee_id
        AND a.work_date BETWEEN ? AND ?)) ORDER BY employee_id""",
        (month_bounds(period)[1], *month_bounds(period))).fetchall()


def event(conn, period, emp, revision, actor, action, note=""):
    conn.execute("INSERT INTO sheet_events VALUES(?,?,?,?,?,?,?,?)",
                 (uuid4().hex, period, emp, revision, actor, action, note, now()))


def notice(conn, emp, period, title, message, key, hr=False):
    recipients = resolve_active_role_user_ids(conn, "hr") if hr else [resolve_employee_user_id(conn, emp)]
    for uid in filter(None, recipients):
        create_notification(conn, recipient_user_id=uid, event_type="timesheet", title=title, message=message,
                            link_path=f"/timesheets?period={period}", dedup_key=f"sheet:{key}:{uid}")


def times(value):
    return str(value)[11:16] if value else ""


def minutes(t):
    h, m = map(int, t.split(":")[:2])
    return h*60+m


def snapshot(conn, period, emp):
    start, end = month_bounds(period)
    employee = conn.execute("SELECT full_name,start_date FROM employees WHERE employee_id=?", (emp,)).fetchone()
    if not employee:
        raise HTTPException(404, "Không tìm thấy nhân viên")
    records = {r["work_date"]: dict(r) for r in conn.execute("""
        SELECT v.work_date,v.check_in,v.check_out,v.work_hours,v.late_minutes,v.status,
        a.check_in AS raw_in,a.check_out AS raw_out,c.reason,c.change_id,
        EXISTS (SELECT 1 FROM v_unexcused_absences u WHERE u.employee_id=v.employee_id AND u.work_date=v.work_date) AS unexcused
        FROM v_attendance_daily v JOIN attendance a ON a.id=v.id
        LEFT JOIN punch_effective p ON p.employee_id=a.employee_id AND p.work_date=a.work_date
        LEFT JOIN punch_changes c ON c.change_id=p.change_id
        WHERE v.employee_id=? AND v.work_date BETWEEN ? AND ?""", (emp,start,end)).fetchall()}
    leaves = conn.execute("""SELECT from_date,to_date,leave_type,leave_unit,start_time,end_time,leave_hours
        FROM leave_requests WHERE employee_id=? AND status='approved' AND from_date<=? AND to_date>=?
        ORDER BY request_id""", (emp,end,start)).fetchall()
    holidays = {r[0] for r in conn.execute("SELECT holiday_date FROM holidays WHERE holiday_date BETWEEN ? AND ?", (start,end)).fetchall()}
    overtime = {r[0]: dict(r) for r in conn.execute("""SELECT o.work_date,w.start_time,w.end_time FROM overtime_requests o
        LEFT JOIN ot_windows w ON w.employee_id=o.employee_id AND w.work_date=o.work_date
        WHERE o.employee_id=? AND o.work_date BETWEEN ? AND ? AND o.status='approved'""",(emp,start,end)).fetchall()}
    days = []
    for n in range(1,int(end[-2:])+1):
        date = f"{period}-{n:02d}"
        if date < employee["start_date"]:
            continue
        policy = get_employee_shift_policy(conn, emp, date)
        scheduled = dt.date.fromisoformat(date).weekday()<5 and date not in holidays
        r = records.get(date, {})
        ci, co = times(r.get("check_in")), times(r.get("check_out"))
        leave = [dict(l) for l in leaves if l["from_date"] <= date <= l["to_date"]]
        start_at, end_at = policy["work_start"], policy["work_end"]
        effective_start, effective_end = start_at,end_at
        for l in leave:
            if l["leave_unit"] == "hourly":
                a,b = l["start_time"][:5],l["end_time"][:5]
                if a <= start_at < b:
                    effective_start = max(effective_start,b)
                if a < end_at <= b:
                    effective_end = min(effective_end,a)
        late = max(0,minutes(ci)-minutes(effective_start)) if ci and scheduled else 0
        early = max(0,minutes(effective_end)-minutes(co)) if co and scheduled else 0
        ot = overtime.get(date)
        worked_ot = 0
        if ci and co:
            worked_ot = (max(0,minutes(co)-minutes(ci)) if not scheduled else
                         max(0,min(minutes(co),minutes(start_at))-minutes(ci)) +
                         max(0,minutes(co)-max(minutes(ci),minutes(end_at))))
        days.append(dict(date=date,scheduled=scheduled,shift_start=start_at,shift_end=end_at,
                         lunch=policy["break_minutes"], target=policy["target_work_hours"] if scheduled else 0,
                         check_in=ci,check_out=co,raw_in=times(r.get("raw_in")),raw_out=times(r.get("raw_out")),
                         hours=r.get("work_hours") if ci and co else None, reason=r.get("reason"),change_id=r.get("change_id"),
                         late=late if late>policy["grace_late_minutes"] else 0,early=early,leave=leave,ot=ot,
                         unexcused=bool(r.get("unexcused")),ot_minutes=worked_ot))
    return dict(employee_id=emp,full_name=employee["full_name"],period=period,days=days)


def sheet_row(conn, period, emp):
    return conn.execute("SELECT * FROM employee_sheets WHERE period=? AND employee_id=?", (period,emp)).fetchone()


def publish(conn, period, emp, actor, force=False):
    snap = json.dumps(snapshot(conn,period,emp), ensure_ascii=False)
    old = sheet_row(conn,period,emp)
    if old and old["snapshot"]==snap and not force:
        return
    revision = old["revision"]+1 if old else 1
    state = "reconfirm" if old else "sent"
    conn.execute("""INSERT INTO employee_sheets VALUES(?,?,?,?,?,NULL) ON CONFLICT(period,employee_id)
        DO UPDATE SET revision=excluded.revision,state=excluded.state,snapshot=excluded.snapshot,confirmed_at=NULL""",
        (period,emp,revision,state,snap))
    conn.execute("INSERT INTO sheet_versions VALUES(?,?,?,?,?)",(period,emp,revision,snap,now()))
    event(conn,period,emp,revision,actor,"sent")
    notice(conn,emp,period,"Xác nhận bảng công",f"Bảng công {period}, phiên bản {revision}",f"{period}:{emp}:v{revision}")


def version(conn, emp, day):
    row=conn.execute("""SELECT a.check_in,a.check_out,a.status,p.change_id FROM attendance a LEFT JOIN punch_effective p
        ON p.employee_id=a.employee_id AND p.work_date=a.work_date WHERE a.employee_id=? AND a.work_date=?""",(emp,day)).fetchone()
    return hashlib.sha256(str(tuple(row[k] for k in row.keys()) if row else None).encode()).hexdigest()


def apply_change(conn, change, approver):
    emp, day = change["employee_id"], change["work_date"]
    if version(conn,emp,day)!=change["base_version"]:
        raise HTTPException(409,"Dữ liệu đã thay đổi. Hãy kiểm tra lại trước khi điều chỉnh.")
    conn.execute("""INSERT INTO attendance(employee_id,work_date,status,source) VALUES(?,?,'absent','hr_adjusted')
        ON CONFLICT(employee_id,work_date) DO NOTHING""",(emp,day))
    conn.execute("""INSERT INTO punch_effective VALUES(?,?,?) ON CONFLICT(employee_id,work_date)
        DO UPDATE SET change_id=excluded.change_id""",(emp,day,change["change_id"]))
    conn.execute("UPDATE punch_changes SET state='applied',approved_by=? WHERE change_id=?", (approver,change["change_id"]))
    period=day[:7]
    conn.execute("INSERT INTO sheet_events VALUES(?,?,?,?,?,?,?,?)",
                 (change["change_id"],period,emp,0,approver,"applied",change["reason"],now()))
    if sheet_row(conn,period,emp):
        publish(conn,period,emp,approver)
    notice(conn,emp,period,"HR đã điều chỉnh công",f"{day}: {times(change['original_in'])}–{times(change['original_out'])} → "
           f"{times(change['new_in'])}–{times(change['new_out'])}. {change['reason']}",change["change_id"])
