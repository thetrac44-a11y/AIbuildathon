import datetime as dt
from io import BytesIO

from app.services.daily_review import scan_day

from openpyxl import load_workbook
from tests.test_operations_import import test_env, _login
from app.db.connection import get_connection


def test_first_missing_day_and_leave_exemption(test_env):
    _,path=test_env
    day="2026-12-03"
    conn=get_connection(path)
    try:
        conn.execute("UPDATE employees SET employment_status='inactive' WHERE employee_id NOT IN ('NV007','NV008')")
        conn.execute("""INSERT INTO leave_requests(employee_id,from_date,to_date,leave_type,status,reason)
            VALUES('NV008',?,?,'annual','approved','Nghỉ cả ngày')""",(day,day))
        def unexcused():
            return [r[0] for r in conn.execute("SELECT employee_id FROM v_unexcused_absences WHERE work_date=?",(day,))]
        scan_day(conn,day,dt.datetime.fromisoformat(day+"T17:35"))
        assert unexcused()==[]
        for _ in range(2):
            scan_day(conn,day,dt.datetime.fromisoformat(day+"T18:01"))
        assert unexcused()==["NV007"]
        assert conn.execute("SELECT status FROM attendance WHERE employee_id='NV007' AND work_date=?",(day,)).fetchone()[0]=="absent"
        conn.execute("""INSERT INTO leave_requests(employee_id,from_date,to_date,leave_type,status,reason,leave_unit,start_time,end_time,leave_hours)
            VALUES('NV007',?,?,'annual','approved','Nghỉ buổi sáng','hourly','08:30','11:30',3)""",(day,day))
        assert unexcused()==[]
        scan_day(conn,day,dt.datetime.fromisoformat(day+"T18:02"))
        assert conn.execute("SELECT detail FROM daily_attendance_flags WHERE code='missing' AND employee_id='NV007'").fetchone()
        conn.execute("UPDATE leave_requests SET status='cancelled' WHERE employee_id='NV007' AND from_date=?",(day,))
        conn.execute("UPDATE attendance SET check_in=?,status='present' WHERE employee_id='NV007' AND work_date=?",(day+" 09:15:00",day))
        scan_day(conn,day,dt.datetime.fromisoformat(day+"T18:03"))
        assert unexcused()==[]
        conn.execute("""INSERT INTO attendance(employee_id,work_date,check_in,status)
            VALUES('NV008',?,?,'present')""",(day,day+" 09:00:00"))
        scan_day(conn,day,dt.datetime.fromisoformat(day+"T18:02"))
        assert conn.execute("SELECT count(*) FROM daily_attendance_flags WHERE code='leave' AND employee_id='NV008'").fetchone()[0]==1
    finally:
        conn.close()


def test_employee_dispute_correction_close_and_late_confirmation(test_env):
    client,path=test_env
    hr=_login(client,"hr@company.vn")
    emp=_login(client,"nv007@company.vn")
    period="/api/timesheets/2026-10"
    employee=period+"/staff/NV007"
    assert client.get(employee,headers=emp).status_code==404
    assert client.post(period+"/send",headers=emp,json={"deadline":"2026-10-31"}).status_code==403
    assert client.post(period+"/send",headers=hr,json={"deadline":"2026-10-31"}).status_code==200
    assert client.get(period+"/staff/NV008",headers=emp).status_code==403
    sheet=client.get(employee,headers=emp).json()
    assert sheet["days"] and sheet["revision"]==1
    assert client.post(employee+"/feedback",headers=emp,json={"revision":1,"action":"report","note":"Sai giờ ra"}).status_code==200
    assert client.post(period+"/close",headers=hr).status_code==409
    d=client.get(employee,headers=hr).json()["days"][1]
    original=(d["raw_in"],d["raw_out"])
    change={"day":d["date"],"check_in":"09:12","check_out":"17:00","reason":"Đã đối chiếu","version":d["version"]}
    assert client.post(employee+"/adjust",headers=hr,json=change).json()=={"pending":False}
    assert client.post(employee+"/adjust",headers=hr,json=change).status_code==409
    sheet=client.get(employee,headers=emp).json()
    fixed=sheet["days"][1]
    assert (fixed["raw_in"],fixed["raw_out"])==original
    assert fixed["check_in"]=="09:12" and fixed["hours"]>0 and sheet["revision"]==2
    assert client.post(employee+"/feedback",headers=emp,json={"revision":1,"action":"confirm"}).status_code==409
    assert client.post(period+"/close",headers=hr).status_code==200
    assert client.post(employee+"/feedback",headers=emp,json={"revision":2,"action":"confirm"}).status_code==200
    book=load_workbook(BytesIO(client.get(period+"/export",headers=hr).content),read_only=True)
    row=next(r for r in book.active.values if r[0]=="NV007" and r[2]==d["date"])
    assert row[3]=="09:12" and row[8]=="reconfirm"
    assert client.get(period+"/export",headers=emp).status_code==403
    day=client.get(employee,headers=hr).json()["days"][1]
    assert client.post(employee+"/adjust",headers=hr,json={**change,"check_out":"17:10","version":day["version"]}).json()=={"pending":True}
    pending=client.get(employee,headers=hr).json()["changes"][-1]
    approve=period+"/changes/"+pending["change_id"]+"/approve"
    assert client.post(approve,headers=hr).status_code==403
    assert client.post(approve,headers=_login(client,"hr2@company.vn")).status_code==200
    assert client.get(employee,headers=emp).json()["state"]=="reconfirm"
    book=load_workbook(BytesIO(client.get(period+"/export",headers=hr).content),read_only=True)
    assert list(book["Điều chỉnh sau chốt"].values)[1][0]=="NV007"
