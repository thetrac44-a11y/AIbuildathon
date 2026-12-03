import datetime as dt
import os

from app.services.sheet_service import notice, times
from app.services.leave_service import get_employee_shift_policy


def flag(conn, emp, day, code, detail):
    added=conn.execute("""INSERT INTO daily_attendance_flags(employee_id,work_date,code,detail) VALUES(?,?,?,?)
        ON CONFLICT(employee_id,work_date,code) DO NOTHING""",(emp,day,code,detail)).rowcount
    if added:
        notice(conn,emp,day[:7],"Chấm công cần đối chiếu",f"{emp} · {day}: {detail}",f"{emp}:{day}:{code}",hr=True)


def scan_day(conn, day, local_now):
    if day > local_now.date().isoformat():
        return
    holiday = conn.execute("SELECT 1 FROM holidays WHERE holiday_date=?", (day,)).fetchone()
    ordinary = dt.date.fromisoformat(day).weekday()<5 and not holiday
    rows=conn.execute("""SELECT e.employee_id,v.check_in,v.check_out,v.status,o.id AS ot,w.start_time,w.end_time
        FROM employees e LEFT JOIN v_attendance_daily v ON v.employee_id=e.employee_id AND v.work_date=?
        LEFT JOIN overtime_requests o ON o.employee_id=e.employee_id AND o.work_date=? AND o.status='approved'
        LEFT JOIN ot_windows w ON w.employee_id=o.employee_id AND w.work_date=o.work_date
        WHERE e.employment_status='active' AND e.start_date<=?""",(day,day,day)).fetchall()
    leaves=conn.execute("""SELECT employee_id,leave_unit,start_time,end_time FROM leave_requests WHERE status='approved'
        AND from_date<=? AND to_date>=?""",(day,day)).fetchall()
    by_person={}
    for leave in leaves:
        by_person.setdefault(leave["employee_id"],[]).append(leave)
    for r in rows:
        emp=r["employee_id"]
        ci,co=times(r["check_in"]),times(r["check_out"])
        leave=by_person.get(emp,[])
        full=any(l["leave_unit"]=="full_day" for l in leave)
        on_leave=full or any(str(l["start_time"])[:5] < t < str(l["end_time"])[:5] for l in leave for t in (ci,co) if t)
        if on_leave and (ci or co):
            flag(conn,emp,day,"leave","Có lượt chấm trong thời gian nghỉ đã duyệt")
        pol=get_employee_shift_policy(conn,emp,day)
        start,end=pol["work_start"],pol["work_end"]
        grace=int(os.getenv("ATTENDANCE_MISSING_GRACE_MINUTES","30"))
        due=dt.datetime.fromisoformat(day+"T"+end)+dt.timedelta(minutes=grace)
        scheduled = ordinary and r["status"] not in ("holiday", "weekend", "on_leave")
        if scheduled and not full and local_now.replace(tzinfo=None)>=due and not(ci and co):
            if not (ci or co or leave):
                conn.execute("""INSERT INTO attendance(employee_id,work_date,status,source)
                    VALUES(?,?,'absent','daily_review') ON CONFLICT(employee_id,work_date) DO NOTHING""", (emp,day))
                flag(conn,emp,day,"unexcused_absence","Nghỉ không phép · thiếu cả giờ vào và giờ ra, không có đơn nghỉ được duyệt")
            else:
                label = ("Thiếu giờ ra" if ci else "Thiếu giờ vào" if co else
                         "Thiếu chấm công ngoài thời gian nghỉ theo giờ đã duyệt")
                flag(conn,emp,day,"missing",label)
        if co and ordinary and co<end and not full and not any(
            l["leave_unit"]=="hourly" and l["start_time"][:5]<=co and l["end_time"][:5]>=end for l in leave):
            flag(conn,emp,day,"early",f"Ra lúc {co}, ca kết thúc {end}")
        intervals=[]
        if ci and co:
            if ordinary:
                intervals=[(ci,min(start,co)),(max(end,ci),co)]
            else:
                intervals=[(ci,co)]
        intervals=[(a,b) for a,b in intervals if a<b]
        if intervals:
            if not r["ot"]:
                flag(conn,emp,day,"ot","Làm ngoài ca, chưa có đơn OT đã duyệt")
            elif not r["start_time"]:
                flag(conn,emp,day,"ot_window","Đơn OT cũ chưa ghi khung giờ để đối chiếu")
            elif any(a<r["start_time"] or b>r["end_time"] for a,b in intervals):
                flag(conn,emp,day,"ot_excess","Thời gian thực tế ngoài khung OT đã duyệt")
