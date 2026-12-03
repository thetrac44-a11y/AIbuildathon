"""Anomaly Review Workflow (6 States), Employee Explanation & Audit History Service.

Core invariants:
- NEVER modifies, overwrites, or deletes original `attendance` rows during review or explanation.
- Keeps legacy `anomalies.review_status` ('open' | 'confirmed' | 'dismissed') synchronized
  for 100% compatibility with existing Dashboard KPIs, AI SQL tools, and R1–R8 tests.
- Strictly hides HR/Manager `internal_note` from `employee` role responses.
- Records every review action, explanation request/submission, and evidence access in append-only
  `attendance_review_audit_logs`.
"""

from __future__ import annotations

import datetime
import json
import logging
import re
from typing import Any, Dict, Iterable, List, Optional, Tuple

from fastapi import HTTPException, status

from app.core.security import AuthenticatedUser, write_activity_log
from app.schemas.common import RoleEnum
from app.services.attendance_evidence_service import (
    get_attendance_evidence_summary_map,
    list_evidence_for_attendance,
    write_review_audit_log,
)
from app.services import notification_service
from app.services.notification_service import (
    resolve_active_role_user_ids,
    resolve_department_manager_user_ids,
    resolve_employee_user_id,
)

logger = logging.getLogger(__name__)

WORKFLOW_STATUSES = (
    "PENDING_REVIEW",
    "IN_REVIEW",
    "WAITING_EMPLOYEE",
    "RESOLVED_VALID",
    "RESOLVED_INVALID",
    "NEEDS_FOLLOW_UP",
)

WORKFLOW_TO_LEGACY: Dict[str, str] = {
    "PENDING_REVIEW": "open",
    "IN_REVIEW": "open",
    "WAITING_EMPLOYEE": "open",
    "NEEDS_FOLLOW_UP": "open",
    "RESOLVED_VALID": "dismissed",
    "RESOLVED_INVALID": "confirmed",
}

LEGACY_TO_WORKFLOW: Dict[str, str] = {
    "open": "PENDING_REVIEW",
    "dismissed": "RESOLVED_VALID",
    "confirmed": "RESOLVED_INVALID",
}

DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")


def _now_str() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def normalize_workflow_and_legacy_status(
    *,
    workflow_status: Optional[str] = None,
    legacy_review_status: Optional[str] = None,
) -> Tuple[str, str]:
    """Resolve `(workflow_status, legacy_review_status)` from either new 6-state or legacy 3-state input."""
    if workflow_status:
        wf = workflow_status.strip().upper()
        if wf not in WORKFLOW_TO_LEGACY:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Trạng thái xem xét không hợp lệ: {workflow_status}",
            )
        return wf, WORKFLOW_TO_LEGACY[wf]

    if legacy_review_status:
        leg = legacy_review_status.strip().lower()
        if leg not in LEGACY_TO_WORKFLOW:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Trạng thái xem xét không hợp lệ: {legacy_review_status}",
            )
        return LEGACY_TO_WORKFLOW[leg], leg

    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="Cần cung cấp trạng thái xem xét (workflow_status hoặc review_status).",
    )


def _extract_dates_from_evidence(evidence_data: Dict[str, Any]) -> List[str]:
    dates: List[str] = []
    for key in ("sample_dates", "leave_ranges"):
        raw = evidence_data.get(key)
        if isinstance(raw, list):
            for entry in raw:
                for match in DATE_RE.findall(str(entry)):
                    if match not in dates:
                        dates.append(match)
        elif isinstance(raw, str):
            for match in DATE_RE.findall(raw):
                if match not in dates:
                    dates.append(match)
    for key in ("work_date", "holiday_date"):
        val = evidence_data.get(key)
        if val:
            for match in DATE_RE.findall(str(val)):
                if match not in dates:
                    dates.append(match)
    return dates


def enrich_anomaly_rows(
    conn: Any,
    items: List[Dict[str, Any]],
    current_user: AuthenticatedUser,
) -> List[Dict[str, Any]]:
    """Attach workflow state, reviewer name, explanation fields, and evidence availability to anomaly items."""
    if not items:
        return items

    anom_ids = [int(it["anomaly_id"]) for it in items]
    placeholders = ", ".join(["?"] * len(anom_ids))
    state_rows = conn.execute(
        f"""
        SELECT
            s.anomaly_id,
            s.attendance_id,
            s.workflow_status,
            s.assigned_reviewer_user_id,
            COALESCE(rev_emp.full_name, rev_u.username) AS assigned_reviewer_name,
            s.conclusion_reason,
            s.internal_note,
            s.explanation_requested_at,
            s.explanation_requested_by,
            COALESCE(req_emp.full_name, req_u.username) AS explanation_requested_by_name,
            s.explanation_request_note,
            s.employee_explanation,
            s.employee_explained_at,
            s.updated_by_user_id,
            s.updated_at
        FROM anomaly_review_states s
        LEFT JOIN users rev_u ON rev_u.user_id = s.assigned_reviewer_user_id
        LEFT JOIN employees rev_emp ON rev_emp.employee_id = rev_u.employee_id
        LEFT JOIN users req_u ON req_u.user_id = s.explanation_requested_by
        LEFT JOIN employees req_emp ON req_emp.employee_id = req_u.employee_id
        WHERE s.anomaly_id IN ({placeholders})
        """,
        anom_ids,
    ).fetchall()
    state_map = {int(r["anomaly_id"]): dict(r) for r in state_rows}

    # Batch-check evidence availability by explicit attendance_id AND by (employee_id, period)
    emp_ids = sorted({str(it["employee_id"]) for it in items if it.get("employee_id")})
    ev_by_emp_period: Dict[Tuple[str, str], Dict[str, Any]] = {}
    if emp_ids:
        e_ph = ", ".join(["?"] * len(emp_ids))
        ev_rows = conn.execute(
            f"""
            SELECT ev.evidence_id, ev.attendance_id, ev.employee_id, ev.upload_status,
                   ev.storage_object_path, ev.expires_at,
                   SUBSTR(CAST(a.work_date AS TEXT), 1, 7) AS period
            FROM attendance_evidence ev
            JOIN attendance a ON a.id = ev.attendance_id
            WHERE ev.employee_id IN ({e_ph})
            ORDER BY ev.evidence_id DESC
            """,
            emp_ids,
        ).fetchall()
        by_att_ids = [int(r["attendance_id"]) for r in ev_rows]
        att_ev_map = get_attendance_evidence_summary_map(conn, by_att_ids)
        for r in ev_rows:
            key = (str(r["employee_id"]), str(r["period"]))
            att_info = att_ev_map.get(int(r["attendance_id"]), {"evidence_status": "none", "evidence_count": 0})
            cur = ev_by_emp_period.get(key)
            if cur is None:
                ev_by_emp_period[key] = {
                    "evidence_status": att_info["evidence_status"],
                    "evidence_count": 1,
                    "attendance_id": int(r["attendance_id"]),
                }
            else:
                cur["evidence_count"] += 1
                if att_info["evidence_status"] == "available":
                    cur["evidence_status"] = "available"
                    cur["attendance_id"] = int(r["attendance_id"])
                elif cur["evidence_status"] == "none" and att_info["evidence_status"] != "none":
                    cur["evidence_status"] = att_info["evidence_status"]

    is_employee_role = current_user.role == RoleEnum.employee
    for it in items:
        aid = int(it["anomaly_id"])
        st = state_map.get(aid)
        legacy_st = str(it.get("review_status") or "open")
        wf_status = str(st["workflow_status"]) if st and st.get("workflow_status") else LEGACY_TO_WORKFLOW.get(legacy_st, "PENDING_REVIEW")

        emp_id = str(it.get("employee_id") or "")
        period = str(it.get("period") or "")
        ev_summary = ev_by_emp_period.get((emp_id, period), {"evidence_status": "none", "evidence_count": 0, "attendance_id": None})

        it["workflow_status"] = wf_status
        it["linked_attendance_id"] = (st["attendance_id"] if st and st.get("attendance_id") else ev_summary.get("attendance_id"))
        it["assigned_reviewer_user_id"] = st["assigned_reviewer_user_id"] if st else None
        it["assigned_reviewer_name"] = st["assigned_reviewer_name"] if st else None
        it["conclusion_reason"] = st["conclusion_reason"] if st else it.get("review_note")
        # STRICT SECURITY: Employees MUST NEVER see HR-only internal review notes!
        it["internal_note"] = None if is_employee_role else (st["internal_note"] if st else None)
        it["explanation_requested_at"] = str(st["explanation_requested_at"]) if st and st.get("explanation_requested_at") else None
        it["explanation_requested_by"] = st["explanation_requested_by"] if st else None
        it["explanation_requested_by_name"] = st["explanation_requested_by_name"] if st else None
        it["explanation_request_note"] = st["explanation_request_note"] if st else None
        it["employee_explanation"] = st["employee_explanation"] if st else None
        it["employee_explained_at"] = str(st["employee_explained_at"]) if st and st.get("employee_explained_at") else None
        it["evidence_status"] = ev_summary["evidence_status"]
        it["evidence_count"] = ev_summary["evidence_count"]
        it["can_request_explanation"] = bool(
            it.get("can_review") and it.get("scope_type") == "employee" and bool(emp_id)
        )
        it["can_submit_explanation"] = bool(
            it.get("scope_type") == "employee"
            and emp_id == current_user.employee_id
            and wf_status in ("WAITING_EMPLOYEE", "PENDING_REVIEW", "IN_REVIEW", "NEEDS_FOLLOW_UP")
        )
    return items


def update_anomaly_review_workflow(
    conn: Any,
    *,
    anomaly_id: int,
    actor: AuthenticatedUser,
    workflow_status: Optional[str] = None,
    legacy_review_status: Optional[str] = None,
    review_note: Optional[str] = None,
    internal_note: Optional[str] = None,
    conclusion_reason: Optional[str] = None,
    assigned_reviewer_user_id: Optional[str] = None,
    ip_address: Optional[str] = None,
) -> Dict[str, Any]:
    """Update anomaly review status/notes/assignee WITHOUT ever modifying original attendance records."""
    if actor.role not in (RoleEnum.manager, RoleEnum.hr):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Chỉ Trưởng phòng (phòng mình) hoặc Nhân sự (HR) mới được xử lý cảnh báo nghiệp vụ R1-R8.",
        )

    row = conn.execute("SELECT * FROM v_anomalies WHERE anomaly_id = ?", (anomaly_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy cảnh báo bất thường.")

    if actor.role == RoleEnum.manager and row["department_id"] != actor.department_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Trưởng phòng chỉ được xử lý cảnh báo thuộc phòng ban mình quản lý.",
        )

    new_wf, new_legacy = normalize_workflow_and_legacy_status(
        workflow_status=workflow_status,
        legacy_review_status=legacy_review_status,
    )

    # Validate assignee if provided
    clean_assignee: Optional[str] = None
    if assigned_reviewer_user_id is not None and assigned_reviewer_user_id.strip():
        assignee_row = conn.execute(
            """
            SELECT u.user_id, e.role, e.department_id
            FROM users u
            JOIN employees e ON e.employee_id = u.employee_id
            WHERE u.user_id = ? AND u.is_active = 1
            """,
            (assigned_reviewer_user_id.strip(),),
        ).fetchone()
        if not assignee_row or assignee_row["role"] not in ("hr", "manager"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Người được phân công xem xét phải là tài khoản HR hoặc Trưởng phòng đang hoạt động.",
            )
        clean_assignee = str(assignee_row["user_id"])

    existing_state = conn.execute(
        "SELECT * FROM anomaly_review_states WHERE anomaly_id = ?",
        (anomaly_id,),
    ).fetchone()
    prev_wf = (
        str(existing_state["workflow_status"])
        if existing_state and existing_state["workflow_status"]
        else LEGACY_TO_WORKFLOW.get(str(row["review_status"]), "PENDING_REVIEW")
    )
    prev_legacy = str(row["review_status"])

    now_str = _now_str()
    clean_conclusion = (conclusion_reason if conclusion_reason is not None else review_note)
    clean_conclusion = (clean_conclusion or "").strip() or None
    clean_internal = (internal_note or "").strip() or None
    if clean_internal is None and existing_state is not None and internal_note is None:
        clean_internal = existing_state["internal_note"]
    if clean_assignee is None and existing_state is not None and assigned_reviewer_user_id is None:
        clean_assignee = existing_state["assigned_reviewer_user_id"]

    # Sync legacy anomalies columns (NEVER touches `attendance` table!)
    conn.execute(
        """
        UPDATE anomalies
        SET review_status = ?, reviewed_by = ?, reviewed_at = ?, review_note = ?
        WHERE anomaly_id = ?
        """,
        (new_legacy, actor.employee_id, now_str, clean_conclusion, anomaly_id),
    )

    if existing_state is None:
        conn.execute(
            """
            INSERT INTO anomaly_review_states (
                anomaly_id, workflow_status, assigned_reviewer_user_id,
                conclusion_reason, internal_note, updated_by_user_id, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                anomaly_id,
                new_wf,
                clean_assignee,
                clean_conclusion,
                clean_internal,
                actor.user_id,
                now_str,
            ),
        )
    else:
        conn.execute(
            """
            UPDATE anomaly_review_states
            SET workflow_status = ?,
                assigned_reviewer_user_id = ?,
                conclusion_reason = ?,
                internal_note = ?,
                updated_by_user_id = ?,
                updated_at = ?
            WHERE anomaly_id = ?
            """,
            (
                new_wf,
                clean_assignee,
                clean_conclusion,
                clean_internal,
                actor.user_id,
                now_str,
                anomaly_id,
            ),
        )

    linked_att_id = existing_state["attendance_id"] if existing_state else None
    write_review_audit_log(
        conn,
        actor_user_id=actor.user_id,
        actor_role=actor.role.value,
        action="review_status_updated",
        anomaly_id=anomaly_id,
        attendance_id=int(linked_att_id) if linked_att_id is not None else None,
        previous_status=prev_wf,
        new_status=new_wf,
        note=clean_conclusion or clean_internal,
        metadata={
            "legacy_previous": prev_legacy,
            "legacy_new": new_legacy,
            "assigned_reviewer_user_id": clean_assignee,
            "has_internal_note": bool(clean_internal),
        },
        ip_address=ip_address,
    )
    write_activity_log(
        conn,
        actor_user_id=actor.user_id,
        action="review_anomaly",
        entity_type="anomaly",
        entity_id=str(anomaly_id),
        before_obj={"review_status": prev_legacy, "workflow_status": prev_wf, "review_note": row["review_note"]},
        after_obj={
            "review_status": new_legacy,
            "workflow_status": new_wf,
            "review_note": clean_conclusion,
            "reviewed_by": actor.employee_id,
            "assigned_reviewer_user_id": clean_assignee,
        },
    )
    conn.commit()
    return {"previous_workflow_status": prev_wf, "new_workflow_status": new_wf}


def request_employee_explanation(
    conn: Any,
    *,
    anomaly_id: int,
    actor: AuthenticatedUser,
    request_note: str,
    ip_address: Optional[str] = None,
) -> Dict[str, Any]:
    """HR/Manager requests an explanation from the employee associated with an R1–R8 anomaly."""
    if actor.role not in (RoleEnum.manager, RoleEnum.hr):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Chỉ HR hoặc Trưởng phòng mới được gửi yêu cầu giải trình cho nhân viên.",
        )

    row = conn.execute("SELECT * FROM v_anomalies WHERE anomaly_id = ?", (anomaly_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy cảnh báo bất thường.")
    if row["scope_type"] != "employee" or not row["employee_id"]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cảnh báo cấp phòng ban không gắn với một nhân viên đơn lẻ để yêu cầu giải trình cá nhân.",
        )
    if actor.role == RoleEnum.manager and row["department_id"] != actor.department_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Trưởng phòng chỉ được yêu cầu giải trình nhân viên thuộc phòng ban mình quản lý.",
        )

    clean_note = request_note.strip()
    if len(clean_note) < 3:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Vui lòng nhập nội dung yêu cầu giải trình tối thiểu 3 ký tự.",
        )

    existing_state = conn.execute(
        "SELECT * FROM anomaly_review_states WHERE anomaly_id = ?",
        (anomaly_id,),
    ).fetchone()
    prev_wf = (
        str(existing_state["workflow_status"])
        if existing_state and existing_state["workflow_status"]
        else LEGACY_TO_WORKFLOW.get(str(row["review_status"]), "PENDING_REVIEW")
    )
    now_str = _now_str()

    conn.execute(
        "UPDATE anomalies SET review_status = 'open', reviewed_by = ?, reviewed_at = ? WHERE anomaly_id = ?",
        (actor.employee_id, now_str, anomaly_id),
    )
    if existing_state is None:
        conn.execute(
            """
            INSERT INTO anomaly_review_states (
                anomaly_id, workflow_status, explanation_requested_at, explanation_requested_by,
                explanation_request_note, updated_by_user_id, updated_at
            ) VALUES (?, 'WAITING_EMPLOYEE', ?, ?, ?, ?, ?)
            """,
            (anomaly_id, now_str, actor.user_id, clean_note, actor.user_id, now_str),
        )
    else:
        conn.execute(
            """
            UPDATE anomaly_review_states
            SET workflow_status = 'WAITING_EMPLOYEE',
                explanation_requested_at = ?,
                explanation_requested_by = ?,
                explanation_request_note = ?,
                updated_by_user_id = ?,
                updated_at = ?
            WHERE anomaly_id = ?
            """,
            (now_str, actor.user_id, clean_note, actor.user_id, now_str, anomaly_id),
        )

    linked_att_id = existing_state["attendance_id"] if existing_state else None
    write_review_audit_log(
        conn,
        actor_user_id=actor.user_id,
        actor_role=actor.role.value,
        action="explanation_requested",
        anomaly_id=anomaly_id,
        attendance_id=int(linked_att_id) if linked_att_id is not None else None,
        previous_status=prev_wf,
        new_status="WAITING_EMPLOYEE",
        note=clean_note,
        metadata={"target_employee_id": row["employee_id"], "rule_code": row["rule_code"]},
        ip_address=ip_address,
    )
    conn.commit()

    # Best-effort notification to employee (never fails the review action)
    def _build_request_notifs() -> List[Dict[str, Any]]:
        emp_uid = resolve_employee_user_id(conn, str(row["employee_id"]))
        if not emp_uid:
            return []
        return [
            {
                "recipient_user_id": emp_uid,
                "event_type": "anomaly_explanation_requested",
                "title": f"Yêu cầu giải trình cảnh báo {row['rule_code']} ({row['period']})",
                "message": f"{actor.full_name} đề nghị bạn gửi giải trình: {clean_note}",
                "link_path": "/anomalies",
                "entity_type": "anomaly",
                "entity_id": str(anomaly_id),
                "priority": "high",
            }
        ]

    notification_service._safe_dispatch(conn, "anomaly_explanation_requested", _build_request_notifs)

    return {"status": "ok", "workflow_status": "WAITING_EMPLOYEE", "requested_at": now_str}


def submit_employee_explanation(
    conn: Any,
    *,
    anomaly_id: int,
    actor: AuthenticatedUser,
    explanation_text: str,
    ip_address: Optional[str] = None,
) -> Dict[str, Any]:
    """Employee submits explanation strictly for their OWN anomaly (cannot alter attendance or HR notes)."""
    row = conn.execute("SELECT * FROM v_anomalies WHERE anomaly_id = ?", (anomaly_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy cảnh báo bất thường.")

    if row["scope_type"] != "employee" or str(row["employee_id"] or "") != actor.employee_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Bạn chỉ được gửi giải trình cho cảnh báo chấm công của chính bản thân.",
        )

    clean_text = explanation_text.strip()
    if len(clean_text) < 3:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Nội dung giải trình phải dài tối thiểu 3 ký tự.",
        )

    existing_state = conn.execute(
        "SELECT * FROM anomaly_review_states WHERE anomaly_id = ?",
        (anomaly_id,),
    ).fetchone()
    prev_wf = (
        str(existing_state["workflow_status"])
        if existing_state and existing_state["workflow_status"]
        else LEGACY_TO_WORKFLOW.get(str(row["review_status"]), "PENDING_REVIEW")
    )
    if prev_wf in ("RESOLVED_VALID", "RESOLVED_INVALID"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cảnh báo này đã được kết luận xong; không thể gửi thêm giải trình.",
        )

    now_str = _now_str()
    # Transition back to IN_REVIEW so HR/Manager immediately sees the submitted explanation
    new_wf = "IN_REVIEW"
    if existing_state is None:
        conn.execute(
            """
            INSERT INTO anomaly_review_states (
                anomaly_id, workflow_status, employee_explanation, employee_explained_at,
                updated_by_user_id, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (anomaly_id, new_wf, clean_text, now_str, actor.user_id, now_str),
        )
    else:
        conn.execute(
            """
            UPDATE anomaly_review_states
            SET workflow_status = ?,
                employee_explanation = ?,
                employee_explained_at = ?,
                updated_by_user_id = ?,
                updated_at = ?
            WHERE anomaly_id = ?
            """,
            (new_wf, clean_text, now_str, actor.user_id, now_str, anomaly_id),
        )

    linked_att_id = existing_state["attendance_id"] if existing_state else None
    write_review_audit_log(
        conn,
        actor_user_id=actor.user_id,
        actor_role=actor.role.value,
        action="explanation_submitted",
        anomaly_id=anomaly_id,
        attendance_id=int(linked_att_id) if linked_att_id is not None else None,
        previous_status=prev_wf,
        new_status=new_wf,
        note=clean_text,
        metadata={"employee_id": actor.employee_id, "rule_code": row["rule_code"]},
        ip_address=ip_address,
    )
    conn.commit()

    # Best-effort notification to HR + department manager
    def _build_submitted_notifs() -> List[Dict[str, Any]]:
        recipients = set(resolve_active_role_user_ids(conn, "hr", exclude_user_ids=[actor.user_id]))
        recipients.update(
            resolve_department_manager_user_ids(
                conn,
                row["department_id"],
                exclude_employee_id=actor.employee_id,
                exclude_user_ids=[actor.user_id],
            )
        )
        return [
            {
                "recipient_user_id": uid,
                "event_type": "anomaly_explanation_submitted",
                "title": f"Nhân viên {actor.employee_id} đã gửi giải trình ({row['rule_code']})",
                "message": f"{actor.full_name} đã phản hồi giải trình cho cảnh báo {row['rule_code']} kỳ {row['period']}.",
                "link_path": "/anomalies",
                "entity_type": "anomaly",
                "entity_id": str(anomaly_id),
                "priority": "normal",
            }
            for uid in sorted(recipients)
        ]

    notification_service._safe_dispatch(conn, "anomaly_explanation_submitted", _build_submitted_notifs)

    return {"status": "ok", "workflow_status": new_wf, "explained_at": now_str}


def resolve_linked_attendance_and_evidence_for_anomaly(
    conn: Any,
    *,
    anomaly_row: Dict[str, Any],
    actor: AuthenticatedUser,
    ip_address: Optional[str] = None,
) -> Dict[str, Any]:
    """Return read-only linked attendance record(s) and authorized short-lived signed evidence for an anomaly."""
    anomaly_id = int(anomaly_row["anomaly_id"])
    emp_id = anomaly_row.get("employee_id")
    period = str(anomaly_row.get("period") or "")
    evidence_data = anomaly_row.get("evidence_data") or {}
    if isinstance(evidence_data, str):
        try:
            evidence_data = json.loads(evidence_data)
        except Exception:
            evidence_data = {}

    state = conn.execute(
        "SELECT attendance_id FROM anomaly_review_states WHERE anomaly_id = ?",
        (anomaly_id,),
    ).fetchone()
    explicit_att_id = int(state["attendance_id"]) if state and state["attendance_id"] is not None else None

    att_records: List[Dict[str, Any]] = []
    seen_att_ids: set[int] = set()

    if explicit_att_id is not None:
        r = conn.execute("SELECT * FROM v_attendance_daily WHERE id = ?", (explicit_att_id,)).fetchone()
        if r:
            att_records.append(dict(r))
            seen_att_ids.add(int(r["id"]))

    if emp_id:
        sample_dates = _extract_dates_from_evidence(evidence_data)
        if sample_dates:
            ph = ", ".join(["?"] * len(sample_dates))
            rows = conn.execute(
                f"""
                SELECT * FROM v_attendance_daily
                WHERE employee_id = ? AND work_date IN ({ph})
                ORDER BY work_date DESC
                LIMIT 10
                """,
                [emp_id, *sample_dates],
            ).fetchall()
            for r in rows:
                aid = int(r["id"])
                if aid not in seen_att_ids:
                    att_records.append(dict(r))
                    seen_att_ids.add(aid)

        # Also include any attendance rows in this period that have stored visual evidence
        if period:
            ev_att_rows = conn.execute(
                """
                SELECT DISTINCT a.*
                FROM v_attendance_daily a
                JOIN attendance_evidence ev ON ev.attendance_id = a.id
                WHERE a.employee_id = ? AND a.period = ?
                ORDER BY a.work_date DESC
                LIMIT 10
                """,
                (emp_id, period),
            ).fetchall()
            for r in ev_att_rows:
                aid = int(r["id"])
                if aid not in seen_att_ids:
                    att_records.append(dict(r))
                    seen_att_ids.add(aid)

    evidence_items: List[Dict[str, Any]] = []
    for rec in att_records:
        raw = conn.execute("SELECT check_in,check_out,source,status FROM attendance WHERE id=?", (rec['id'],)).fetchone()
        if raw:
            rec.update(dict(raw))
        evs = list_evidence_for_attendance(
            conn,
            attendance_id=int(rec["id"]),
            actor=actor,
            issue_signed_urls=True,
            ip_address=ip_address,
        )
        for ev in evs:
            ev["work_date"] = str(rec["work_date"])[:10]
            ev["check_in"] = rec.get("check_in")
            ev["check_out"] = rec.get("check_out")
            ev["employee_name"] = rec.get("full_name")
            ev["department_name"] = rec.get("department_name")
            evidence_items.append(ev)

    return {
        "anomaly_id": anomaly_id,
        "attendance_records": att_records,
        "evidence": evidence_items,
    }


def list_attendance_review_audit_history(
    conn: Any,
    *,
    actor: AuthenticatedUser,
    category: str = "all",
    anomaly_id: Optional[int] = None,
    attendance_id: Optional[int] = None,
    limit: int = 100,
) -> Dict[str, Any]:
    """Return immutable Attendance Evidence & Review audit history scoped by RBAC role."""
    if actor.role == RoleEnum.employee:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Nhân viên không có quyền xem nhật ký kiểm toán xem xét của bộ phận Nhân sự.",
        )

    clauses: List[str] = ["1=1"]
    params: List[Any] = []

    if category == "review":
        clauses.append(
            "l.action IN ('review_status_updated', 'internal_note_added', 'reviewer_assigned', 'explanation_requested', 'explanation_submitted', 'attendance_edit_blocked')"
        )
    elif category == "evidence":
        clauses.append(
            "l.action IN ('evidence_viewed', 'evidence_signed_url_issued', 'evidence_retention_purged')"
        )

    if anomaly_id is not None:
        clauses.append("l.anomaly_id = ?")
        params.append(anomaly_id)
    if attendance_id is not None:
        clauses.append("l.attendance_id = ?")
        params.append(attendance_id)

    # Department managers only see audit events belonging to their own department
    if actor.role == RoleEnum.manager:
        clauses.append(
            "(COALESCE(an.department_id, att_emp.department_id, ev_emp.department_id) = ?)"
        )
        params.append(actor.department_id)

    where_sql = " AND ".join(clauses)
    lim = max(1, min(limit, 300))

    rows = conn.execute(
        f"""
        SELECT
            l.audit_id,
            l.actor_user_id,
            u.username AS actor_username,
            COALESCE(actor_emp.full_name, u.username, l.actor_user_id) AS actor_name,
            l.actor_role,
            l.action,
            l.anomaly_id,
            an.rule_code,
            l.attendance_id,
            a.work_date,
            COALESCE(a.employee_id, an.employee_id, ev.employee_id) AS target_employee_id,
            COALESCE(att_emp.full_name, an_emp.full_name, ev_emp.full_name) AS target_employee_name,
            l.evidence_id,
            l.previous_status,
            l.new_status,
            l.note,
            l.metadata_json,
            l.ip_address,
            l.created_at
        FROM attendance_review_audit_logs l
        LEFT JOIN users u ON u.user_id = l.actor_user_id
        LEFT JOIN employees actor_emp ON actor_emp.employee_id = u.employee_id
        LEFT JOIN anomalies an ON an.anomaly_id = l.anomaly_id
        LEFT JOIN employees an_emp ON an_emp.employee_id = an.employee_id
        LEFT JOIN attendance a ON a.id = l.attendance_id
        LEFT JOIN employees att_emp ON att_emp.employee_id = a.employee_id
        LEFT JOIN attendance_evidence ev ON ev.evidence_id = l.evidence_id
        LEFT JOIN employees ev_emp ON ev_emp.employee_id = ev.employee_id
        WHERE {where_sql}
        ORDER BY l.audit_id DESC
        LIMIT ?
        """,
        [*params, lim],
    ).fetchall()

    items: List[Dict[str, Any]] = []
    for r in rows:
        d = dict(r)
        raw_meta = d.get("metadata_json")
        if isinstance(raw_meta, str):
            try:
                d["metadata"] = json.loads(raw_meta)
            except Exception:
                d["metadata"] = {}
        elif isinstance(raw_meta, dict):
            d["metadata"] = raw_meta
        else:
            d["metadata"] = {}
        d.pop("metadata_json", None)
        d["created_at"] = str(d["created_at"])
        if d.get("work_date") is not None:
            d["work_date"] = str(d["work_date"])[:10]
        items.append(d)

    return {"total": len(items), "items": items}
