"""API Router for Attendance Evidence Viewing, Signed Media, Employee Explanation & Review Audit History."""

from __future__ import annotations

import sqlite3
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import Response
from pydantic import BaseModel, Field

from app.core.security import (
    AuthenticatedUser,
    assert_scoped_record_access,
    get_current_user,
    get_db_dependency,
    require_permissions,
    resolve_domain_effective_scope,
)
from app.schemas.common import RoleEnum
from app.services.anomaly_review_service import (
    enrich_anomaly_rows,
    list_attendance_review_audit_history,
    request_employee_explanation,
    resolve_linked_attendance_and_evidence_for_anomaly,
    submit_employee_explanation,
)
from app.services.attendance_evidence_service import (
    issue_single_evidence_signed_url,
    list_evidence_for_attendance,
    load_evidence_runtime_policy,
    purge_expired_attendance_evidence,
    verify_and_read_local_signed_media,
)

router = APIRouter(prefix="/api", tags=["attendance-evidence-review"])


class ExplanationRequestPayload(BaseModel):
    request_note: str = Field(..., min_length=3, max_length=1000)


class EmployeeExplanationPayload(BaseModel):
    explanation: str = Field(..., min_length=3, max_length=2000)


def _client_ip(request: Request) -> Optional[str]:
    return request.client.host if request.client else None


def _assert_attendance_access(conn: Any, current_user: AuthenticatedUser, record_id: int) -> Dict[str, Any]:
    effective_scope = resolve_domain_effective_scope(
        current_user,
        self_perms=("attendance.read.self",),
        dept_perms=("attendance.read.department",),
        all_perms=("attendance.read.all",),
    )
    if effective_scope == "none":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Tài khoản hiện tại không có quyền xem bằng chứng chấm công nghiệp vụ.",
        )
    row = conn.execute("SELECT * FROM v_attendance_daily WHERE id = ?", (record_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy bản ghi chấm công.")
    assert_scoped_record_access(
        current_user,
        effective_scope,
        record_employee_id=row["employee_id"],
        record_department_id=row["department_id"],
    )
    result = dict(row)
    raw = conn.execute("SELECT check_in,check_out,source,status FROM attendance WHERE id=?", (record_id,)).fetchone()
    if raw:
        result.update(dict(raw))
    return result


# =============================================================================
# 1. ATTENDANCE EVIDENCE VIEWING & SHORT-LIVED SIGNED URLS
# =============================================================================

@router.get("/attendance/{record_id}/evidence")
def get_attendance_evidence_endpoint(
    record_id: int,
    request: Request,
    current_user: AuthenticatedUser = Depends(
        require_permissions("attendance.read.self", "attendance.read.department", "attendance.read.all")
    ),
    conn: sqlite3.Connection = Depends(get_db_dependency),
) -> Dict[str, Any]:
    """Return immutable attendance details, authorized short-lived signed evidence & linked anomalies."""
    att = _assert_attendance_access(conn, current_user, record_id)
    ev_items = list_evidence_for_attendance(
        conn,
        attendance_id=record_id,
        actor=current_user,
        issue_signed_urls=True,
        ip_address=_client_ip(request),
    )

    # Also return associated R1–R8 anomalies for this employee & period (RBAC safe)
    anom_rows = conn.execute(
        """
        SELECT * FROM v_anomalies
        WHERE employee_id = ? AND period = ? AND scope_type = 'employee'
        ORDER BY anomaly_id DESC
        """,
        (att["employee_id"], att["period"]),
    ).fetchall()
    serialized_anoms: List[Dict[str, Any]] = []
    for r in anom_rows:
        d = dict(r)
        d["can_review"] = current_user.has_permission("anomaly.review")
        serialized_anoms.append(d)
    enrich_anomaly_rows(conn, serialized_anoms, current_user)

    policy = load_evidence_runtime_policy(conn)
    return {
        "attendance": {**att, "is_immutable": True},
        "evidence": ev_items,
        "anomalies": serialized_anoms,
        "policy": {
            "capture_policy": policy["capture_policy"],
            "retention_days": policy["retention_days"],
            "signed_url_ttl_seconds": policy["signed_url_ttl_seconds"],
        },
    }


@router.get("/attendance-evidence/{evidence_id}/signed-url")
def get_evidence_signed_url_endpoint(
    evidence_id: int,
    request: Request,
    ttl_seconds: Optional[int] = Query(default=None, ge=1, le=900),
    current_user: AuthenticatedUser = Depends(
        require_permissions("attendance.read.self", "attendance.read.department", "attendance.read.all")
    ),
    conn: sqlite3.Connection = Depends(get_db_dependency),
) -> Dict[str, Any]:
    """Re-issue a fresh short-lived signed URL after server-side RBAC & employee isolation checks."""
    effective_scope = resolve_domain_effective_scope(
        current_user,
        self_perms=("attendance.read.self",),
        dept_perms=("attendance.read.department",),
        all_perms=("attendance.read.all",),
    )
    if effective_scope == "none":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Không có quyền truy cập bằng chứng.")

    ev_row = conn.execute(
        """
        SELECT ev.evidence_id, ev.employee_id, e.department_id
        FROM attendance_evidence ev
        JOIN employees e ON e.employee_id = ev.employee_id
        WHERE ev.evidence_id = ?
        """,
        (evidence_id,),
    ).fetchone()
    if not ev_row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy bằng chứng chấm công.")

    assert_scoped_record_access(
        current_user,
        effective_scope,
        record_employee_id=ev_row["employee_id"],
        record_department_id=ev_row["department_id"],
    )
    return issue_single_evidence_signed_url(
        conn,
        evidence_id=evidence_id,
        actor=current_user,
        ttl_override=ttl_seconds,
        ip_address=_client_ip(request),
    )


@router.get("/attendance-evidence/media/{token}")
def serve_signed_evidence_media_endpoint(
    token: str,
    conn: sqlite3.Connection = Depends(get_db_dependency),
) -> Response:
    """Serve private attendance evidence image strictly via validated short-lived HMAC signed token."""
    raw_bytes, mime_type = verify_and_read_local_signed_media(conn, token)
    return Response(
        content=raw_bytes,
        media_type=mime_type,
        headers={
            "Cache-Control": "private, no-store, max-age=0",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post("/attendance-evidence/retention/purge")
def purge_expired_evidence_endpoint(
    current_user: AuthenticatedUser = Depends(require_permissions("face.manage", "system.manage")),
    conn: sqlite3.Connection = Depends(get_db_dependency),
) -> Dict[str, Any]:
    """Run secure retention cleanup for expired attendance evidence images (HR / System Admin)."""
    return purge_expired_attendance_evidence(
        conn,
        actor_user_id=current_user.user_id,
        actor_role=current_user.role.value,
    )


# =============================================================================
# 2. ANOMALY-LINKED EVIDENCE & EMPLOYEE EXPLANATION WORKFLOW
# =============================================================================

@router.get("/anomalies/{anomaly_id}/evidence")
def get_anomaly_evidence_endpoint(
    anomaly_id: int,
    request: Request,
    current_user: AuthenticatedUser = Depends(
        require_permissions("anomaly.read.self", "anomaly.read.department", "anomaly.read.all")
    ),
    conn: sqlite3.Connection = Depends(get_db_dependency),
) -> Dict[str, Any]:
    """Return read-only linked attendance record(s) and authorized signed evidence for an R1–R8 anomaly."""
    effective_scope = resolve_domain_effective_scope(
        current_user,
        self_perms=("anomaly.read.self",),
        dept_perms=("anomaly.read.department",),
        all_perms=("anomaly.read.all",),
    )
    if effective_scope == "none":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Không có quyền xem bằng chứng cảnh báo.")

    row = conn.execute("SELECT * FROM v_anomalies WHERE anomaly_id = ?", (anomaly_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy cảnh báo bất thường.")

    assert_scoped_record_access(
        current_user,
        effective_scope,
        record_employee_id=row["employee_id"],
        record_department_id=row["department_id"],
        record_scope_type=row["scope_type"],
    )
    row_dict = dict(row)
    row_dict["evidence_data"] = row_dict.get("evidence")
    return resolve_linked_attendance_and_evidence_for_anomaly(
        conn,
        anomaly_row=row_dict,
        actor=current_user,
        ip_address=_client_ip(request),
    )


@router.post("/anomalies/{anomaly_id}/request-explanation")
def request_anomaly_explanation_endpoint(
    anomaly_id: int,
    payload: ExplanationRequestPayload,
    request: Request,
    current_user: AuthenticatedUser = Depends(require_permissions("anomaly.review")),
    conn: sqlite3.Connection = Depends(get_db_dependency),
) -> Dict[str, Any]:
    """HR or Department Manager requests an employee explanation (transitions workflow to WAITING_EMPLOYEE)."""
    return request_employee_explanation(
        conn,
        anomaly_id=anomaly_id,
        actor=current_user,
        request_note=payload.request_note,
        ip_address=_client_ip(request),
    )


@router.post("/anomalies/{anomaly_id}/explanation")
def submit_anomaly_explanation_endpoint(
    anomaly_id: int,
    payload: EmployeeExplanationPayload,
    request: Request,
    current_user: AuthenticatedUser = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db_dependency),
) -> Dict[str, Any]:
    """Employee submits an explanation for their own anomaly (cannot edit attendance or HR internal notes)."""
    return submit_employee_explanation(
        conn,
        anomaly_id=anomaly_id,
        actor=current_user,
        explanation_text=payload.explanation,
        ip_address=_client_ip(request),
    )


# =============================================================================
# 3. ATTENDANCE REVIEW AUDIT HISTORY & ELIGIBLE REVIEWERS
# =============================================================================

@router.get("/attendance-review/audit-history")
def list_attendance_review_audit_endpoint(
    category: str = Query(default="all", pattern="^(all|review|evidence)$"),
    anomaly_id: Optional[int] = Query(default=None, ge=1),
    attendance_id: Optional[int] = Query(default=None, ge=1),
    limit: int = Query(default=100, ge=1, le=300),
    current_user: AuthenticatedUser = Depends(
        require_permissions("anomaly.review", "audit.read", "audit.read.business", "anomaly.read.all")
    ),
    conn: sqlite3.Connection = Depends(get_db_dependency),
) -> Dict[str, Any]:
    """Return immutable append-only Attendance Review & Evidence Access audit history."""
    return list_attendance_review_audit_history(
        conn,
        actor=current_user,
        category=category,
        anomaly_id=anomaly_id,
        attendance_id=attendance_id,
        limit=limit,
    )


@router.get("/attendance-review/reviewers")
def list_eligible_reviewers_endpoint(
    current_user: AuthenticatedUser = Depends(require_permissions("anomaly.review")),
    conn: sqlite3.Connection = Depends(get_db_dependency),
) -> Dict[str, Any]:
    """Return active HR & Manager users eligible to be assigned as anomaly reviewers."""
    if current_user.role == RoleEnum.manager:
        rows = conn.execute(
            """
            SELECT u.user_id, u.username, e.employee_id, e.full_name, e.role, d.name AS department_name
            FROM users u
            JOIN employees e ON e.employee_id = u.employee_id
            JOIN departments d ON d.department_id = e.department_id
            WHERE u.is_active = 1 AND e.employment_status = 'active'
              AND (e.role = 'hr' OR (e.role = 'manager' AND e.department_id = ?))
            ORDER BY e.role ASC, e.full_name ASC
            """,
            (current_user.department_id,),
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT u.user_id, u.username, e.employee_id, e.full_name, e.role, d.name AS department_name
            FROM users u
            JOIN employees e ON e.employee_id = u.employee_id
            JOIN departments d ON d.department_id = e.department_id
            WHERE u.is_active = 1 AND e.employment_status = 'active'
              AND e.role IN ('hr', 'manager')
            ORDER BY e.role ASC, e.full_name ASC
            """
        ).fetchall()
    return {"items": [dict(r) for r in rows]}
