"""Dedicated API Router for Face Recognition (HR Portal) and Separate Face Attendance Kiosk.

Strict boundary separation:
- `/api/kiosk/activate`, `/api/kiosk/status`, `/api/kiosk/scan`, `/api/kiosk/session/refresh`,
  `/api/kiosk/session/logout`:
  Device-authenticated ONLY via HttpOnly Kiosk cookies (NEVER accepts HR JWT, NEVER grants HR access).
- `/api/face/*`:
  HR-authenticated via JWT + `face.manage` permission (Face Profiles, Webcam Enrollment, Scan History).
- `/api/kiosk/devices*`:
  Maintained in `system_admin.py` under `kiosk.manage` permission (no duplicate routes, 100% RBAC compat).
"""

from __future__ import annotations

import sqlite3
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status

from app.core.security import (
    AuthenticatedUser,
    get_db_dependency,
    require_permissions,
)
from app.schemas.face import (
    FaceEnrollRequest,
    FacePreviewRequest,
    FaceProfileDeleteRequest,
    FaceProfileStatusUpdateRequest,
    KioskActivateRequest,
    KioskScanRequest,
)
from app.services.face_attendance_service import (
    delete_face_profile,
    enroll_face_profile,
    get_kiosk_device_today_summary,
    list_face_profiles,
    list_face_scan_logs,
    load_kiosk_runtime_policy,
    preview_face_frame,
    process_kiosk_scan,
    set_face_profile_status,
)
from app.services.face_service import get_face_engine_status
from app.services.kiosk_auth_service import (
    KIOSK_ACCESS_COOKIE,
    KIOSK_REFRESH_COOKIE,
    AuthenticatedKioskDevice,
    activate_kiosk_device,
    clear_kiosk_session_cookies,
    get_current_kiosk_device,
    is_device_online,
    logout_kiosk_session,
    refresh_kiosk_session,
    set_kiosk_session_cookies,
)

router = APIRouter(prefix="/api", tags=["face-recognition-kiosk"])


# =============================================================================
# 1. KIOSK DEVICE ENDPOINTS (DEVICE COOKIE AUTH ONLY — ZERO HR JWT)
# =============================================================================

@router.post("/kiosk/activate")
def activate_kiosk_endpoint(
    payload: KioskActivateRequest,
    request: Request,
    response: Response,
    conn: sqlite3.Connection = Depends(get_db_dependency),
) -> Dict[str, Any]:
    """Activate a standalone Kiosk browser using Device ID + one-time pairing code."""
    client_ip = request.client.host if request.client else None
    user_agent = request.headers.get("user-agent")
    device, access_token, refresh_token = activate_kiosk_device(
        conn=conn,
        device_id=payload.kiosk_device_id,
        pairing_code=payload.pairing_code,
        client_ip=client_ip,
        user_agent=user_agent,
    )
    set_kiosk_session_cookies(response, access_token, refresh_token)
    policy = load_kiosk_runtime_policy(conn)
    return {
        "status": "activated",
        "device": device.model_dump(),
        "engine": get_face_engine_status(),
        "kiosk_config": {
            "scan_interval_ms": policy["scan_interval_ms"],
            "employee_cooldown_seconds": policy["employee_cooldown_seconds"],
            "auto_punch_enabled": policy["auto_punch_enabled"],
            "checkin_window_start": policy["checkin_window_start"],
            "checkin_window_end": policy["checkin_window_end"],
            "checkout_earliest_time": policy["checkout_earliest_time"],
            "similarity_threshold": policy["similarity_threshold"],
            "second_best_margin": policy["second_best_margin"],
            "liveness_required": policy["liveness_required"],
            "liveness_min_frames": policy["liveness_min_frames"],
            "liveness_max_frames": policy["liveness_max_frames"],
        },
    }


@router.get("/kiosk/status")
def get_kiosk_status_endpoint(
    device: AuthenticatedKioskDevice = Depends(get_current_kiosk_device),
    conn: sqlite3.Connection = Depends(get_db_dependency),
) -> Dict[str, Any]:
    """Return authenticated Kiosk device heartbeat, InsightFace readiness & scan policy."""
    policy = load_kiosk_runtime_policy(conn)
    return {
        "activated": True,
        "device": device.model_dump(),
        "engine": get_face_engine_status(),
        "kiosk_config": {
            "scan_interval_ms": policy["scan_interval_ms"],
            "employee_cooldown_seconds": policy["employee_cooldown_seconds"],
            "auto_punch_enabled": policy["auto_punch_enabled"],
            "checkin_window_start": policy["checkin_window_start"],
            "checkin_window_end": policy["checkin_window_end"],
            "checkout_earliest_time": policy["checkout_earliest_time"],
            "similarity_threshold": policy["similarity_threshold"],
            "second_best_margin": policy["second_best_margin"],
            "liveness_required": policy["liveness_required"],
            "liveness_min_frames": policy["liveness_min_frames"],
            "liveness_max_frames": policy["liveness_max_frames"],
        },
    }


@router.post("/kiosk/preview")
def kiosk_preview_endpoint(
    payload: FacePreviewRequest,
    device: AuthenticatedKioskDevice = Depends(get_current_kiosk_device),
) -> Dict[str, Any]:
    """Run real-time FaceFlow bounding-box & quality preview for an authenticated Kiosk device (no attendance written)."""
    return preview_face_frame(payload.image)


@router.get("/kiosk/recent")
def kiosk_recent_endpoint(
    limit: int = Query(default=15, ge=1, le=50),
    device: AuthenticatedKioskDevice = Depends(get_current_kiosk_device),
    conn: sqlite3.Connection = Depends(get_db_dependency),
) -> Dict[str, Any]:
    """Return today's read-only check-in/check-out & scan log summary for THIS Kiosk device from HR DB."""
    return get_kiosk_device_today_summary(conn=conn, device=device, limit=limit)


@router.post("/kiosk/scan")
def kiosk_scan_endpoint(
    payload: KioskScanRequest,
    request: Request,
    device: AuthenticatedKioskDevice = Depends(get_current_kiosk_device),
    conn: sqlite3.Connection = Depends(get_db_dependency),
) -> Dict[str, Any]:
    """Receive webcam frame(s) from an authenticated Kiosk, verify Liveness, and perform auto check-in/check-out."""
    header_req_id = (request.headers.get("x-idempotency-key") or "").strip() or None
    effective_request_id = (payload.request_id or "").strip() or header_req_id
    return process_kiosk_scan(
        conn=conn,
        device=device,
        image_data=payload.image,
        liveness_frames=payload.liveness_frames,
        request_id=effective_request_id,
    )


@router.post("/kiosk/session/refresh")
def refresh_kiosk_session_endpoint(
    request: Request,
    response: Response,
    conn: sqlite3.Connection = Depends(get_db_dependency),
) -> Dict[str, Any]:
    """Rotate HttpOnly Kiosk device session cookies using the refresh cookie."""
    refresh_cookie = request.cookies.get(KIOSK_REFRESH_COOKIE)
    client_ip = request.client.host if request.client else None
    device, new_access, new_refresh = refresh_kiosk_session(
        conn=conn,
        refresh_token=refresh_cookie,
        client_ip=client_ip,
    )
    set_kiosk_session_cookies(response, new_access, new_refresh)
    return {"status": "refreshed", "device": device.model_dump()}


@router.post("/kiosk/session/logout")
def logout_kiosk_session_endpoint(
    request: Request,
    response: Response,
    conn: sqlite3.Connection = Depends(get_db_dependency),
) -> Dict[str, Any]:
    """Revoke current Kiosk device session and clear HttpOnly cookies."""
    logout_kiosk_session(
        conn=conn,
        access_token=request.cookies.get(KIOSK_ACCESS_COOKIE),
        refresh_token=request.cookies.get(KIOSK_REFRESH_COOKIE),
    )
    clear_kiosk_session_cookies(response)
    return {"status": "logged_out"}


# =============================================================================
# 2. HR PORTAL FACE RECOGNITION MANAGEMENT ENDPOINTS (HR JWT + RBAC)
# =============================================================================

@router.get("/face/status")
def get_face_status_endpoint(
    current_user: AuthenticatedUser = Depends(
        require_permissions("face.manage", "kiosk.manage", "attendance.face_checkin")
    ),
    conn: sqlite3.Connection = Depends(get_db_dependency),
) -> Dict[str, Any]:
    """Return InsightFace engine readiness, model metadata, and effective Kiosk policy (no internal paths/keys)."""
    policy = load_kiosk_runtime_policy(conn)
    return {
        "engine": get_face_engine_status(),
        "policy": {
            "similarity_threshold": policy["similarity_threshold"],
            "second_best_margin": policy["second_best_margin"],
            "liveness_required": policy["liveness_required"],
            "liveness_min_frames": policy["liveness_min_frames"],
            "liveness_max_frames": policy["liveness_max_frames"],
            "auto_punch_enabled": policy["auto_punch_enabled"],
            "checkin_window_start": policy["checkin_window_start"],
            "checkin_window_end": policy["checkin_window_end"],
            "checkout_earliest_time": policy["checkout_earliest_time"],
            "min_checkout_after_checkin_minutes": policy["min_checkout_after_checkin_minutes"],
            "scan_interval_ms": policy["scan_interval_ms"],
            "employee_cooldown_seconds": policy["employee_cooldown_seconds"],
        },
    }


@router.post("/face/preview")
def preview_face_endpoint(
    payload: FacePreviewRequest,
    current_user: AuthenticatedUser = Depends(require_permissions("face.manage")),
) -> Dict[str, Any]:
    """Validate single webcam frame quality during HR face enrollment (does NOT persist frame)."""
    return preview_face_frame(payload.image)


@router.get("/face/profiles")
def list_face_profiles_endpoint(
    department_id: Optional[str] = Query(default=None),
    status_filter: Optional[str] = Query(default="all", alias="status"),
    search: Optional[str] = Query(default=None),
    current_user: AuthenticatedUser = Depends(require_permissions("face.manage")),
    conn: sqlite3.Connection = Depends(get_db_dependency),
) -> Dict[str, Any]:
    return list_face_profiles(
        conn=conn,
        department_id=department_id,
        status_filter=status_filter,
        search=search,
    )


@router.post("/face/profiles/{employee_id}/enroll", status_code=status.HTTP_201_CREATED)
@router.put("/face/profiles/{employee_id}/enroll")
def enroll_face_profile_endpoint(
    employee_id: str,
    payload: FaceEnrollRequest,
    current_user: AuthenticatedUser = Depends(require_permissions("face.manage")),
    conn: sqlite3.Connection = Depends(get_db_dependency),
) -> Dict[str, Any]:
    return enroll_face_profile(
        conn=conn,
        actor=current_user,
        employee_id=employee_id,
        frames=payload.frames,
        consent_given=payload.consent_given,
        consent_purpose=payload.consent_purpose,
        consent_version=payload.consent_version,
        notice_snapshot=payload.notice_snapshot,
        evidence_reference=payload.evidence_reference,
        re_enroll=payload.re_enroll,
    )


@router.patch("/face/profiles/{employee_id}/status")
def update_face_profile_status_endpoint(
    employee_id: str,
    payload: FaceProfileStatusUpdateRequest,
    current_user: AuthenticatedUser = Depends(require_permissions("face.manage")),
    conn: sqlite3.Connection = Depends(get_db_dependency),
) -> Dict[str, Any]:
    return set_face_profile_status(
        conn=conn,
        actor=current_user,
        employee_id=employee_id,
        is_active=payload.is_active,
        reason=payload.reason,
    )


@router.delete("/face/profiles/{employee_id}")
def delete_face_profile_endpoint(
    employee_id: str,
    reason: str = Query(
        default="Nhân viên yêu cầu rút lại đồng ý / xóa hồ sơ khuôn mặt theo chính sách bảo mật",
        min_length=3,
        max_length=500,
    ),
    current_user: AuthenticatedUser = Depends(require_permissions("face.manage")),
    conn: sqlite3.Connection = Depends(get_db_dependency),
) -> Dict[str, Any]:
    return delete_face_profile(
        conn=conn,
        actor=current_user,
        employee_id=employee_id,
        reason=reason,
    )


@router.get("/face/logs")
def list_face_logs_endpoint(
    device_id: Optional[str] = Query(default=None),
    result_filter: Optional[str] = Query(default="all", alias="result"),
    action_filter: Optional[str] = Query(default="all", alias="action"),
    date_from: Optional[str] = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    date_to: Optional[str] = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    search: Optional[str] = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=30, ge=1, le=200),
    current_user: AuthenticatedUser = Depends(require_permissions("face.manage")),
    conn: sqlite3.Connection = Depends(get_db_dependency),
) -> Dict[str, Any]:
    return list_face_scan_logs(
        conn=conn,
        device_id=device_id,
        result_filter=result_filter,
        action_filter=action_filter,
        date_from=date_from,
        date_to=date_to,
        search=search,
        page=page,
        page_size=page_size,
    )


@router.get("/face/kiosk-overview")
def hr_kiosk_overview_endpoint(
    current_user: AuthenticatedUser = Depends(require_permissions("face.manage", "kiosk.manage")),
    conn: sqlite3.Connection = Depends(get_db_dependency),
) -> Dict[str, Any]:
    """Read-only Kiosk device health summary visible to HR (`face.manage`) and Admin (`kiosk.manage`)."""
    rows = conn.execute(
        """
        SELECT kiosk_device_id, device_name, location_name, branch_name,
               is_active, device_status, last_seen_at, activated_at, deactivated_at, created_at
        FROM kiosk_devices
        ORDER BY kiosk_device_id ASC
        """
    ).fetchall()
    items = []
    for r in rows:
        d = dict(r)
        d["is_active"] = bool(d["is_active"])
        d["online"] = bool(d["is_active"]) and is_device_online(d.get("last_seen_at"))
        items.append(d)
    return {
        "total": len(items),
        "can_manage_devices": current_user.has_permission("kiosk.manage"),
        "items": items,
    }
