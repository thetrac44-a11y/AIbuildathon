"""FastAPI application for the standalone webcam attendance demo."""

import hashlib
import sqlite3
import sys
from contextlib import asynccontextmanager
from datetime import date, datetime
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from attendance_service import AttendanceConflict, mark_attendance
from config import (
    DB_PATH, DUPLICATE_THRESHOLD, ENROLL_SAMPLES, ENROLL_CONSISTENCY, FRONTEND_DIR,
    KEY_PATH, LOCAL_TZ, MATCH_THRESHOLD, MODEL_NAME, PROVIDER,
    SCAN_COOLDOWN_SECONDS, SECOND_BEST_MARGIN,
)
from database import connect, get_cipher, init_db
from face_engine import FaceEngine, FaceInputError, decode_frame, require_one
from face_service import FaceConflict, RecognitionGrants, ScanCooldown, enroll_profile, match_face


class ImageRequest(BaseModel):
    image: str = Field(max_length=12_000_000)


class EmployeeRequest(BaseModel):
    employee_code: str = Field(min_length=1, max_length=32)
    full_name: str = Field(min_length=1, max_length=120)
    department: str = Field(min_length=1, max_length=100)
    position: str = Field(min_length=1, max_length=100)


class EnrollRequest(BaseModel):
    employee_id: int = Field(gt=0)
    consent: bool
    frames: list[str] = Field(min_length=ENROLL_SAMPLES, max_length=ENROLL_SAMPLES)


class TokenRequest(BaseModel):
    recognition_token: str = Field(min_length=10, max_length=200)


class ActiveRequest(BaseModel):
    is_active: bool


def create_app(db_path: Path = DB_PATH, key_path: Path = KEY_PATH, engine: FaceEngine | None = None) -> FastAPI:
    face_engine = engine or FaceEngine()
    grants = RecognitionGrants()
    cooldown = ScanCooldown()

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        init_db(db_path)
        application.state.cipher = get_cipher(key_path)
        if engine is None:
            face_engine.load()
        yield

    app = FastAPI(title="InsightFace Webcam Demo", version="1.0.0", lifespan=lifespan, docs_url="/api/docs", redoc_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

    def get_conn():
        conn = connect(db_path)
        try:
            yield conn
        finally:
            conn.close()

    Db = Annotated[sqlite3.Connection, Depends(get_conn)]

    def require_model() -> None:
        if not face_engine.ready:
            raise HTTPException(503, "Model InsightFace chưa sẵn sàng. Kiểm tra thư mục models và cửa sổ máy chủ.")

    def timestamp() -> str:
        return datetime.now(LOCAL_TZ).isoformat(timespec="seconds")

    def log_scan(conn: sqlite3.Connection, result: str, message: str, employee_id: int | None = None, similarity: float | None = None) -> None:
        conn.execute(
            "INSERT INTO scan_logs(employee_id, scan_time, result, similarity, message) VALUES (?, ?, ?, ?, ?)",
            (employee_id, timestamp(), result, similarity, message),
        )
        conn.commit()

    @app.get("/api/health")
    def health(conn: Db):
        conn.execute("SELECT 1").fetchone()
        return {"ok": True, "database": "sqlite", "model_ready": face_engine.ready}

    @app.get("/api/face/status")
    def face_status():
        return {
            "ready": face_engine.ready,
            "model": MODEL_NAME,
            "provider": PROVIDER,
            "enroll_samples": ENROLL_SAMPLES,
            "match_threshold": MATCH_THRESHOLD,
            "second_best_margin": SECOND_BEST_MARGIN,
            "error": face_engine.error if not face_engine.ready else None,
        }

    @app.post("/api/face/preview")
    def preview(payload: ImageRequest):
        require_model()
        try:
            image = decode_frame(payload.image)
            faces = face_engine.observe(image)
        except FaceInputError as exc:
            raise HTTPException(400, str(exc)) from exc
        if len(faces) == 0:
            guidance = "Không thấy khuôn mặt. Hãy nhìn thẳng camera."
        elif len(faces) > 1:
            guidance = "Có nhiều khuôn mặt; chỉ để một người trước camera."
        else:
            guidance = faces[0].quality_message
        return {"faces": [face.public() for face in faces], "guidance": guidance, "width": image.shape[1], "height": image.shape[0]}

    @app.post("/api/employees", status_code=201)
    def create_employee(payload: EmployeeRequest, conn: Db):
        values = {
            "employee_code": payload.employee_code.strip().upper(),
            "full_name": payload.full_name.strip(),
            "department": payload.department.strip(),
            "position": payload.position.strip(),
        }
        if not all(values.values()):
            raise HTTPException(400, "Các trường thông tin nhân viên không được để trống.")
        if any(char.isspace() for char in values["employee_code"]):
            raise HTTPException(400, "Mã nhân viên không được có khoảng trắng.")
        try:
            cursor = conn.execute(
                "INSERT INTO employees(employee_code, full_name, department, position, created_at) VALUES (?, ?, ?, ?, ?)",
                (*values.values(), timestamp()),
            )
            conn.commit()
        except sqlite3.IntegrityError as exc:
            raise HTTPException(409, "Mã nhân viên đã tồn tại.") from exc
        return {"id": cursor.lastrowid, **values, "is_active": True, "has_face": False}

    @app.get("/api/employees")
    def list_employees(conn: Db):
        rows = conn.execute(
            """SELECT e.id, e.employee_code, e.full_name, e.department, e.position, e.is_active,
                      e.created_at, fp.sample_count, fp.created_at AS face_registered_at
               FROM employees e LEFT JOIN face_profiles fp ON fp.employee_id = e.id
               ORDER BY e.id DESC LIMIT 500"""
        ).fetchall()
        return [{**dict(row), "is_active": bool(row["is_active"]), "has_face": row["sample_count"] is not None} for row in rows]

    @app.patch("/api/employees/{employee_id}")
    def set_employee_active(employee_id: int, payload: ActiveRequest, conn: Db):
        cursor = conn.execute("UPDATE employees SET is_active = ? WHERE id = ?", (int(payload.is_active), employee_id))
        conn.commit()
        if cursor.rowcount != 1:
            raise HTTPException(404, "Không tìm thấy nhân viên.")
        return {"employee_id": employee_id, "is_active": payload.is_active}

    @app.post("/api/face/enroll")
    def enroll(payload: EnrollRequest, request: Request, conn: Db):
        require_model()
        if not payload.consent:
            raise HTTPException(400, "Cần xác nhận đồng ý trước khi thu thập khuôn mặt.")
        if len({hashlib.sha256(frame.encode()).hexdigest() for frame in payload.frames}) != ENROLL_SAMPLES:
            raise HTTPException(400, "Các frame đăng ký phải là những lần chụp khác nhau.")
        try:
            observations = [require_one(face_engine.observe(decode_frame(frame))) for frame in payload.frames]
            return enroll_profile(conn, request.app.state.cipher, payload.employee_id, observations, payload.consent, timestamp())
        except FaceConflict as exc:
            raise HTTPException(409, str(exc)) from exc
        except (FaceInputError, ValueError) as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/api/face/recognize")
    def recognize(payload: ImageRequest, request: Request, conn: Db):
        require_model()
        client_key = request.client.host if request.client else "local"
        if not cooldown.allow(client_key, SCAN_COOLDOWN_SECONDS):
            raise HTTPException(429, "Quét quá nhanh; hãy đợi vài giây rồi thử lại.")
        try:
            face = require_one(face_engine.observe(decode_frame(payload.image)))
        except FaceInputError as exc:
            log_scan(conn, "rejected", str(exc))
            raise HTTPException(400, str(exc)) from exc
        matched = match_face(conn, request.app.state.cipher, face)
        if matched is None:
            log_scan(conn, "unknown", "Không nhận diện được nhân viên. Vui lòng thử lại.")
            return {"recognized": False, "message": "Không nhận diện được nhân viên. Vui lòng thử lại."}
        employee_id = matched.pop("employee_id")
        log_scan(conn, "matched", "Nhận diện thành công.", employee_id, matched["similarity"])
        return {"recognized": True, "employee": matched, "recognition_token": grants.issue(employee_id), "expires_in_seconds": 45}

    def attendance_action(action: str, payload: TokenRequest, conn: sqlite3.Connection):
        try:
            employee_id = grants.consume(payload.recognition_token)
            if conn.execute("SELECT 1 FROM face_profiles WHERE employee_id = ?", (employee_id,)).fetchone() is None:
                raise ValueError("Hồ sơ khuôn mặt đã bị xóa. Hãy đăng ký lại trước khi chấm công.")
            return mark_attendance(conn, employee_id, action)
        except AttendanceConflict as exc:
            raise HTTPException(409, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/api/attendance/check-in")
    def check_in(payload: TokenRequest, conn: Db):
        return attendance_action("check-in", payload, conn)

    @app.post("/api/attendance/check-out")
    def check_out(payload: TokenRequest, conn: Db):
        return attendance_action("check-out", payload, conn)

    @app.get("/api/attendance")
    def list_attendance(conn: Db, work_date: str | None = Query(None), employee_code: str | None = Query(None, max_length=32)):
        if work_date:
            try:
                date.fromisoformat(work_date)
            except ValueError as exc:
                raise HTTPException(400, "Ngày phải theo dạng YYYY-MM-DD.") from exc
        rows = conn.execute(
            """SELECT a.id, e.employee_code, e.full_name, e.department, a.work_date,
                      a.check_in, a.check_out, a.status, a.source
               FROM attendance a JOIN employees e ON e.id = a.employee_id
               WHERE (? IS NULL OR a.work_date = ?)
                 AND (? IS NULL OR e.employee_code = ?)
               ORDER BY a.check_in DESC LIMIT 500""",
            (work_date, work_date, employee_code.upper() if employee_code else None, employee_code.upper() if employee_code else None),
        ).fetchall()
        return [dict(row) for row in rows]

    @app.get("/api/scan-logs")
    def list_scan_logs(conn: Db):
        rows = conn.execute(
            """SELECT s.id, s.scan_time, s.result, s.similarity, s.message,
                      e.employee_code, e.full_name
               FROM scan_logs s LEFT JOIN employees e ON e.id = s.employee_id
               ORDER BY s.scan_time DESC, s.id DESC LIMIT 100"""
        ).fetchall()
        return [dict(row) for row in rows]

    @app.get("/api/dashboard")
    def dashboard(conn: Db):
        today = datetime.now(LOCAL_TZ).date().isoformat()
        employees = conn.execute("SELECT COUNT(*) FROM employees WHERE is_active = 1").fetchone()[0]
        check_ins = conn.execute("SELECT COUNT(*) FROM attendance WHERE work_date = ?", (today,)).fetchone()[0]
        check_outs = conn.execute("SELECT COUNT(*) FROM attendance WHERE work_date = ? AND check_out IS NOT NULL", (today,)).fetchone()[0]
        failures = conn.execute("SELECT COUNT(*) FROM scan_logs WHERE result IN ('unknown', 'rejected') AND substr(scan_time, 1, 10) = ?", (today,)).fetchone()[0]
        recent = conn.execute(
            """SELECT e.employee_code, e.full_name, a.work_date, a.check_in, a.check_out, a.status
               FROM attendance a JOIN employees e ON e.id = a.employee_id
               ORDER BY a.check_in DESC LIMIT 8"""
        ).fetchall()
        return {"today": today, "employees": employees, "check_ins": check_ins, "check_outs": check_outs, "failed_recognitions": failures, "recent": [dict(row) for row in recent]}

    @app.delete("/api/face/profiles/{employee_id}")
    def delete_profile(employee_id: int, conn: Db):
        cursor = conn.execute("DELETE FROM face_profiles WHERE employee_id = ?", (employee_id,))
        conn.commit()
        if cursor.rowcount != 1:
            raise HTTPException(404, "Không tìm thấy hồ sơ khuôn mặt.")
        return {"deleted": True, "employee_id": employee_id}

    @app.get("/")
    def index():
        return FileResponse(FRONTEND_DIR / "index.html")

    app.mount("/", StaticFiles(directory=FRONTEND_DIR), name="frontend")
    return app


app = create_app()


if __name__ == "__main__":
    import uvicorn

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    uvicorn.run(app, host="127.0.0.1", port=8766, log_level="info")

