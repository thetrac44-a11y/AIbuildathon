import datetime as dt
import io
import json
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Response
from openpyxl import Workbook
from pydantic import BaseModel, Field

from app.core.security import get_current_user, get_db_dependency
from app.services import sheet_service as s
from app.services.daily_review import scan_day
from app.services.face_attendance_service import _company_now

router=APIRouter(prefix="/api/timesheets",tags=["timesheets"])


def hr(user):
    return user.role.value=="hr" and "attendance.adjust" in user.permissions


def require_hr(user=Depends(get_current_user)):
    if not hr(user):
        raise HTTPException(403,"Cần quyền điều chỉnh công của HR")
    return user


def check_owner(emp,user):
    if emp!=user.employee_id and not hr(user):
        raise HTTPException(403,"Chỉ được xem bảng công của mình")


class Send(BaseModel):
    deadline: dt.date


class Feedback(BaseModel):
    revision: int
    action: Literal["confirm","report","reply"]
    note: str=Field(default="",max_length=2000)
    day: dt.date | None=None


class Change(BaseModel):
    day: dt.date
    check_in: str=Field(pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")
    check_out: str=Field(pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")
    reason: str=Field(min_length=3,max_length=1000)
    version: str


@router.get("/{period}")
def listing(period:str,user=Depends(get_current_user),conn=Depends(get_db_dependency)):
    s.month_bounds(period)
    is_hr=hr(user)
    restriction="" if is_hr else " AND s.employee_id=?"
    args=(period,) if is_hr else (period,user.employee_id)
    rows=conn.execute("""SELECT s.employee_id,e.full_name,s.period,s.revision,s.state,s.confirmed_at,p.deadline
        FROM employee_sheets s JOIN employees e ON e.employee_id=s.employee_id JOIN sheet_periods p ON p.period=s.period
        WHERE (s.period=? OR (s.period<? AND s.state!='confirmed'))"""+restriction+
        " ORDER BY s.period,s.employee_id",(period,*args)).fetchall()
    items=[dict(r) for r in rows]
    if is_hr:
        sent={r["employee_id"] for r in items if r["period"]==period}
        items.extend(dict(employee_id=r["employee_id"],full_name=r["full_name"],period=period,state="draft",revision=0)
                     for r in s.staff(conn,period) if r["employee_id"] not in sent)
    meta=conn.execute("SELECT deadline,closed_at FROM sheet_periods WHERE period=?",(period,)).fetchone()
    requests=conn.execute("""SELECT change_id,employee_id,work_date,reason FROM punch_changes WHERE state='pending'
        AND work_date BETWEEN ? AND ? ORDER BY work_date""",s.month_bounds(period)).fetchall() if is_hr else []
    return dict(items=items,meta=dict(meta) if meta else {},hr=is_hr,requests=[dict(r) for r in requests])


@router.post("/{period}/send")
def send(period:str,body:Send,user=Depends(require_hr),conn=Depends(get_db_dependency)):
    p=s.lock_period(conn,period)
    if p["closed_at"]:
        raise HTTPException(409,"Kỳ đã chốt")
    if str(body.deadline)<s.month_bounds(period)[0]:
        raise HTTPException(422,"Hạn xác nhận trước kỳ công")
    conn.execute("UPDATE sheet_periods SET deadline=? WHERE period=?",(str(body.deadline),period))
    for r in s.staff(conn,period):
        s.publish(conn,period,r["employee_id"],user.user_id)
    conn.commit()
    return {"ok":True}


@router.get("/{period}/staff/{emp}")
def detail(period:str,emp:str,user=Depends(get_current_user),conn=Depends(get_db_dependency)):
    s.month_bounds(period)
    check_owner(emp,user)
    row=s.sheet_row(conn,period,emp)
    if not row and not hr(user):
        raise HTTPException(404,"Bảng công chưa gửi")
    data=json.loads(row["snapshot"]) if row else s.snapshot(conn,period,emp)
    if hr(user):
        for day in data["days"]:
            day["version"]=s.version(conn,emp,day["date"])
    history=conn.execute("""SELECT revision,action,note,created,actor FROM sheet_events WHERE period=?
        AND employee_id=? ORDER BY created""",(period,emp)).fetchall()
    changes=conn.execute("""SELECT change_id,work_date,original_in,original_out,new_in,new_out,reason,actor,approved_by,state,created
        FROM punch_changes WHERE employee_id=? AND work_date BETWEEN ? AND ? ORDER BY created""",(emp,*s.month_bounds(period))).fetchall()
    return dict(**data,state=row["state"] if row else "draft",revision=row["revision"] if row else 0,
                history=[dict(r) for r in history],changes=[dict(r) for r in changes])


@router.post("/{period}/staff/{emp}/feedback")
def feedback(period:str,emp:str,body:Feedback,user=Depends(get_current_user),conn=Depends(get_db_dependency)):
    if body.action=="reply":
        require_hr(user)
    elif emp!=user.employee_id:
        raise HTTPException(403,"Chỉ nhân viên sở hữu được phản hồi")
    p=s.lock_period(conn,period)
    row=s.sheet_row(conn,period,emp)
    if not row:
        raise HTTPException(404,"Chưa gửi bảng công")
    if not p["closed_at"]:
        s.publish(conn,period,emp,"system")
        row=s.sheet_row(conn,period,emp)
    if body.revision!=row["revision"]:
        conn.commit()
        raise HTTPException(409,"Bảng công đã thay đổi, hãy mở lại")
    if body.day and str(body.day)[:7]!=period:
        raise HTTPException(422,"Ngày không thuộc kỳ công")
    if row["state"]=="confirmed" or (row["state"]=="reported")!=(body.action=="reply"):
        raise HTTPException(409,"Trạng thái đã thay đổi")
    if body.action!="confirm" and len(body.note.strip())<3:
        raise HTTPException(422,"Cần nhập nội dung phản hồi")
    note=(str(body.day)+" · " if body.day else "")+body.note.strip()
    state={"confirm":"confirmed","report":"reported","reply":"reconfirm"}[body.action]
    conn.execute("UPDATE employee_sheets SET state=?,confirmed_at=? WHERE period=? AND employee_id=?",
                 (state,s.now() if state=="confirmed" else None,period,emp))
    s.event(conn,period,emp,row["revision"],user.user_id,body.action,note)
    if body.action!="confirm":
        s.notice(conn,emp,period,"Phản hồi bảng công",f"{emp} · {period}: {note}",uuid4().hex,hr=body.action=="report")
    conn.commit()
    return {"state":state}


@router.post("/{period}/staff/{emp}/adjust")
def adjust(period:str,emp:str,body:Change,user=Depends(require_hr),conn=Depends(get_db_dependency)):
    p=s.lock_period(conn,period)
    day=str(body.day)
    if day[:7]!=period or body.check_out<=body.check_in or len(body.reason.strip())<3:
        raise HTTPException(422,"Kiểm tra ngày, giờ vào/ra và lý do")
    if not conn.execute("SELECT 1 FROM employees WHERE employee_id=? AND start_date<=?",(emp,day)).fetchone():
        raise HTTPException(422,"Nhân viên chưa làm việc tại ngày này")
    if day>str(_company_now(conn)[0].date()):
        raise HTTPException(422,"Chỉ điều chỉnh ngày công đã phát sinh")
    if body.version!=s.version(conn,emp,day):
        raise HTTPException(409,"Bản ghi đã thay đổi. Mở lại bảng công.")
    old=conn.execute("SELECT check_in,check_out FROM v_attendance_daily WHERE employee_id=? AND work_date=?",(emp,day)).fetchone()
    change_id=uuid4().hex
    conn.execute("INSERT INTO punch_changes VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                 (change_id,emp,day,old[0] if old else None,old[1] if old else None,day+" "+body.check_in+":00",
                  day+" "+body.check_out+":00",body.reason.strip(),user.user_id,None,"pending",s.now(),body.version))
    pending=bool(p["closed_at"] or emp==user.employee_id)
    if pending:
        s.notice(conn,emp,period,"Điều chỉnh cần HR khác duyệt",f"{emp} · {day}: {body.reason}",change_id,hr=True)
    else:
        s.apply_change(conn,conn.execute("SELECT * FROM punch_changes WHERE change_id=?",(change_id,)).fetchone(),user.user_id)
    conn.commit()
    return {"pending":pending}


@router.post("/{period}/changes/{change_id}/{decision}")
def decide(period:str,change_id:str,decision:Literal["approve","reject"],user=Depends(require_hr),conn=Depends(get_db_dependency)):
    s.lock_period(conn,period)
    r=conn.execute("SELECT * FROM punch_changes WHERE change_id=?",(change_id,)).fetchone()
    if not r or r["work_date"][:7]!=period or r["state"]!="pending":
        raise HTTPException(409,"Yêu cầu không còn chờ duyệt")
    if r["actor"]==user.user_id or r["employee_id"]==user.employee_id:
        raise HTTPException(403,"Cần HR độc lập phê duyệt")
    if decision=="approve":
        s.apply_change(conn,r,user.user_id)
    else:
        conn.execute("UPDATE punch_changes SET approved_by=?,state='rejected' WHERE change_id=?",(user.user_id,change_id))
    conn.commit()
    return {"ok":True}


@router.post("/{period}/close")
def close(period:str,user=Depends(require_hr),conn=Depends(get_db_dependency)):
    p=s.lock_period(conn,period)
    if p["closed_at"]:
        return {"ok":True}
    if str(_company_now(conn)[0].date()) < s.month_bounds(period)[1]:
        raise HTTPException(409,"Kỳ công chưa kết thúc")
    if not p["deadline"]:
        raise HTTPException(409,"Cần gửi xác nhận trước")
    staff=s.staff(conn,period)
    for e in staff:
        s.publish(conn,period,e["employee_id"],user.user_id)
    rows=conn.execute("SELECT * FROM employee_sheets WHERE period=? ORDER BY employee_id",(period,)).fetchall()
    if not rows or any(r["state"]=="reported" for r in rows):
        raise HTTPException(409,"Cần trả lời các phản hồi trước khi chốt kỳ")
    today=str(_company_now(conn)[0].date())
    if any(r["state"]!="confirmed" for r in rows) and today<=p["deadline"]:
        conn.commit()
        raise HTTPException(409,"Chờ nhân viên xác nhận hoặc đến sau hạn")
    frozen=[dict(snapshot=json.loads(r["snapshot"]),state=r["state"],revision=r["revision"],
                 confirmed_at=r["confirmed_at"]) for r in rows]
    conn.execute("UPDATE sheet_periods SET closed_at=?,closed_by=?,frozen=? WHERE period=?",
                 (s.now(),user.user_id,json.dumps(frozen,ensure_ascii=False),period))
    conn.commit()
    return {"ok":True}


@router.get("/{period}/export")
def export(period:str,user=Depends(require_hr),conn=Depends(get_db_dependency)):
    s.month_bounds(period)
    p=conn.execute("SELECT frozen FROM sheet_periods WHERE period=?",(period,)).fetchone()
    if not p or not p[0]:
        raise HTTPException(409,"Cần chốt kỳ trước khi xuất")
    book=Workbook()
    ws=book.active
    ws.title="Bảng công đã chốt"
    ws.append(["Mã NV","Họ tên","Ngày","Giờ vào","Giờ ra","Giờ công","Phút muộn","Phút về sớm","Trạng thái khi chốt","Phiên bản","Xác nhận lúc","Phân loại ngày công"])
    for item in json.loads(p[0]):
        snap=item["snapshot"]
        for d in snap["days"]:
            ws.append([snap["employee_id"],snap["full_name"],d["date"],d["check_in"],d["check_out"],d["hours"],d["late"],d["early"],
                       item["state"],item["revision"],item["confirmed_at"],"Nghỉ không phép" if d.get("unexcused") else None])
            for column in (1,2):
                ws.cell(row=ws._current_row,column=column).data_type='s'
    data=io.BytesIO()
    changes=book.create_sheet("Điều chỉnh sau chốt")
    changes.append(["Mã NV","Ngày công","Vào trước","Ra trước","Vào sau","Ra sau","Lý do","HR duyệt"])
    for change in conn.execute("""SELECT c.* FROM punch_changes c JOIN sheet_events e ON e.event_id=c.change_id
        WHERE c.work_date BETWEEN ? AND ? AND e.created>? AND e.action='applied' ORDER BY e.created""",
        (*s.month_bounds(period),conn.execute("SELECT closed_at FROM sheet_periods WHERE period=?",(period,)).fetchone()[0])).fetchall():
        changes.append([change[k] for k in ("employee_id","work_date","original_in","original_out","new_in","new_out","reason","approved_by")])
        for cell in changes[changes.max_row]:
            if cell.data_type=="f":
                cell.data_type="s"
    book.save(data)
    return Response(data.getvalue(),media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition":f'attachment; filename="bang-cong-{period}.xlsx"'})


class Window(BaseModel):
    start: str=Field(pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")
    end: str=Field(pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")


@router.post("/{period}/staff/{emp}/ot/{day}")
def record_window(period:str,emp:str,day:dt.date,body:Window,user=Depends(require_hr),conn=Depends(get_db_dependency)):
    p=s.lock_period(conn,period)
    if p["closed_at"] or str(day)[:7]!=period or body.start>=body.end:
        raise HTTPException(409,"Kiểm tra kỳ và khoảng OT")
    if not conn.execute("SELECT id FROM overtime_requests WHERE employee_id=? AND work_date=? AND status='approved'",(emp,str(day))).fetchone():
        raise HTTPException(409,"Chỉ nhập khung giờ từ đơn OT đã duyệt")
    conn.execute("""INSERT INTO ot_windows VALUES(?,?,?,?,?) ON CONFLICT(employee_id,work_date)
        DO UPDATE SET start_time=excluded.start_time,end_time=excluded.end_time,recorded_by=excluded.recorded_by""",
        (emp,str(day),body.start,body.end,user.user_id))
    s.event(conn,period,emp,0,user.user_id,"ot",f"{day}: {body.start}–{body.end}")
    scan_day(conn,str(day),_company_now(conn)[0])
    if s.sheet_row(conn,period,emp):
        s.publish(conn,period,emp,user.user_id)
    conn.commit()
    return {"ok":True}


@router.get("/{period}/flags")
def flags(period:str,user=Depends(require_hr),conn=Depends(get_db_dependency)):
    rows=conn.execute("""SELECT f.*,e.full_name FROM daily_attendance_flags f JOIN employees e USING(employee_id)
        WHERE f.work_date BETWEEN ? AND ?
          AND (f.code!='unexcused_absence' OR EXISTS (SELECT 1 FROM v_unexcused_absences u
               WHERE u.employee_id=f.employee_id AND u.work_date=f.work_date))
          AND (f.code!='missing' OR NOT EXISTS (SELECT 1 FROM v_unexcused_absences u
               WHERE u.employee_id=f.employee_id AND u.work_date=f.work_date))
        ORDER BY f.work_date DESC,f.employee_id""",s.month_bounds(period)).fetchall()
    return [dict(r) for r in rows]


class Review(BaseModel):
    note:str=Field(min_length=3,max_length=1000)


@router.post("/{period}/flags/{emp}/{day}/{code}")
def review(period:str,emp:str,day:dt.date,code:str,body:Review,user=Depends(require_hr),conn=Depends(get_db_dependency)):
    if str(day)[:7]!=period or len(body.note.strip())<3:
        raise HTTPException(422,"Kiểm tra ngày và kết luận")
    result=conn.execute("""UPDATE daily_attendance_flags SET reviewed_by=?,review_note=?
        WHERE employee_id=? AND work_date=? AND code=? AND reviewed_by IS NULL""",(user.user_id,body.note.strip(),emp,str(day),code))
    if not result.rowcount:
        raise HTTPException(409,"Cảnh báo đã được xử lý")
    conn.commit()
    return {"ok":True}
