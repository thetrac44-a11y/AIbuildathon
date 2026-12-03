"""HR Face Profile Management & Kiosk Auto Check-In / Check-Out Business Service.

Core guarantees:
- NEVER stores raw webcam images on disk or in the database.
- NEVER logs base64 image payloads or biometric embeddings.
- NEVER accepts `employee_id` from Kiosk frontend requests; identity is determined strictly by backend InsightFace matching.
- NEVER compares embeddings across different models / versions / dimensions.
- NEVER silently overwrites HR-adjusted, imported, or approved-leave attendance records.
- Uses server-side company timezone (`Asia/Ho_Chi_Minh`) and atomic DB transactions (`BEGIN IMMEDIATE` / `FOR UPDATE`).
"""

from __future__ import annotations

import copy
import datetime
import hashlib
import logging
import threading
import time
from typing import Any, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

import numpy as np
from fastapi import HTTPException, status

from app.core.config import settings
from app.core.face_crypto import FaceCryptoError, decrypt_embedding, encrypt_embedding
from app.core.security import AuthenticatedUser, begin_write_transaction, write_activity_log
from app.db.connection import DB_INTEGRITY_ERRORS, is_postgres_connection
from app.services.anomaly_service import evaluate_employee_anomalies_post_attendance
from app.services.attendance_evidence_service import (
    capture_and_store_attendance_evidence,
    load_evidence_runtime_policy,
    should_capture_attendance_evidence,
)
from app.services.face_service import (
    FaceEngineUnavailableError,
    FaceInputError,
    FaceObservation,
    LivenessResult,
    MatchCandidate,
    compare_embeddings,
    decode_image_frame,
    find_best_match,
    get_face_engine,
)
from app.services.kiosk_auth_service import AuthenticatedKioskDevice
from app.services.leave_service import parse_hhmm_to_minutes, get_employee_shift_policy

logger = logging.getLogger(__name__)

# Process-level short-lived anti-repeat cache (belt-and-suspenders on top of DB transaction guards)
_EMPLOYEE_COOLDOWN_LOCK = threading.Lock()
_EMPLOYEE_LAST_PUNCH: Dict[str, float] = {}

# Process-level bounded idempotency cache for retried /api/kiosk/scan requests
_IDEMPOTENCY_LOCK = threading.Lock()
_IDEMPOTENCY_TTL_SECONDS = 900.0
_IDEMPOTENCY_MAX_ENTRIES = 2000
_IDEMPOTENCY_CACHE: Dict[Tuple[str, str], Tuple[float, Dict[str, Any]]] = {}


def reset_kiosk_idempotency_cache() -> None:
    """Clear in-memory Kiosk scan idempotency cache (useful in unit tests)."""
    with _IDEMPOTENCY_LOCK:
        _IDEMPOTENCY_CACHE.clear()


def reset_kiosk_cooldowns() -> None:
    """Clear in-memory employee cooldown and idempotency maps (useful in unit tests)."""
    with _EMPLOYEE_COOLDOWN_LOCK:
        _EMPLOYEE_LAST_PUNCH.clear()
    reset_kiosk_idempotency_cache()


def _get_idempotent_response(device_id: str, request_id: Optional[str]) -> Optional[Dict[str, Any]]:
    if not request_id:
        return None
    key = (device_id, request_id)
    now_mono = time.monotonic()
    with _IDEMPOTENCY_LOCK:
        entry = _IDEMPOTENCY_CACHE.get(key)
        if not entry:
            return None
        stored_at, payload = entry
        if (now_mono - stored_at) > _IDEMPOTENCY_TTL_SECONDS:
            _IDEMPOTENCY_CACHE.pop(key, None)
            return None
        cloned = copy.deepcopy(payload)
        cloned["idempotent_replay"] = True
        return cloned


def _store_idempotent_response(device_id: str, request_id: Optional[str], payload: Dict[str, Any]) -> None:
    if not request_id:
        return
    now_mono = time.monotonic()
    with _IDEMPOTENCY_LOCK:
        if len(_IDEMPOTENCY_CACHE) >= _IDEMPOTENCY_MAX_ENTRIES:
            expired_keys = [
                k for k, (ts, _) in _IDEMPOTENCY_CACHE.items() if (now_mono - ts) > _IDEMPOTENCY_TTL_SECONDS
            ]
            for k in expired_keys:
                _IDEMPOTENCY_CACHE.pop(k, None)
            if len(_IDEMPOTENCY_CACHE) >= _IDEMPOTENCY_MAX_ENTRIES:
                oldest_key = min(_IDEMPOTENCY_CACHE.items(), key=lambda kv: kv[1][0])[0]
                _IDEMPOTENCY_CACHE.pop(oldest_key, None)
        _IDEMPOTENCY_CACHE[(device_id, request_id)] = (now_mono, copy.deepcopy(payload))


def _company_now(conn: Any, override_now: Optional[datetime.datetime] = None) -> Tuple[datetime.datetime, str]:
    """Return `(aware_company_datetime, timezone_name)` using `attendance_policies` or default `Asia/Ho_Chi_Minh`."""
    tz_name = settings.company_timezone or "Asia/Ho_Chi_Minh"
    try:
        pol = conn.execute(
            "SELECT timezone_name FROM attendance_policies WHERE is_active = ? ORDER BY (department_id IS NULL) DESC, policy_id ASC LIMIT 1",
            (True if is_postgres_connection(conn) else 1,),
        ).fetchone()
        if pol and pol["timezone_name"]:
            tz_name = str(pol["timezone_name"]).strip()
    except Exception:
        if is_postgres_connection(conn):
            conn.rollback()

    try:
        tz = ZoneInfo(tz_name)
    except Exception:
        # Safe fallback on Windows environments missing tzdata package for Asia/Ho_Chi_Minh (UTC+07)
        tz = datetime.timezone(datetime.timedelta(hours=7), "UTC+07")

    if override_now is not None:
        if override_now.tzinfo is None:
            return override_now.replace(tzinfo=tz), tz_name
        return override_now.astimezone(tz), tz_name
    return datetime.datetime.now(tz), tz_name


def _parse_hhmm(raw: str, default: Tuple[int, int]) -> datetime.time:
    try:
        parts = raw.strip().split(":")
        return datetime.time(int(parts[0]), int(parts[1]))
    except Exception:
        return datetime.time(default[0], default[1])


def load_kiosk_runtime_policy(conn: Any) -> Dict[str, Any]:
    """Load effective Face Recognition & Auto Check-in/Check-out policy from `system_settings` with safe env fallbacks."""
    raw_map: Dict[str, str] = {}
    try:
        rows = conn.execute(
            "SELECT setting_key, setting_value FROM system_settings WHERE category = 'kiosk'"
        ).fetchall()
        for r in rows:
            raw_map[str(r["setting_key"])] = str(r["setting_value"]).strip()
    except Exception:
        if is_postgres_connection(conn):
            conn.rollback()

    def _float(key: str, default: float) -> float:
        try:
            return float(raw_map.get(key, default))
        except Exception:
            return default

    def _int(key: str, default: int) -> int:
        try:
            return int(float(raw_map.get(key, default)))
        except Exception:
            return default

    def _bool(key: str, default: bool) -> bool:
        if key not in raw_map:
            return default
        return raw_map[key].lower() in ("true", "1", "yes", "on")

    return {
        "model_name": raw_map.get("kiosk.model_name") or settings.face_model_name,
        "similarity_threshold": _float("kiosk.similarity_threshold", settings.face_match_threshold),
        "second_best_margin": _float("kiosk.second_best_margin", settings.face_second_best_margin),
        "liveness_required": _bool("kiosk.liveness_required", False),
        "liveness_min_frames": max(3, int(settings.face_liveness_min_frames)),
        "liveness_max_frames": max(3, int(settings.face_liveness_max_frames)),
        "auto_punch_enabled": _bool("kiosk.auto_punch_enabled", settings.kiosk_auto_punch_enabled),
        "checkin_window_start": raw_map.get("kiosk.checkin_window_start") or settings.kiosk_checkin_window_start,
        "checkin_window_end": raw_map.get("kiosk.checkin_window_end") or settings.kiosk_checkin_window_end,
        "checkout_earliest_time": raw_map.get("kiosk.checkout_earliest_time") or settings.kiosk_checkout_earliest_time,
        "min_checkout_after_checkin_minutes": max(
            1,
            _int("kiosk.min_checkout_after_checkin_minutes", settings.kiosk_min_checkout_after_checkin_minutes),
        ),
        "scan_interval_ms": max(800, _int("kiosk.scan_interval_ms", settings.kiosk_scan_interval_ms)),
        "employee_cooldown_seconds": max(5, _int("kiosk.employee_cooldown_seconds", settings.kiosk_employee_cooldown_seconds)),
        "enroll_consistency_threshold": _float("kiosk.enroll_consistency_threshold", settings.face_enroll_consistency),
        "duplicate_profile_threshold": _float("kiosk.duplicate_profile_threshold", settings.face_duplicate_threshold),
    }


def _bool_db(conn: Any, val: bool) -> Any:
    return bool(val) if is_postgres_connection(conn) else (1 if val else 0)


def _compute_profile_ui_status(row: Dict[str, Any], engine_model: str, engine_version: str, engine_dim: int) -> str:
    if not row.get("enrolled_at"):
        return "not_enrolled"
    if not bool(row.get("face_is_active")) or not bool(row.get("consent_given")):
        return "disabled"
    if (
        row.get("model_name") != engine_model
        or row.get("model_version") != engine_version
        or int(row.get("embedding_dimension") or 0) != engine_dim
    ):
        return "needs_re_enrollment"
    return "enrolled"


# =============================================================================
# 1. HR FACE PROFILE MANAGEMENT
# =============================================================================

def list_face_profiles(
    conn: Any,
    department_id: Optional[str] = None,
    status_filter: Optional[str] = None,
    search: Optional[str] = None,
) -> Dict[str, Any]:
    """Return all employees along with their face enrollment metadata (NEVER exposes embeddings)."""
    engine = get_face_engine()
    rows = conn.execute(
        """
        SELECT
            e.employee_id,
            e.full_name,
            e.department_id,
            d.name AS department_name,
            e.position,
            e.role,
            e.employment_status,
            fp.model_provider,
            fp.model_name,
            fp.model_version,
            fp.embedding_dimension,
            fp.sample_count,
            fp.consent_given,
            fp.consent_at,
            fp.consent_version,
            fp.is_active AS face_is_active,
            fp.enrolled_at,
            fp.updated_at AS face_updated_at,
            fp.enrolled_by_user_id,
            enr_emp.full_name AS enrolled_by_name
        FROM employees e
        JOIN departments d ON d.department_id = e.department_id
        LEFT JOIN face_profiles fp ON fp.employee_id = e.employee_id
        LEFT JOIN users enr_u ON enr_u.user_id = fp.enrolled_by_user_id
        LEFT JOIN employees enr_emp ON enr_emp.employee_id = enr_u.employee_id
        ORDER BY e.employee_id ASC
        """
    ).fetchall()

    counts = {"total_employees": 0, "enrolled": 0, "not_enrolled": 0, "needs_re_enrollment": 0, "disabled": 0}
    items: List[Dict[str, Any]] = []
    q = (search or "").strip().lower()

    for r in rows:
        d = dict(r)
        ui_status = _compute_profile_ui_status(
            d, engine.model_name, engine.model_version, engine.embedding_dimension
        )
        counts["total_employees"] += 1
        counts[ui_status] = counts.get(ui_status, 0) + 1

        if department_id and department_id != "all" and d["department_id"] != department_id:
            continue
        if status_filter and status_filter != "all" and ui_status != status_filter:
            continue
        if q:
            haystack = f"{d['employee_id']} {d['full_name']} {d['department_name']} {d['position']}".lower()
            if q not in haystack:
                continue

        items.append(
            {
                "employee_id": d["employee_id"],
                "full_name": d["full_name"],
                "department_id": d["department_id"],
                "department_name": d["department_name"],
                "position": d["position"],
                "role": d["role"],
                "employment_status": d["employment_status"],
                "enrollment_status": ui_status,
                "model_provider": d["model_provider"],
                "model_name": d["model_name"],
                "model_version": d["model_version"],
                "embedding_dimension": d["embedding_dimension"],
                "sample_count": d["sample_count"],
                "consent_given": bool(d["consent_given"]) if d["consent_given"] is not None else False,
                "consent_at": str(d["consent_at"]) if d["consent_at"] else None,
                "consent_version": d["consent_version"],
                "is_active": bool(d["face_is_active"]) if d["face_is_active"] is not None else False,
                "enrolled_at": str(d["enrolled_at"]) if d["enrolled_at"] else None,
                "updated_at": str(d["face_updated_at"]) if d["face_updated_at"] else None,
                "enrolled_by_user_id": d["enrolled_by_user_id"],
                "enrolled_by_name": d["enrolled_by_name"],
            }
        )

    return {"summary": counts, "total": len(items), "items": items}


def preview_face_frame(image_data: str) -> Dict[str, Any]:
    """Run single-frame Face Detection + Quality guidance (reused by both HR enrollment & FaceFlow Kiosk bbox overlay)."""
    engine = get_face_engine()
    try:
        image = decode_image_frame(image_data)
        faces = engine.detect_faces(image)
    except FaceEngineUnavailableError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    except FaceInputError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    if len(faces) == 0:
        guidance = "Không thấy khuôn mặt. Hãy nhìn thẳng camera."
        ready_to_capture = False
    elif len(faces) > 1:
        guidance = "Có nhiều khuôn mặt; chỉ để một người trước camera."
        ready_to_capture = False
    else:
        guidance = faces[0].quality_message
        ready_to_capture = faces[0].quality_ok

    return {
        "face_count": len(faces),
        "ready_to_capture": ready_to_capture,
        "guidance": guidance,
        "faces": [f.public() for f in faces],
        "width": int(image.shape[1]),
        "height": int(image.shape[0]),
    }


def get_kiosk_device_today_summary(
    conn: Any,
    device: AuthenticatedKioskDevice,
    limit: int = 20,
) -> Dict[str, Any]:
    """Return today's read-only check-in/check-out & scan stats scoped STRICTLY to this Kiosk device from HR DB."""
    now_local, tz_name = _company_now(conn)
    today = now_local.date().isoformat()
    date_expr = "TO_CHAR(l.created_at, 'YYYY-MM-DD')" if is_postgres_connection(conn) else "SUBSTR(CAST(l.created_at AS TEXT), 1, 10)"

    counts_row = conn.execute(
        f"""
        SELECT
            SUM(CASE WHEN l.action = 'check_in' AND l.result = 'success' THEN 1 ELSE 0 END) AS check_ins,
            SUM(CASE WHEN l.action = 'check_out' AND l.result = 'success' THEN 1 ELSE 0 END) AS check_outs,
            SUM(CASE WHEN l.result IN ('unrecognized', 'ambiguous', 'input_rejected', 'blocked', 'liveness_failed') THEN 1 ELSE 0 END) AS failed_scans
        FROM face_scan_logs l
        WHERE l.kiosk_device_id = ? AND {date_expr} = ?
        """,
        (device.kiosk_device_id, today),
    ).fetchone()

    recent_rows = conn.execute(
        f"""
        SELECT
            l.id,
            l.employee_id,
            e.full_name,
            d.name AS department_name,
            l.action,
            l.result,
            l.similarity_score,
            l.liveness_status,
            l.liveness_score,
            l.failure_code,
            l.message,
            l.created_at,
            a.work_date,
            a.check_in,
            a.check_out,
            a.source
        FROM face_scan_logs l
        LEFT JOIN employees e ON e.employee_id = l.employee_id
        LEFT JOIN departments d ON d.department_id = e.department_id
        LEFT JOIN attendance a ON a.id = l.attendance_id
        WHERE l.kiosk_device_id = ? AND {date_expr} = ?
        ORDER BY l.id DESC
        LIMIT ?
        """,
        (device.kiosk_device_id, today, max(1, min(limit, 50))),
    ).fetchall()

    return {
        "today": today,
        "timezone": tz_name,
        "kiosk_device_id": device.kiosk_device_id,
        "device_name": device.device_name,
        "check_ins": int(counts_row["check_ins"] or 0) if counts_row else 0,
        "check_outs": int(counts_row["check_outs"] or 0) if counts_row else 0,
        "failed_scans": int(counts_row["failed_scans"] or 0) if counts_row else 0,
        "recent": [dict(r) for r in recent_rows],
    }


def enroll_face_profile(
    conn: Any,
    actor: AuthenticatedUser,
    employee_id: str,
    frames: List[str],
    consent_given: bool,
    consent_purpose: str,
    consent_version: str,
    notice_snapshot: str,
    evidence_reference: Optional[str] = None,
    re_enroll: bool = False,
) -> Dict[str, Any]:
    """Enroll or re-enroll an employee's encrypted 512-d InsightFace embedding with strict consent & quality gates."""
    emp_id = employee_id.strip().upper()
    if not consent_given:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Không thể đăng ký khuôn mặt khi chưa có xác nhận đồng ý (consent) hợp lệ của nhân viên.",
        )

    if len(frames) < settings.face_enroll_min_samples or len(frames) > settings.face_enroll_max_samples:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cần chụp từ {settings.face_enroll_min_samples} đến {settings.face_enroll_max_samples} ảnh mẫu đạt chất lượng.",
        )

    # Reject identical copy-pasted frames
    frame_hashes = {hashlib.sha256(f.encode("utf-8")).hexdigest() for f in frames}
    if len(frame_hashes) < len(frames):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Các ảnh mẫu đăng ký phải là các khung hình chụp khác nhau.",
        )

    engine = get_face_engine()
    observations: List[FaceObservation] = []
    try:
        for idx, frame_data in enumerate(frames, start=1):
            img = decode_image_frame(frame_data)
            obs = engine.extract_embedding(img)
            observations.append(obs)
    except FaceEngineUnavailableError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    except FaceInputError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Ảnh mẫu #{idx} không đạt yêu cầu: {exc}",
        ) from exc

    policy = load_kiosk_runtime_policy(conn)
    consistency_thresh = float(policy["enroll_consistency_threshold"])
    duplicate_thresh = float(policy["duplicate_profile_threshold"])

    # Verify all enrollment samples come from the same person
    vectors = [o.embedding for o in observations]
    min_pair_sim = 1.0
    for i in range(len(vectors)):
        for j in range(i + 1, len(vectors)):
            sim = compare_embeddings(vectors[i], vectors[j])
            min_pair_sim = min(min_pair_sim, sim)
            if sim < consistency_thresh:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Các ảnh mẫu không khớp cùng một khuôn mặt. Vui lòng chụp lại trong điều kiện ánh sáng ổn định.",
                )

    representative = np.mean(vectors, axis=0).astype(np.float32)
    rep_norm = float(np.linalg.norm(representative))
    if rep_norm <= 0.0:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Không tạo được vector khuôn mặt đại diện.")
    representative = representative / rep_norm

    try:
        ciphertext = encrypt_embedding(representative, expected_dim=engine.embedding_dimension)
    except FaceCryptoError as exc:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc)) from exc

    now_local, _ = _company_now(conn)
    now_str = now_local.strftime("%Y-%m-%d %H:%M:%S")
    pg = is_postgres_connection(conn)

    begin_write_transaction(conn)
    try:
        lock_suffix = " FOR UPDATE" if pg else ""
        emp = conn.execute(
            f"SELECT employee_id, full_name, department_id, employment_status FROM employees WHERE employee_id = ?{lock_suffix}",
            (emp_id,),
        ).fetchone()
        if not emp:
            conn.rollback()
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy nhân viên.")
        if emp["employment_status"] != "active":
            conn.rollback()
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Không thể đăng ký khuôn mặt cho nhân viên đã ngừng hoạt động.",
            )

        existing = conn.execute(
            "SELECT employee_id, model_name, model_version, is_active FROM face_profiles WHERE employee_id = ?",
            (emp_id,),
        ).fetchone()
        if existing and not re_enroll:
            # Allow seamless re-enrollment when existing profile is disabled or uses a legacy/mismatched model
            needs_reenroll = (
                not bool(existing["is_active"])
                or existing["model_name"] != engine.model_name
                or existing["model_version"] != engine.model_version
            )
            if not needs_reenroll:
                conn.rollback()
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Nhân viên đã có hồ sơ khuôn mặt đang hoạt động. Hãy chọn chức năng Đăng ký lại (re-enroll).",
                )

        # Duplicate person check against all OTHER active compatible profiles
        other_rows = conn.execute(
            """
            SELECT fp.employee_id, fp.embedding_ciphertext, fp.model_name, fp.model_version, fp.embedding_dimension
            FROM face_profiles fp
            JOIN employees e ON e.employee_id = fp.employee_id
            WHERE fp.employee_id <> ? AND fp.is_active = ? AND fp.consent_given = ? AND e.employment_status = 'active'
            """,
            (emp_id, _bool_db(conn, True), _bool_db(conn, True)),
        ).fetchall()
        for other in other_rows:
            if (
                other["model_name"] != engine.model_name
                or other["model_version"] != engine.model_version
                or int(other["embedding_dimension"]) != engine.embedding_dimension
            ):
                continue
            try:
                other_vec = decrypt_embedding(other["embedding_ciphertext"], expected_dim=engine.embedding_dimension)
            except FaceCryptoError:
                continue
            if compare_embeddings(representative, other_vec) >= duplicate_thresh:
                conn.rollback()
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Khuôn mặt này có độ tương đồng rất cao với một hồ sơ nhân viên khác. Vui lòng kiểm tra lại trước khi đăng ký.",
                )

        # Record explicit consent entry
        consent_cur = conn.execute(
            """
            INSERT INTO face_consent_records (
                employee_id, action, purpose, consent_version, notice_snapshot,
                recorded_by_user_id, recorded_at, evidence_reference
            ) VALUES (?, 'given', ?, ?, ?, ?, ?, ?)
            """,
            (
                emp_id,
                consent_purpose.strip(),
                consent_version.strip(),
                notice_snapshot.strip(),
                actor.user_id,
                now_str,
                (evidence_reference or "").strip() or None,
            ),
        )
        consent_id = consent_cur.lastrowid

        if existing:
            conn.execute(
                """
                UPDATE face_profiles
                SET embedding_ciphertext = ?,
                    model_provider = 'insightface',
                    model_name = ?,
                    model_version = ?,
                    model_checksum = ?,
                    embedding_dimension = ?,
                    preprocessing_version = 'v1',
                    threshold_version = 'v1',
                    consent_given = ?,
                    consent_at = ?,
                    consent_version = ?,
                    latest_consent_id = ?,
                    enrolled_by_user_id = ?,
                    sample_count = ?,
                    is_active = ?,
                    enrolled_at = ?,
                    updated_at = ?
                WHERE employee_id = ?
                """,
                (
                    ciphertext,
                    engine.model_name,
                    engine.model_version,
                    engine.model_checksum,
                    engine.embedding_dimension,
                    _bool_db(conn, True),
                    now_str,
                    consent_version.strip(),
                    consent_id,
                    actor.user_id,
                    len(vectors),
                    _bool_db(conn, True),
                    now_str,
                    now_str,
                    emp_id,
                ),
            )
        else:
            conn.execute(
                """
                INSERT INTO face_profiles (
                    employee_id, embedding_ciphertext, model_provider, model_name, model_version,
                    model_checksum, embedding_dimension, preprocessing_version, threshold_version,
                    consent_given, consent_at, consent_version, latest_consent_id,
                    enrolled_by_user_id, sample_count, is_active, enrolled_at, updated_at
                ) VALUES (?, ?, 'insightface', ?, ?, ?, ?, 'v1', 'v1', ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    emp_id,
                    ciphertext,
                    engine.model_name,
                    engine.model_version,
                    engine.model_checksum,
                    engine.embedding_dimension,
                    _bool_db(conn, True),
                    now_str,
                    consent_version.strip(),
                    consent_id,
                    actor.user_id,
                    len(vectors),
                    _bool_db(conn, True),
                    now_str,
                    now_str,
                ),
            )

        write_activity_log(
            conn,
            actor_user_id=actor.user_id,
            action="re_enroll_face_profile" if existing else "enroll_face_profile",
            entity_type="face_profile",
            entity_id=emp_id,
            after_obj={
                "employee_id": emp_id,
                "model_name": engine.model_name,
                "model_version": engine.model_version,
                "embedding_dimension": engine.embedding_dimension,
                "sample_count": len(vectors),
                "consent_id": consent_id,
                "consent_version": consent_version.strip(),
            },
        )
        conn.commit()
    except HTTPException:
        raise
    except Exception:
        conn.rollback()
        raise

    return {
        "status": "ok",
        "employee_id": emp_id,
        "full_name": emp["full_name"],
        "enrollment_status": "enrolled",
        "model_name": engine.model_name,
        "model_version": engine.model_version,
        "embedding_dimension": engine.embedding_dimension,
        "sample_count": len(vectors),
        "min_sample_consistency": round(min_pair_sim, 4),
        "consent_id": consent_id,
        "enrolled_at": now_str,
    }


def set_face_profile_status(
    conn: Any,
    actor: AuthenticatedUser,
    employee_id: str,
    is_active: bool,
    reason: Optional[str] = None,
) -> Dict[str, Any]:
    emp_id = employee_id.strip().upper()
    row = conn.execute(
        "SELECT employee_id, is_active, consent_given FROM face_profiles WHERE employee_id = ?",
        (emp_id,),
    ).fetchone()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy hồ sơ khuôn mặt của nhân viên.")
    if is_active and not bool(row["consent_given"]):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Không thể kích hoạt hồ sơ khi nhân viên đã rút lại đồng ý. Vui lòng đăng ký lại với consent mới.",
        )

    now_local, _ = _company_now(conn)
    now_str = now_local.strftime("%Y-%m-%d %H:%M:%S")
    conn.execute(
        "UPDATE face_profiles SET is_active = ?, updated_at = ? WHERE employee_id = ?",
        (_bool_db(conn, is_active), now_str, emp_id),
    )
    write_activity_log(
        conn,
        actor_user_id=actor.user_id,
        action="enable_face_profile" if is_active else "disable_face_profile",
        entity_type="face_profile",
        entity_id=emp_id,
        before_obj={"is_active": bool(row["is_active"])},
        after_obj={"is_active": is_active, "reason": (reason or "").strip() or None},
    )
    conn.commit()
    return {"status": "ok", "employee_id": emp_id, "is_active": is_active}


def delete_face_profile(
    conn: Any,
    actor: AuthenticatedUser,
    employee_id: str,
    reason: str,
) -> Dict[str, Any]:
    """Delete face profile ciphertext and persist an immutable consent withdrawal + audit entry."""
    emp_id = employee_id.strip().upper()
    row = conn.execute(
        "SELECT employee_id, model_name, model_version, sample_count FROM face_profiles WHERE employee_id = ?",
        (emp_id,),
    ).fetchone()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy hồ sơ khuôn mặt để xóa.")

    now_local, _ = _company_now(conn)
    now_str = now_local.strftime("%Y-%m-%d %H:%M:%S")
    clean_reason = reason.strip() or "Xóa hồ sơ khuôn mặt theo yêu cầu / chính sách bảo mật"

    begin_write_transaction(conn)
    try:
        conn.execute(
            """
            INSERT INTO face_consent_records (
                employee_id, action, purpose, consent_version, notice_snapshot,
                recorded_by_user_id, recorded_at, withdrawal_reason
            ) VALUES (?, 'withdrawn', 'Thu hồi dữ liệu sinh trắc học khuôn mặt', 'v1.0',
                      'Hồ sơ khuôn mặt và vector mã hóa đã được xóa theo yêu cầu/chính sách bảo mật.',
                      ?, ?, ?)
            """,
            (emp_id, actor.user_id, now_str, clean_reason),
        )
        conn.execute("DELETE FROM face_profiles WHERE employee_id = ?", (emp_id,))
        write_activity_log(
            conn,
            actor_user_id=actor.user_id,
            action="delete_face_profile",
            entity_type="face_profile",
            entity_id=emp_id,
            before_obj={"model_name": row["model_name"], "model_version": row["model_version"]},
            after_obj={"deleted": True, "reason": clean_reason},
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise

    return {"status": "ok", "deleted": True, "employee_id": emp_id}


def list_face_scan_logs(
    conn: Any,
    device_id: Optional[str] = None,
    result_filter: Optional[str] = None,
    action_filter: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    search: Optional[str] = None,
    page: int = 1,
    page_size: int = 30,
) -> Dict[str, Any]:
    clauses: List[str] = ["1=1"]
    params: List[Any] = []
    if device_id and device_id != "all":
        clauses.append("l.kiosk_device_id = ?")
        params.append(device_id.strip().upper())
    if result_filter and result_filter != "all":
        clauses.append("l.result = ?")
        params.append(result_filter.strip())
    if action_filter and action_filter != "all":
        clauses.append("l.action = ?")
        params.append(action_filter.strip())
    if date_from:
        clauses.append("SUBSTR(CAST(l.created_at AS TEXT), 1, 10) >= ?" if not is_postgres_connection(conn) else "TO_CHAR(l.created_at, 'YYYY-MM-DD') >= ?")
        params.append(date_from)
    if date_to:
        clauses.append("SUBSTR(CAST(l.created_at AS TEXT), 1, 10) <= ?" if not is_postgres_connection(conn) else "TO_CHAR(l.created_at, 'YYYY-MM-DD') <= ?")
        params.append(date_to)
    if search and search.strip():
        like = f"%{search.strip()}%"
        clauses.append("(l.employee_id LIKE ? OR e.full_name LIKE ? OR l.kiosk_device_id LIKE ? OR l.message LIKE ?)")
        params.extend([like, like, like, like])

    where_sql = " AND ".join(clauses)
    total = int(
        conn.execute(
            f"""
            SELECT COUNT(*)
            FROM face_scan_logs l
            LEFT JOIN employees e ON e.employee_id = l.employee_id
            WHERE {where_sql}
            """,
            params,
        ).fetchone()[0]
    )
    offset = (page - 1) * page_size
    rows = conn.execute(
        f"""
        SELECT
            l.id,
            l.kiosk_device_id,
            kd.device_name,
            kd.location_name,
            l.employee_id,
            e.full_name,
            d.name AS department_name,
            l.attendance_id,
            l.similarity_score,
            l.second_best_score,
            l.liveness_status,
            l.liveness_score,
            l.model_name,
            l.model_version,
            l.action,
            l.result,
            l.failure_code,
            l.message,
            l.created_at
        FROM face_scan_logs l
        LEFT JOIN kiosk_devices kd ON kd.kiosk_device_id = l.kiosk_device_id
        LEFT JOIN employees e ON e.employee_id = l.employee_id
        LEFT JOIN departments d ON d.department_id = e.department_id
        WHERE {where_sql}
        ORDER BY l.id DESC
        LIMIT ? OFFSET ?
        """,
        [*params, page_size, offset],
    ).fetchall()

    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": max(1, (total + page_size - 1) // page_size),
        "items": [dict(r) for r in rows],
    }


# =============================================================================
# 2. KIOSK AUTO RECOGNITION & CHECK-IN / CHECK-OUT ENGINE
# =============================================================================

def _insert_scan_log(
    conn: Any,
    *,
    kiosk_device_id: str,
    employee_id: Optional[str],
    attendance_id: Optional[int],
    similarity_score: Optional[float],
    second_best_score: Optional[float],
    liveness_status: str,
    liveness_score: Optional[float],
    model_name: str,
    model_version: str,
    action: str,
    result: str,
    failure_code: Optional[str],
    message: str,
) -> None:
    conn.execute(
        """
        INSERT INTO face_scan_logs (
            kiosk_user_id, kiosk_device_id, employee_id, attendance_id,
            similarity_score, second_best_score, liveness_status, liveness_score,
            model_name, model_version, action, result, failure_code, message
        ) VALUES (NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            kiosk_device_id,
            employee_id,
            attendance_id,
            similarity_score,
            second_best_score,
            liveness_status,
            liveness_score,
            model_name,
            model_version,
            action,
            result,
            failure_code,
            message,
        ),
    )


def _load_active_candidates(conn: Any, engine_model: str, engine_version: str, engine_dim: int) -> List[MatchCandidate]:
    rows = conn.execute(
        """
        SELECT
            fp.employee_id,
            fp.embedding_ciphertext,
            fp.model_name,
            fp.model_version,
            fp.embedding_dimension,
            e.full_name,
            e.department_id,
            d.name AS department_name,
            e.position
        FROM face_profiles fp
        JOIN employees e ON e.employee_id = fp.employee_id
        JOIN departments d ON d.department_id = e.department_id
        LEFT JOIN users u ON u.employee_id = e.employee_id
        WHERE fp.is_active = ?
          AND fp.consent_given = ?
          AND e.employment_status = 'active'
          AND (u.user_id IS NULL OR u.is_active = 1)
        """,
        (_bool_db(conn, True), _bool_db(conn, True)),
    ).fetchall()

    candidates: List[MatchCandidate] = []
    for r in rows:
        # Strict model compatibility: ignore legacy / SFace / wrong-version profiles
        if (
            r["model_name"] != engine_model
            or r["model_version"] != engine_version
            or int(r["embedding_dimension"] or 0) != engine_dim
        ):
            continue
        try:
            vec = decrypt_embedding(r["embedding_ciphertext"], expected_dim=engine_dim)
        except FaceCryptoError:
            logger.warning("Skipping face profile for %s due to decryption failure.", r["employee_id"])
            continue
        candidates.append(
            MatchCandidate(
                employee_id=r["employee_id"],
                full_name=r["full_name"],
                department_id=r["department_id"],
                department_name=r["department_name"],
                position=r["position"],
                embedding=vec,
                model_name=r["model_name"],
                model_version=r["model_version"],
                embedding_dimension=int(r["embedding_dimension"]),
            )
        )
    return candidates


def _check_employee_cooldown(employee_id: str, cooldown_seconds: int) -> Optional[int]:
    now_mono = time.monotonic()
    with _EMPLOYEE_COOLDOWN_LOCK:
        prev = _EMPLOYEE_LAST_PUNCH.get(employee_id)
        if prev is not None and (now_mono - prev) < cooldown_seconds:
            return max(1, int(cooldown_seconds - (now_mono - prev)))
    return None


def _record_employee_cooldown(employee_id: str) -> None:
    with _EMPLOYEE_COOLDOWN_LOCK:
        _EMPLOYEE_LAST_PUNCH[employee_id] = time.monotonic()


def process_kiosk_scan(
    conn: Any,
    device: AuthenticatedKioskDevice,
    image_data: str,
    liveness_frames: Optional[List[str]] = None,
    now_override: Optional[datetime.datetime] = None,
    request_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Process Kiosk webcam frame(s):
    Idempotency check -> Face Detection & Embedding -> Multi-Frame Liveness -> Identity Match
    -> Durable Attendance Persistence (Transaction 1)
    -> Isolated R1–R8 Anomaly Evaluation & Warning Creation (Transaction 2)
    -> Return Attendance Success + Warning Information.

    R1–R8 and holiday/weekend/window checks MUST NEVER block or roll back attendance persistence.
    """
    clean_request_id = (request_id or "").strip() or None
    cached_replay = _get_idempotent_response(device.kiosk_device_id, clean_request_id)
    if cached_replay is not None:
        logger.info(
            "kiosk_scan idempotent replay: device=%s request_id=%s action=%s",
            device.kiosk_device_id,
            clean_request_id,
            cached_replay.get("action"),
        )
        return cached_replay

    t_start = time.perf_counter()
    engine = get_face_engine()
    policy = load_kiosk_runtime_policy(conn)
    now_local, tz_name = _company_now(conn, override_now=now_override)
    server_time_str = now_local.strftime("%Y-%m-%d %H:%M:%S")
    work_date = now_local.date().isoformat()
    liveness_info: Dict[str, Any] = LivenessResult(
        implemented=engine.liveness.implemented,
        status="not_checked",
        score=None,
        failure_code=None,
        pad_model_loaded=engine.liveness.pad_model_loaded,
        note=engine.liveness.assurance_note(),
    ).to_dict()

    def _finish_non_punch(
        *,
        ui_status: str,
        recognized: bool,
        result: str,
        failure_code: str,
        message: str,
        employee_obj: Optional[Dict[str, Any]] = None,
        similarity_score: Optional[float] = None,
        second_best_score: Optional[float] = None,
        cooldown: int = 0,
    ) -> Dict[str, Any]:
        try:
            _insert_scan_log(
                conn,
                kiosk_device_id=device.kiosk_device_id,
                employee_id=employee_obj["employee_id"] if employee_obj else None,
                attendance_id=None,
                similarity_score=similarity_score,
                second_best_score=second_best_score,
                liveness_status=liveness_info["status"],
                liveness_score=liveness_info["score"],
                model_name=engine.model_name,
                model_version=engine.model_version,
                action="none",
                result=result,
                failure_code=failure_code,
                message=message,
            )
            conn.commit()
        except Exception:
            conn.rollback()
            logger.exception("Failed persisting face_scan_logs entry during non-punch scan finish")
        elapsed_ms = round((time.perf_counter() - t_start) * 1000.0, 1)
        logger.info(
            "kiosk_scan done: device=%s frames=%d ui_status=%s result=%s failure=%s liveness=%s(%s) emp=%s sim=%s elapsed_ms=%.1f",
            device.kiosk_device_id,
            len(liveness_frames) if liveness_frames else 1,
            ui_status,
            result,
            failure_code,
            liveness_info.get("status"),
            liveness_info.get("score"),
            employee_obj["employee_id"] if employee_obj else None,
            similarity_score,
            elapsed_ms,
        )
        return {
            "status": ui_status,
            "recognized": recognized,
            "action": "none",
            "result": result,
            "failure_code": failure_code,
            "message": message,
            "employee": employee_obj,
            "attendance": None,
            "similarity_score": similarity_score,
            "liveness": liveness_info,
            "cooldown_seconds": cooldown,
            "server_time": server_time_str,
            "timezone": tz_name,
            "review_status": "none",
            "needs_hr_review": False,
            "work_classification": None,
            "warnings": [],
            "warning_rule_codes": [],
            "has_warnings": False,
            "warning_evaluation_status": "skipped",
            "idempotent_replay": False,
            "request_id": clean_request_id,
        }

    # Step 1: Decode primary image & run InsightFace detection + 512-d embedding extraction
    primary_hash = hashlib.sha256(image_data.encode("utf-8")).hexdigest() if isinstance(image_data, str) else ""
    try:
        image = decode_image_frame(image_data)
        obs = engine.extract_embedding(image)
    except FaceEngineUnavailableError as exc:
        return _finish_non_punch(
            ui_status="engine_unavailable",
            recognized=False,
            result="error",
            failure_code="model_not_ready",
            message=str(exc),
        )
    except FaceInputError as exc:
        if exc.code == "face_not_found":
            ui_st = "face_not_found"
        elif exc.code == "multiple_faces":
            ui_st = "multiple_faces"
        else:
            ui_st = "recognition_failed"
        return _finish_non_punch(
            ui_status=ui_st,
            recognized=False,
            result="input_rejected",
            failure_code=exc.code,
            message=str(exc),
        )

    # Step 2: Mandatory Multi-Frame Liveness Gate BEFORE Face Recognition & Attendance
    # Runs whenever `kiosk.liveness_required` is enabled OR caller supplied `liveness_frames`.
    should_check_liveness = bool(policy["liveness_required"]) or (liveness_frames is not None)
    if should_check_liveness:
        try:
            if not engine.liveness.implemented:
                liveness_res = engine.liveness.evaluate(image, obs)
                liveness_info = liveness_res.to_dict()
                if policy["liveness_required"]:
                    return _finish_non_punch(
                        ui_status="liveness_error",
                        recognized=False,
                        result="error",
                        failure_code=liveness_res.failure_code or "liveness_landmarks_unavailable",
                        message="Không thể thực hiện xác minh. Vui lòng liên hệ quản trị viên.",
                    )
            elif not liveness_frames:
                liveness_res = engine.liveness.evaluate(
                    image,
                    obs,
                    sequence_images=None,
                    sequence_observations=None,
                )
                liveness_info = liveness_res.to_dict()
                if policy["liveness_required"]:
                    return _finish_non_punch(
                        ui_status="liveness_failed",
                        recognized=False,
                        result="liveness_failed",
                        failure_code=liveness_res.failure_code or "liveness_frames_required",
                        message="Không thể xác minh người thật. Vui lòng nhìn trực tiếp vào camera và thử lại.",
                    )
            else:
                min_frames = int(policy["liveness_min_frames"])
                max_frames = int(policy["liveness_max_frames"])
                seq_hashes = [hashlib.sha256(f.encode("utf-8")).hexdigest() for f in liveness_frames]

                if len(liveness_frames) < min_frames:
                    liveness_res = LivenessResult(
                        implemented=True,
                        status="input_rejected",
                        score=0.0,
                        failure_code="liveness_frames_required",
                        pad_model_loaded=engine.liveness.pad_model_loaded,
                        note=f"Số khung hình xác minh không đủ (yêu cầu tối thiểu {min_frames} frame hợp lệ).",
                    )
                elif len(liveness_frames) > max_frames:
                    liveness_res = LivenessResult(
                        implemented=True,
                        status="input_rejected",
                        score=0.0,
                        failure_code="liveness_too_many_frames",
                        pad_model_loaded=engine.liveness.pad_model_loaded,
                        note=f"Vượt quá số khung hình xác minh tối đa ({max_frames} frame).",
                    )
                elif len(set(seq_hashes)) < len(seq_hashes):
                    liveness_res = LivenessResult(
                        implemented=True,
                        status="input_rejected",
                        score=0.0,
                        failure_code="duplicate_liveness_frames",
                        pad_model_loaded=engine.liveness.pad_model_loaded,
                        note="Phát hiện khung hình bị gửi trùng lặp trong chuỗi xác minh người thật.",
                    )
                else:
                    seq_imgs: List[np.ndarray] = []
                    seq_obs: List[FaceObservation] = []
                    reused_primary = False
                    for frame_str, frame_hash in zip(liveness_frames, seq_hashes):
                        if frame_hash == primary_hash and not reused_primary:
                            seq_imgs.append(image)
                            seq_obs.append(obs)
                            reused_primary = True
                        else:
                            f_img = decode_image_frame(frame_str)
                            f_obs = engine.extract_embedding(f_img)
                            seq_imgs.append(f_img)
                            seq_obs.append(f_obs)

                    liveness_res = engine.liveness.evaluate(
                        image,
                        obs,
                        sequence_images=seq_imgs,
                        sequence_observations=seq_obs,
                        frame_hashes=seq_hashes,
                    )

                liveness_info = liveness_res.to_dict()
                if policy["liveness_required"]:
                    if liveness_res.status == "error" or not liveness_res.implemented:
                        return _finish_non_punch(
                            ui_status="liveness_error",
                            recognized=False,
                            result="error",
                            failure_code=liveness_res.failure_code or "liveness_service_error",
                            message="Không thể thực hiện xác minh. Vui lòng liên hệ quản trị viên.",
                        )
                    if liveness_res.status != "live":
                        return _finish_non_punch(
                            ui_status="liveness_failed",
                            recognized=False,
                            result="liveness_failed",
                            failure_code=liveness_res.failure_code or "liveness_failed",
                            message=liveness_res.note
                            or "Không thể xác minh người thật. Vui lòng nhìn trực tiếp vào camera và thử lại.",
                        )
        except FaceEngineUnavailableError as exc:
            return _finish_non_punch(
                ui_status="engine_unavailable",
                recognized=False,
                result="error",
                failure_code="model_not_ready",
                message=str(exc),
            )
        except FaceInputError as frame_exc:
            liveness_info = LivenessResult(
                implemented=engine.liveness.implemented,
                status="input_rejected",
                score=0.0,
                failure_code=f"liveness_{frame_exc.code}",
                pad_model_loaded=engine.liveness.pad_model_loaded,
                note=str(frame_exc),
            ).to_dict()
            if policy["liveness_required"]:
                if frame_exc.code == "face_not_found":
                    ui_st = "face_not_found"
                elif frame_exc.code == "multiple_faces":
                    ui_st = "multiple_faces"
                else:
                    ui_st = "liveness_failed"
                return _finish_non_punch(
                    ui_status=ui_st,
                    recognized=False,
                    result="input_rejected",
                    failure_code=f"liveness_{frame_exc.code}",
                    message=str(frame_exc),
                )
        except Exception:
            logger.exception("Unexpected error during multi-frame liveness verification")
            liveness_info = LivenessResult(
                implemented=engine.liveness.implemented,
                status="error",
                score=None,
                failure_code="liveness_service_error",
                pad_model_loaded=engine.liveness.pad_model_loaded,
                note="Không thể thực hiện xác minh. Vui lòng liên hệ quản trị viên.",
            ).to_dict()
            if policy["liveness_required"]:
                return _finish_non_punch(
                    ui_status="liveness_error",
                    recognized=False,
                    result="error",
                    failure_code="liveness_service_error",
                    message="Không thể thực hiện xác minh. Vui lòng liên hệ quản trị viên.",
                )

    # Step 3: Match against active compatible InsightFace profiles
    candidates = _load_active_candidates(
        conn, engine.model_name, engine.model_version, engine.embedding_dimension
    )
    match = find_best_match(
        obs.embedding,
        candidates,
        threshold=float(policy["similarity_threshold"]),
        margin=float(policy["second_best_margin"]),
        expected_model_name=engine.model_name,
        expected_model_version=engine.model_version,
    )

    if not match.matched or not match.employee_id:
        res_code = "ambiguous" if match.status == "ambiguous" else "unrecognized"
        return _finish_non_punch(
            ui_status="recognition_failed",
            recognized=False,
            result=res_code,
            failure_code=match.status,
            message=match.message,
            similarity_score=match.best_score,
            second_best_score=match.second_best_score,
        )

    matched_emp = {
        "employee_id": match.employee_id,
        "full_name": match.full_name,
        "department_id": match.department_id,
        "department_name": match.department_name,
        "position": match.position,
    }

    # Step 4: Check auto-punch policy toggle
    if not policy["auto_punch_enabled"]:
        return _finish_non_punch(
            ui_status="attendance_blocked",
            recognized=True,
            result="blocked",
            failure_code="auto_punch_disabled",
            message="Chế độ tự động chấm công đang tạm tắt trong cấu hình chính sách Kiosk.",
            employee_obj=matched_emp,
            similarity_score=match.best_score,
            second_best_score=match.second_best_score,
        )

    # Step 5: Anti-repeat cooldown (skip when explicit test override timestamp is supplied)
    if now_override is None:
        rem_cd = _check_employee_cooldown(match.employee_id, int(policy["employee_cooldown_seconds"]))
        if rem_cd is not None:
            return _finish_non_punch(
                ui_status="attendance_already_completed",
                recognized=True,
                result="duplicate",
                failure_code="employee_cooldown",
                message=f"Bạn vừa chấm công xong. Vui lòng đợi {rem_cd} giây nếu cần thao tác lại.",
                employee_obj=matched_emp,
                similarity_score=match.best_score,
                second_best_score=match.second_best_score,
                cooldown=rem_cd,
            )

    # Step 6: Atomic Attendance Decision & Persistence inside DB Transaction
    pg = is_postgres_connection(conn)
    checkin_start = _parse_hhmm(policy["checkin_window_start"], (6, 0))
    checkin_end = _parse_hhmm(policy["checkin_window_end"], (13, 0))
    shift_end = get_employee_shift_policy(conn, match.employee_id, work_date)["work_end"]
    checkout_earliest = _parse_hhmm(shift_end, (17, 30))
    min_checkout_mins = int(policy["min_checkout_after_checkin_minutes"])
    now_time = now_local.time()

    begin_write_transaction(conn)
    try:
        # PostgreSQL forbids bare `FOR UPDATE` on the nullable side of a LEFT JOIN -> lock `OF e` explicitly!
        emp_lock_suffix = " FOR UPDATE OF e" if pg else ""
        lock_suffix = " FOR UPDATE" if pg else ""
        emp_row = conn.execute(
            f"""
            SELECT e.employee_id, e.full_name, e.employment_status,
                   COALESCE(u.is_active, 1) AS user_is_active
            FROM employees e
            LEFT JOIN users u ON u.employee_id = e.employee_id
            WHERE e.employee_id = ?{emp_lock_suffix}
            """,
            (match.employee_id,),
        ).fetchone()

        if not emp_row or emp_row["employment_status"] != "active" or int(emp_row["user_is_active"]) != 1:
            msg = "Tài khoản hoặc hồ sơ nhân viên đã bị vô hiệu hóa; không thể ghi nhận chấm công."
            _insert_scan_log(
                conn,
                kiosk_device_id=device.kiosk_device_id,
                employee_id=match.employee_id,
                attendance_id=None,
                similarity_score=match.best_score,
                second_best_score=match.second_best_score,
                liveness_status=liveness_info["status"],
                liveness_score=liveness_info["score"],
                model_name=engine.model_name,
                model_version=engine.model_version,
                action="none",
                result="blocked",
                failure_code="employee_inactive",
                message=msg,
            )
            conn.commit()
            return {
                "status": "attendance_blocked",
                "recognized": True,
                "action": "none",
                "result": "blocked",
                "failure_code": "employee_inactive",
                "message": msg,
                "employee": matched_emp,
                "attendance": None,
                "similarity_score": match.best_score,
                "liveness": liveness_info,
                "cooldown_seconds": 0,
                "server_time": server_time_str,
                "timezone": tz_name,
                "review_status": "none",
                "needs_hr_review": False,
                "work_classification": None,
                "warnings": [],
                "warning_rule_codes": [],
                "has_warnings": False,
                "warning_evaluation_status": "skipped",
                "idempotent_replay": False,
                "request_id": clean_request_id,
            }

        # Non-blocking contextual classification (NEVER rejects attendance on holidays, weekends, or leaves!)
        # Fetch ALL approved leaves on work_date so full_day vs hourly leaves are handled accurately.
        try:
            approved_leave_rows = conn.execute(
                """
                SELECT request_id, leave_type, COALESCE(leave_unit, 'full_day') AS leave_unit,
                       start_time, end_time, leave_hours
                FROM leave_requests
                WHERE employee_id = ? AND status = 'approved'
                  AND from_date <= ? AND to_date >= ?
                ORDER BY request_id ASC
                """,
                (match.employee_id, work_date, work_date),
            ).fetchall()
        except Exception:
            if is_postgres_connection(conn):
                conn.rollback()
            approved_leave_rows = conn.execute(
                """
                SELECT request_id, leave_type, 'full_day' AS leave_unit,
                       NULL AS start_time, NULL AS end_time, NULL AS leave_hours
                FROM leave_requests
                WHERE employee_id = ? AND status = 'approved'
                  AND from_date <= ? AND to_date >= ?
                ORDER BY request_id ASC
                """,
                (match.employee_id, work_date, work_date),
            ).fetchall()

        full_day_leave_row = None
        hourly_leave_rows: List[Dict[str, Any]] = []
        for lr in approved_leave_rows:
            lr_unit = str(lr["leave_unit"] or "full_day")
            if lr_unit == "hourly" and lr["start_time"] and lr["end_time"]:
                hourly_leave_rows.append(
                    {
                        "request_id": int(lr["request_id"]),
                        "leave_type": str(lr["leave_type"]),
                        "start_time": str(lr["start_time"])[:5],
                        "end_time": str(lr["end_time"])[:5],
                        "leave_hours": float(lr["leave_hours"] or 0.0),
                    }
                )
            elif full_day_leave_row is None:
                full_day_leave_row = lr

        now_hhmm = now_local.strftime("%H:%M")
        now_minutes = now_time.hour * 60 + now_time.minute
        active_hourly_conflict = None
        for hlr in hourly_leave_rows:
            # Strictly inside approved hourly leave window -> non-blocking warning for HR review.
            # Boundary punches (e.g. checking in at 10:30 after 08:30-10:30 leave, or checking out at 14:00 before 14:00-17:30 leave)
            # are valid normal attendance events and must NOT trigger a conflict warning.
            if hlr["start_time"] < now_hhmm < hlr["end_time"]:
                active_hourly_conflict = hlr
                break

        def _is_checkin_covered_by_hourly_leave() -> bool:
            for hlr in hourly_leave_rows:
                s_min = parse_hhmm_to_minutes(hlr["start_time"])
                e_min = parse_hhmm_to_minutes(hlr["end_time"])
                if s_min <= 8 * 60 + 30:
                    eff_start = 13 * 60 if (12 * 60 <= e_min < 13 * 60) else e_min
                    if now_minutes <= eff_start + 30:
                        return True
            return False

        def _is_checkout_covered_by_hourly_leave() -> bool:
            checkout_earliest_min = checkout_earliest.hour * 60 + checkout_earliest.minute
            for hlr in hourly_leave_rows:
                s_min = parse_hhmm_to_minutes(hlr["start_time"])
                e_min = parse_hhmm_to_minutes(hlr["end_time"])
                eff_leave_start = 12 * 60 if s_min == 13 * 60 else s_min
                if e_min >= min(checkout_earliest_min, 17 * 60) and now_minutes >= eff_leave_start - 5:
                    return True
            return False

        holiday_row = conn.execute("SELECT name FROM holidays WHERE holiday_date = ?", (work_date,)).fetchone()
        is_weekend = now_local.weekday() >= 5
        ot_row = None
        if holiday_row or is_weekend:
            ot_row = conn.execute(
                "SELECT id FROM overtime_requests WHERE employee_id = ? AND work_date = ? AND status = 'approved' LIMIT 1",
                (match.employee_id, work_date),
            ).fetchone()

        contextual_warnings: List[Dict[str, Any]] = []
        unscheduled_offday = False
        holiday_name = str(holiday_row["name"]) if holiday_row else None

        if holiday_row:
            if ot_row:
                work_classification = "holiday_approved_schedule"
            else:
                work_classification = "holiday_unscheduled"
                unscheduled_offday = True
        elif is_weekend:
            if ot_row:
                work_classification = "weekend_approved_schedule"
            else:
                work_classification = "weekend_unscheduled"
                unscheduled_offday = True
        elif full_day_leave_row:
            work_classification = "on_approved_leave_punch"
        elif active_hourly_conflict:
            work_classification = "on_approved_hourly_leave_punch"
        else:
            work_classification = "regular_workday"

        if full_day_leave_row:
            contextual_warnings.append(
                {
                    "anomaly_id": None,
                    "rule_code": "ON_APPROVED_LEAVE_CONFLICT",
                    "anomaly_type": "approved_leave_punch",
                    "severity": "medium",
                    "title": "Chấm công trong ngày có đơn nghỉ phép đã duyệt",
                    "message": (
                        "Cảnh báo: Nhân viên đang có đơn nghỉ phép nguyên ngày đã được duyệt. "
                        "Bản ghi chấm công thực tế đã được lưu và đang chờ HR/Manager xem xét."
                    ),
                    "review_status": "pending_review",
                    "needs_hr_review": True,
                    "source": "attendance_event",
                }
            )
        elif active_hourly_conflict:
            contextual_warnings.append(
                {
                    "anomaly_id": None,
                    "rule_code": "ON_APPROVED_HOURLY_LEAVE_CONFLICT",
                    "anomaly_type": "approved_hourly_leave_punch",
                    "severity": "low",
                    "title": "Chấm công trong khoảng giờ nghỉ phép đã duyệt",
                    "message": (
                        f"Cảnh báo: Thời điểm chấm công ({now_hhmm}) nằm trong khung giờ nghỉ phép đã duyệt "
                        f"({active_hourly_conflict['start_time']}–{active_hourly_conflict['end_time']}). "
                        "Bản ghi chấm công thực tế đã được lưu và đang chờ HR/Manager xem xét."
                    ),
                    "review_status": "pending_review",
                    "needs_hr_review": True,
                    "source": "attendance_event",
                }
            )

        att_row = conn.execute(
            f"SELECT id, work_date, check_in, check_out, status, source FROM attendance WHERE employee_id = ? AND work_date = ?{lock_suffix}",
            (match.employee_id, work_date),
        ).fetchone()

        persisted_action: Optional[str] = None
        persisted_att_id: Optional[int] = None
        persisted_check_in: Optional[str] = None
        persisted_check_out: Optional[str] = None
        persisted_source: str = "face_kiosk"
        now_naive = now_local.replace(tzinfo=None)

        # CASE A: No attendance row yet -> Persist CHECK-IN (NEVER block on time window / weekend / holiday!)
        if att_row is None:
            try:
                cur = conn.execute(
                    """
                    INSERT INTO attendance (employee_id, work_date, check_in, check_out, status, source)
                    VALUES (?, ?, ?, NULL, 'present', 'face_kiosk')
                    """,
                    (match.employee_id, work_date, server_time_str),
                )
            except DB_INTEGRITY_ERRORS:
                # Concurrent retry race hit UNIQUE(employee_id, work_date) -> return existing record safely
                conn.rollback()
                existing_after_race = conn.execute(
                    "SELECT id, work_date, check_in, check_out, status, source FROM attendance WHERE employee_id = ? AND work_date = ?",
                    (match.employee_id, work_date),
                ).fetchone()
                ci_race = str(existing_after_race["check_in"])[:19] if existing_after_race and existing_after_race["check_in"] else server_time_str
                msg = f"Bạn đã chấm công vào trước đó lúc {ci_race[11:19]}."
                return {
                    "status": "attendance_already_completed",
                    "recognized": True,
                    "action": "none",
                    "result": "duplicate",
                    "failure_code": "duplicate_checkin",
                    "message": msg,
                    "employee": matched_emp,
                    "attendance": dict(existing_after_race) if existing_after_race else None,
                    "similarity_score": match.best_score,
                    "liveness": liveness_info,
                    "cooldown_seconds": int(policy["employee_cooldown_seconds"]),
                    "server_time": server_time_str,
                    "timezone": tz_name,
                    "review_status": "none",
                    "needs_hr_review": False,
                    "work_classification": work_classification,
                    "warnings": [],
                    "warning_rule_codes": [],
                    "has_warnings": False,
                    "warning_evaluation_status": "skipped",
                    "idempotent_replay": False,
                    "request_id": clean_request_id,
                }

            att_id_raw = cur.lastrowid
            if att_id_raw is None:
                ref_row = conn.execute(
                    "SELECT id FROM attendance WHERE employee_id = ? AND work_date = ?",
                    (match.employee_id, work_date),
                ).fetchone()
                persisted_att_id = int(ref_row["id"]) if ref_row else None
            else:
                persisted_att_id = int(att_id_raw)

            persisted_action = "check_in"
            persisted_check_in = server_time_str
            persisted_check_out = None
            persisted_source = "face_kiosk"

            if not (checkin_start <= now_time <= checkin_end) and not _is_checkin_covered_by_hourly_leave():
                contextual_warnings.append(
                    {
                        "anomaly_id": None,
                        "rule_code": "OUTSIDE_CHECKIN_WINDOW",
                        "anomaly_type": "outside_checkin_window",
                        "severity": "low",
                        "title": "Chấm công vào ngoài khung giờ tiêu chuẩn",
                        "message": (
                            f"Cảnh báo: Chấm công vào lúc {now_local.strftime('%H:%M')} nằm ngoài khung giờ tiêu chuẩn "
                            f"({policy['checkin_window_start']}–{policy['checkin_window_end']}). "
                            "Bản ghi đã được lưu và đang chờ HR/Manager xem xét."
                        ),
                        "review_status": "pending_review",
                        "needs_hr_review": True,
                        "source": "attendance_event",
                    }
                )

        # CASE B: Existing row has neither check_in nor check_out (e.g. holiday/weekend/on_leave placeholder) -> Persist CHECK-IN!
        elif not att_row["check_in"] and not att_row["check_out"]:
            conn.execute(
                """
                UPDATE attendance
                SET check_in = ?, status = 'present', source = 'face_kiosk'
                WHERE id = ?
                """,
                (server_time_str, int(att_row["id"])),
            )
            persisted_att_id = int(att_row["id"])
            persisted_action = "check_in"
            persisted_check_in = server_time_str
            persisted_check_out = None
            persisted_source = "face_kiosk"

            if not (checkin_start <= now_time <= checkin_end) and not _is_checkin_covered_by_hourly_leave():
                contextual_warnings.append(
                    {
                        "anomaly_id": None,
                        "rule_code": "OUTSIDE_CHECKIN_WINDOW",
                        "anomaly_type": "outside_checkin_window",
                        "severity": "low",
                        "title": "Chấm công vào ngoài khung giờ tiêu chuẩn",
                        "message": (
                            f"Cảnh báo: Chấm công vào lúc {now_local.strftime('%H:%M')} nằm ngoài khung giờ tiêu chuẩn "
                            f"({policy['checkin_window_start']}–{policy['checkin_window_end']}). "
                            "Bản ghi đã được lưu và đang chờ HR/Manager xem xét."
                        ),
                        "review_status": "pending_review",
                        "needs_hr_review": True,
                        "source": "attendance_event",
                    }
                )

        # CASE C: Both check_in and check_out already recorded -> anti-duplicate protection
        elif att_row["check_in"] and att_row["check_out"]:
            existing_status = str(att_row["status"])
            existing_source = str(att_row["source"])
            msg = f"Bạn đã hoàn thành cả Check-in ({str(att_row['check_in'])[11:19]}) và Check-out ({str(att_row['check_out'])[11:19]}) hôm nay."
            _insert_scan_log(
                conn,
                kiosk_device_id=device.kiosk_device_id,
                employee_id=match.employee_id,
                attendance_id=int(att_row["id"]),
                similarity_score=match.best_score,
                second_best_score=match.second_best_score,
                liveness_status=liveness_info["status"],
                liveness_score=liveness_info["score"],
                model_name=engine.model_name,
                model_version=engine.model_version,
                action="none",
                result="duplicate",
                failure_code="already_completed",
                message=msg,
            )
            conn.commit()
            return {
                "status": "attendance_already_completed",
                "recognized": True,
                "action": "none",
                "result": "duplicate",
                "failure_code": "already_completed",
                "message": msg,
                "employee": matched_emp,
                "attendance": {
                    "id": int(att_row["id"]),
                    "work_date": work_date,
                    "check_in": str(att_row["check_in"]),
                    "check_out": str(att_row["check_out"]),
                    "status": existing_status,
                    "source": existing_source,
                    "work_classification": work_classification,
                    "review_status": "none",
                },
                "similarity_score": match.best_score,
                "liveness": liveness_info,
                "cooldown_seconds": int(policy["employee_cooldown_seconds"]),
                "server_time": server_time_str,
                "timezone": tz_name,
                "review_status": "none",
                "needs_hr_review": False,
                "work_classification": work_classification,
                "warnings": [],
                "warning_rule_codes": [],
                "has_warnings": False,
                "warning_evaluation_status": "skipped",
                "idempotent_replay": False,
                "request_id": clean_request_id,
            }

        # CASE D: Existing row has check_out but missing check_in (R2 edge case) -> persist safely without blocking
        elif not att_row["check_in"] and att_row["check_out"]:
            co_str = str(att_row["check_out"])[:19]
            co_naive = datetime.datetime.strptime(co_str, "%Y-%m-%d %H:%M:%S")
            if now_naive <= co_naive:
                conn.execute(
                    "UPDATE attendance SET check_in = ?, status = 'present' WHERE id = ?",
                    (server_time_str, int(att_row["id"])),
                )
                persisted_check_in = server_time_str
                persisted_check_out = co_str
                persisted_action = "check_in"
            else:
                # Preserve DB constraint check_out >= check_in while recording the later scan
                conn.execute(
                    "UPDATE attendance SET check_in = ?, check_out = ?, status = 'present' WHERE id = ?",
                    (co_str, server_time_str, int(att_row["id"])),
                )
                persisted_check_in = co_str
                persisted_check_out = server_time_str
                persisted_action = "check_out"
            persisted_att_id = int(att_row["id"])
            persisted_source = str(att_row["source"])
            contextual_warnings.append(
                {
                    "anomaly_id": None,
                    "rule_code": "MISSING_CHECKIN_RECONCILE",
                    "anomaly_type": "missing_punch",
                    "severity": "medium",
                    "title": "Bản ghi trước đó thiếu giờ Check-in",
                    "message": (
                        "Cảnh báo: Bản ghi ngày hôm nay trước đó thiếu giờ Check-in. "
                        "Hệ thống đã lưu lượt chấm công thực tế và chuyển HR/Manager đối soát."
                    ),
                    "review_status": "pending_review",
                    "needs_hr_review": True,
                    "source": "attendance_event",
                }
            )

        # CASE E: check_in exists, check_out is NULL -> Anti-bounce duplicate guard, then Persist CHECK-OUT!
        else:
            existing_status = str(att_row["status"])
            existing_source = str(att_row["source"])
            ci_str = str(att_row["check_in"])[:19]
            ci_naive = datetime.datetime.strptime(ci_str, "%Y-%m-%d %H:%M:%S")
            elapsed_minutes = (now_naive - ci_naive).total_seconds() / 60.0

            if elapsed_minutes < min_checkout_mins:
                msg = f"Bạn đã chấm công vào trước đó lúc {ci_str[11:19]}."
                _insert_scan_log(
                    conn,
                    kiosk_device_id=device.kiosk_device_id,
                    employee_id=match.employee_id,
                    attendance_id=int(att_row["id"]),
                    similarity_score=match.best_score,
                    second_best_score=match.second_best_score,
                    liveness_status=liveness_info["status"],
                    liveness_score=liveness_info["score"],
                    model_name=engine.model_name,
                    model_version=engine.model_version,
                    action="none",
                    result="duplicate",
                    failure_code="duplicate_checkin",
                    message=msg,
                )
                conn.commit()
                return {
                    "status": "attendance_already_completed",
                    "recognized": True,
                    "action": "none",
                    "result": "duplicate",
                    "failure_code": "duplicate_checkin",
                    "message": msg,
                    "employee": matched_emp,
                    "attendance": {
                        "id": int(att_row["id"]),
                        "work_date": work_date,
                        "check_in": ci_str,
                        "check_out": None,
                        "status": existing_status,
                        "source": existing_source,
                        "work_classification": work_classification,
                        "review_status": "none",
                    },
                    "similarity_score": match.best_score,
                    "liveness": liveness_info,
                    "cooldown_seconds": int(policy["employee_cooldown_seconds"]),
                    "server_time": server_time_str,
                    "timezone": tz_name,
                    "review_status": "none",
                    "needs_hr_review": False,
                    "work_classification": work_classification,
                    "warnings": [],
                    "warning_rule_codes": [],
                    "has_warnings": False,
                    "warning_evaluation_status": "skipped",
                    "idempotent_replay": False,
                    "request_id": clean_request_id,
                }

            # Persist CHECK-OUT (NEVER block on early checkout, low hours R3, weekend R7, etc.!)
            upd = conn.execute(
                "UPDATE attendance SET check_out = ?, status = 'present' WHERE id = ? AND check_out IS NULL",
                (server_time_str, int(att_row["id"])),
            )
            if upd.rowcount != 1:
                # Concurrent checkout already succeeded -> return existing record cleanly instead of duplicating
                conn.rollback()
                fresh = conn.execute(
                    "SELECT id, work_date, check_in, check_out, status, source FROM attendance WHERE id = ?",
                    (int(att_row["id"]),),
                ).fetchone()
                msg = "Bạn đã hoàn thành chấm công ra trước đó."
                return {
                    "status": "attendance_already_completed",
                    "recognized": True,
                    "action": "none",
                    "result": "duplicate",
                    "failure_code": "already_completed",
                    "message": msg,
                    "employee": matched_emp,
                    "attendance": dict(fresh) if fresh else None,
                    "similarity_score": match.best_score,
                    "liveness": liveness_info,
                    "cooldown_seconds": int(policy["employee_cooldown_seconds"]),
                    "server_time": server_time_str,
                    "timezone": tz_name,
                    "review_status": "none",
                    "needs_hr_review": False,
                    "work_classification": work_classification,
                    "warnings": [],
                    "warning_rule_codes": [],
                    "has_warnings": False,
                    "warning_evaluation_status": "skipped",
                    "idempotent_replay": False,
                    "request_id": clean_request_id,
                }

            persisted_att_id = int(att_row["id"])
            persisted_action = "check_out"
            persisted_check_in = ci_str
            persisted_check_out = server_time_str
            persisted_source = existing_source

            if now_time < checkout_earliest and not _is_checkout_covered_by_hourly_leave():
                contextual_warnings.append(
                    {
                        "anomaly_id": None,
                        "rule_code": "EARLY_CHECKOUT",
                        "anomaly_type": "early_checkout",
                        "severity": "low",
                        "title": "Chấm công ra trước mốc giờ tiêu chuẩn",
                        "message": (
                            f"Cảnh báo: Chấm công ra lúc {now_local.strftime('%H:%M')} sớm hơn mốc tiêu chuẩn "
                            f"({shift_end}). "
                            "Bản ghi đã được lưu và đang chờ HR/Manager xem xét."
                        ),
                        "review_status": "pending_review",
                        "needs_hr_review": True,
                        "source": "attendance_event",
                    }
                )

        # Persist scan log & DURABLY COMMIT Transaction 1 BEFORE running any R1–R8 anomaly evaluation!
        if persisted_action == "check_in":
            msg = f"Chấm công vào (CHECK-IN) thành công lúc {now_local.strftime('%H:%M:%S')}."
        else:
            msg = f"Chấm công ra (CHECK-OUT) thành công lúc {now_local.strftime('%H:%M:%S')}."

        _insert_scan_log(
            conn,
            kiosk_device_id=device.kiosk_device_id,
            employee_id=match.employee_id,
            attendance_id=persisted_att_id,
            similarity_score=match.best_score,
            second_best_score=match.second_best_score,
            liveness_status=liveness_info["status"],
            liveness_score=liveness_info["score"],
            model_name=engine.model_name,
            model_version=engine.model_version,
            action=persisted_action,
            result="success",
            failure_code=None,
            message=msg,
        )
        conn.commit()
    except HTTPException:
        raise
    except Exception:
        conn.rollback()
        logger.exception(
            "Unexpected error during attendance persistence in process_kiosk_scan (device=%s, employee=%s)",
            device.kiosk_device_id,
            match.employee_id,
        )
        return _finish_non_punch(
            ui_status="system_error",
            recognized=True,
            result="error",
            failure_code="attendance_processing_error",
            message="Lỗi xử lý hệ thống khi ghi nhận chấm công. Vui lòng thử lại hoặc liên hệ quản trị viên.",
            employee_obj=matched_emp,
            similarity_score=match.best_score,
            second_best_score=match.second_best_score,
        )

    # Attendance is now DURABLY COMMITTED. Record cooldown before post-processing.
    if now_override is None:
        _record_employee_cooldown(match.employee_id)

    # =========================================================================
    # Step 7 (ISOLATED TRANSACTION 2): Evaluate R1–R8 & Create Warnings/Anomalies
    # Fault-isolated: ANY exception here MUST NEVER roll back or lose attendance!
    # =========================================================================
    if full_day_leave_row or active_hourly_conflict:
        try:
            from app.services.daily_review import flag
            flag(conn, match.employee_id, work_date, "leave", "Có lượt chấm trong thời gian nghỉ đã duyệt")
            conn.commit()
        except Exception:
            conn.rollback()
            logger.exception("Không gửi được cảnh báo nghỉ phép; sẽ kiểm tra lại theo ngày.")
    rule_warnings: List[Dict[str, Any]] = []
    warning_eval_status = "ok"
    try:
        rule_warnings = evaluate_employee_anomalies_post_attendance(
            conn,
            employee_id=match.employee_id,
            department_id=match.department_id,
            period=work_date[:7],
            work_date=work_date,
        )
    except Exception:
        warning_eval_status = "failed"
        try:
            conn.rollback()
        except Exception:
            pass
        logger.exception(
            "Post-attendance R1–R8 evaluation failed (attendance_id=%s ALREADY COMMITTED and preserved!)",
            persisted_att_id,
        )

    # Merge R1–R8 warnings with contextual attendance event warnings (deduplicate R7 cleanly)
    merged_warnings: List[Dict[str, Any]] = list(rule_warnings)
    seen_codes = {str(w.get("rule_code")) for w in merged_warnings}

    if unscheduled_offday:
        offday_label = f"ngày nghỉ lễ ({holiday_name})" if holiday_name else "ngày cuối tuần (Chủ Nhật/Thứ Bảy)"
        if "R7" not in seen_codes:
            merged_warnings.append(
                {
                    "anomaly_id": None,
                    "rule_code": "R7",
                    "anomaly_type": "weekend_punch",
                    "severity": "low",
                    "title": "Chấm công ngày nghỉ/lễ chưa có lịch phân công",
                    "message": (
                        f"Phát hiện bất thường R7 – Chấm công vào {offday_label} khi chưa có lịch phân công "
                        "hoặc đơn làm thêm được duyệt. Bản ghi đã được lưu và đang chờ HR/Manager xem xét."
                    ),
                    "review_status": "pending_review",
                    "needs_hr_review": True,
                    "source": "attendance_event",
                }
            )
            seen_codes.add("R7")

    for cw in contextual_warnings:
        code = str(cw.get("rule_code"))
        if code not in seen_codes:
            merged_warnings.append(cw)
            seen_codes.add(code)

    warning_rule_codes: List[str] = []
    for w in merged_warnings:
        code = str(w.get("rule_code") or "").strip()
        if code and code not in warning_rule_codes:
            warning_rule_codes.append(code)

    has_warnings = len(merged_warnings) > 0
    needs_hr_review = unscheduled_offday or any(bool(w.get("needs_hr_review")) for w in merged_warnings)
    effective_review_status = "pending_review" if needs_hr_review else "none"

    # =========================================================================
    # Step 7B (ISOLATED TRANSACTION 3): Conditional Attendance Evidence Capture
    # Stores image ONLY for valid committed attendance when required by policy
    # (default: special cases like R1–R8 alerts, unscheduled/rest-day punches).
    # Fault-isolated: image storage failure NEVER rolls back or loses attendance!
    # =========================================================================
    evidence_summary: Dict[str, Any] = {
        "captured": False,
        "evidence_id": None,
        "upload_status": "not_required",
        "trigger_reason": None,
    }
    try:
        ev_policy = load_evidence_runtime_policy(conn)
        should_cap, trigger_reason = should_capture_attendance_evidence(
            ev_policy,
            warning_rule_codes=warning_rule_codes,
            work_classification=work_classification,
            needs_hr_review=needs_hr_review,
        )
        if should_cap and persisted_att_id is not None and persisted_action in ("check_in", "check_out"):
            ev_res = capture_and_store_attendance_evidence(
                conn,
                attendance_id=persisted_att_id,
                employee_id=match.employee_id,
                event_type=persisted_action,
                image_data=image_data,
                trigger_reason=trigger_reason,
                evidence_type="face_snapshot",
                captured_at=now_local,
            )
            evidence_summary = {
                "captured": bool(ev_res.get("captured")),
                "evidence_id": ev_res.get("evidence_id"),
                "upload_status": ev_res.get("upload_status"),
                "trigger_reason": ev_res.get("trigger_reason"),
            }
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        logger.exception(
            "Attendance evidence capture failed unexpectedly (attendance_id=%s ALREADY COMMITTED and preserved!)",
            persisted_att_id,
        )
        evidence_summary = {
            "captured": False,
            "evidence_id": None,
            "upload_status": "failed",
            "trigger_reason": "capture_exception",
        }

    # Link newly detected/refreshed anomaly_review_states to this attendance_id if absent
    if persisted_att_id is not None and rule_warnings:
        try:
            linked_any = False
            for rw in rule_warnings:
                aid = rw.get("anomaly_id")
                if aid is None:
                    continue
                exists_st = conn.execute(
                    "SELECT anomaly_id, attendance_id FROM anomaly_review_states WHERE anomaly_id = ?",
                    (int(aid),),
                ).fetchone()
                if exists_st is None:
                    conn.execute(
                        """
                        INSERT INTO anomaly_review_states (anomaly_id, attendance_id, workflow_status)
                        VALUES (?, ?, 'PENDING_REVIEW')
                        """,
                        (int(aid), persisted_att_id),
                    )
                    linked_any = True
                elif exists_st["attendance_id"] is None:
                    conn.execute(
                        "UPDATE anomaly_review_states SET attendance_id = ? WHERE anomaly_id = ?",
                        (persisted_att_id, int(aid)),
                    )
                    linked_any = True
            if linked_any:
                conn.commit()
        except Exception:
            try:
                conn.rollback()
            except Exception:
                pass
            logger.exception("Failed linking anomaly_review_states for attendance_id=%s", persisted_att_id)

    logger.info(
        "kiosk_scan success: device=%s action=%s emp=%s sim=%.4f liveness=%s(%s) class=%s review=%s warnings=%s eval=%s ev=%s elapsed_ms=%.1f",
        device.kiosk_device_id,
        persisted_action,
        match.employee_id,
        match.best_score or 0.0,
        liveness_info.get("status"),
        liveness_info.get("score"),
        work_classification,
        effective_review_status,
        warning_rule_codes,
        warning_eval_status,
        evidence_summary.get("upload_status"),
        (time.perf_counter() - t_start) * 1000.0,
    )

    response_payload: Dict[str, Any] = {
        "status": "recognition_success",
        "recognized": True,
        "action": persisted_action,
        "result": "success",
        "failure_code": None,
        "message": msg,
        "employee": matched_emp,
        "attendance": {
            "id": persisted_att_id,
            "work_date": work_date,
            "check_in": persisted_check_in,
            "check_out": persisted_check_out,
            "status": "present",
            "source": persisted_source,
            "work_classification": work_classification,
            "review_status": effective_review_status,
        },
        "evidence": evidence_summary,
        "similarity_score": match.best_score,
        "liveness": liveness_info,
        "cooldown_seconds": int(policy["employee_cooldown_seconds"]),
        "server_time": server_time_str,
        "timezone": tz_name,
        "review_status": effective_review_status,
        "needs_hr_review": needs_hr_review,
        "work_classification": work_classification,
        "warnings": merged_warnings,
        "warning_rule_codes": warning_rule_codes,
        "has_warnings": has_warnings,
        "warning_evaluation_status": warning_eval_status,
        "idempotent_replay": False,
        "request_id": clean_request_id,
    }
    _store_idempotent_response(device.kiosk_device_id, clean_request_id, response_payload)
    return response_payload
