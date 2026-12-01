from __future__ import annotations

import datetime
import logging
import re
import sqlite3
import time
import uuid
from typing import Any, Dict, List, Optional, Tuple

from fastapi import HTTPException, status

from app.core.config import settings
from app.core.permissions import PRIVILEGED_SYSTEM_ROLES
from app.core.security import (
    AuthenticatedUser,
    sync_user_role_mapping,
    write_activity_log,
)
from app.db.connection import is_postgres_connection
from app.services.supabase_auth_service import (
    SupabaseAuthConfigError,
    SupabaseAuthError,
    SupabaseAuthUser,
    get_supabase_auth_service,
    sanitize_auth_error,
)

logger = logging.getLogger(__name__)

_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")


def normalize_email(raw: Optional[str]) -> Optional[str]:
    if raw is None:
        return None
    cleaned = str(raw).strip().lower()
    return cleaned or None


def is_valid_email(email: Optional[str]) -> bool:
    if not email:
        return False
    return bool(_EMAIL_RE.match(email.strip().lower()))


def _utc_now() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


def _fmt_ts(dt: datetime.datetime) -> str:
    return dt.astimezone(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _parse_ts(val: Any) -> Optional[datetime.datetime]:
    if val is None:
        return None
    if isinstance(val, datetime.datetime):
        return val if val.tzinfo else val.replace(tzinfo=datetime.timezone.utc)
    text = str(val).strip()
    if not text:
        return None
    try:
        normalized = text.replace("Z", "+00:00")
        dt = datetime.datetime.fromisoformat(normalized)
        return dt if dt.tzinfo else dt.replace(tzinfo=datetime.timezone.utc)
    except Exception:
        return None


def _iso_or_none(val: Any) -> Optional[str]:
    if val is None:
        return None
    if hasattr(val, "isoformat"):
        return val.isoformat()
    return str(val)


def sync_expired_invitations(conn: sqlite3.Connection, user_id: Optional[str] = None) -> int:
    """Mark overdue pending invitations as 'expired' and align `users.auth_status = 'invite_expired'`."""
    now = _utc_now()
    now_str = _fmt_ts(now)
    sql = """
        SELECT invitation_id, user_id, expires_at
        FROM account_invitations
        WHERE invitation_status = 'pending' AND expires_at IS NOT NULL
    """
    params: List[Any] = []
    if user_id:
        sql += " AND user_id = ?"
        params.append(user_id)
    try:
        rows = conn.execute(sql, params).fetchall()
    except Exception:
        if is_postgres_connection(conn):
            conn.rollback()
        return 0

    expired_inv_ids: List[Any] = []
    expired_user_ids: set[str] = set()
    for row in rows:
        exp_dt = _parse_ts(row["expires_at"])
        if exp_dt is not None and exp_dt < now:
            expired_inv_ids.append(row["invitation_id"])
            expired_user_ids.add(str(row["user_id"]))

    if not expired_inv_ids:
        return 0

    for inv_id in expired_inv_ids:
        conn.execute(
            """
            UPDATE account_invitations
            SET invitation_status = 'expired', updated_at = ?
            WHERE invitation_id = ? AND invitation_status = 'pending'
            """,
            (now_str, inv_id),
        )
    for uid in expired_user_ids:
        conn.execute(
            """
            UPDATE users
            SET auth_status = 'invite_expired'
            WHERE user_id = ? AND auth_status = 'invitation_pending'
            """,
            (uid,),
        )
    conn.commit()
    return len(expired_inv_ids)


def _fetch_account_target(conn: sqlite3.Connection, user_id: str) -> Optional[Dict[str, Any]]:
    row = conn.execute(
        """
        SELECT
            u.user_id,
            u.username,
            u.password_hash,
            u.employee_id,
            u.is_active,
            u.must_change_password,
            u.auth_user_id,
            u.auth_status,
            u.invited_at,
            u.invite_expires_at,
            u.activated_at,
            u.auth_last_error,
            u.legacy_login_disabled_at,
            e.full_name,
            e.department_id,
            e.position,
            e.role,
            e.employment_status,
            e.email AS employee_email
        FROM users u
        JOIN employees e ON e.employee_id = u.employee_id
        WHERE u.user_id = ?
        """,
        (user_id,),
    ).fetchone()
    return dict(row) if row is not None else None


def _assert_actor_can_manage_target_role(actor: AuthenticatedUser, target_role: str) -> None:
    is_system_admin = actor.has_permission("account.manage")
    if not is_system_admin and target_role in PRIVILEGED_SYSTEM_ROLES:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Nhân sự (HR) không có quyền thao tác lời mời hoặc cấu hình tài khoản Admin/Executive.",
        )


def _latest_invitation_for_user(conn: sqlite3.Connection, user_id: str) -> Optional[Dict[str, Any]]:
    row = conn.execute(
        """
        SELECT invitation_id, user_id, auth_user_id, email, invitation_status, invited_by,
               sent_at, expires_at, accepted_at, revoked_at, resend_count, last_error, created_at, updated_at
        FROM account_invitations
        WHERE user_id = ?
        ORDER BY invitation_id DESC
        LIMIT 1
        """,
        (user_id,),
    ).fetchone()
    if not row:
        return None
    data = dict(row)
    for k in ("sent_at", "expires_at", "accepted_at", "revoked_at", "created_at", "updated_at"):
        data[k] = _iso_or_none(data.get(k))
    if data.get("auth_user_id"):
        data["auth_user_id"] = str(data["auth_user_id"])
    return data


def _record_invitation_failure(
    conn: sqlite3.Connection,
    *,
    actor: AuthenticatedUser,
    user_id: str,
    auth_user_id: Optional[str],
    email: str,
    safe_error: str,
    error_code: str,
    preserve_status_if_active: bool = True,
) -> Dict[str, Any]:
    now_str = _fmt_ts(_utc_now())
    if preserve_status_if_active:
        conn.execute(
            """
            UPDATE users
            SET auth_status = CASE WHEN auth_status = 'active' THEN auth_status ELSE 'invite_failed' END,
                auth_last_error = ?
            WHERE user_id = ?
            """,
            (safe_error, user_id),
        )
    else:
        conn.execute(
            "UPDATE users SET auth_status = 'invite_failed', auth_last_error = ? WHERE user_id = ?",
            (safe_error, user_id),
        )

    prev = _latest_invitation_for_user(conn, user_id)
    prev_resend = int(prev["resend_count"]) if prev else 0
    cur = conn.execute(
        """
        INSERT INTO account_invitations (
            user_id, auth_user_id, email, invitation_status, invited_by,
            sent_at, expires_at, resend_count, last_error, created_at, updated_at
        ) VALUES (?, ?, ?, 'failed', ?, NULL, NULL, ?, ?, ?, ?)
        """,
        (user_id, auth_user_id, email, actor.user_id, prev_resend, safe_error, now_str, now_str),
    )
    inv_id = cur.lastrowid
    write_activity_log(
        conn,
        actor_user_id=actor.user_id,
        action="account_invitation_failed",
        entity_type="user",
        entity_id=user_id,
        after_obj={
            "email": email,
            "error_code": error_code,
            "error": safe_error,
            "invitation_id": inv_id,
        },
    )
    conn.commit()
    return {
        "sent": False,
        "status": "failed",
        "auth_status": "invite_failed",
        "error_code": error_code,
        "error": safe_error,
        "invitation_id": inv_id,
        "email": email,
    }


def send_account_invitation(
    conn: sqlite3.Connection,
    *,
    actor: AuthenticatedUser,
    user_id: str,
    is_resend: bool = False,
    redirect_to: Optional[str] = None,
    raise_on_provider_error: bool = True,
) -> Dict[str, Any]:
    """Create/resend a Supabase Auth invitation for an existing `public.users` record.

    Safety invariants:
    - Never deletes employee or `public.users` on Supabase failure.
    - Never auto-links an existing unlinked `auth.users` account solely by email.
    - Never resends an invitation for an already confirmed/active account.
    - Never stores passwords or logs secrets/tokens/action_links.
    """
    sync_expired_invitations(conn, user_id=user_id)
    target = _fetch_account_target(conn, user_id)
    if not target:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy tài khoản.")

    _assert_actor_can_manage_target_role(actor, target["role"])

    if int(target["is_active"]) != 1 or target["employment_status"] != "active":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Không thể gửi lời mời cho tài khoản đã bị khóa hoặc nhân viên đã ngừng hoạt động.",
        )

    current_auth_status = str(target.get("auth_status") or "legacy")
    if current_auth_status == "active":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Tài khoản này đã kích hoạt trên Supabase Auth. Nếu nhân viên quên mật khẩu, hãy dùng chức năng Quên mật khẩu.",
        )

    username_email = normalize_email(target["username"])
    emp_email = normalize_email(target.get("employee_email"))
    if not is_valid_email(username_email):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Email tài khoản không hợp lệ. Vui lòng cập nhật email hợp lệ trước khi gửi lời mời.",
        )
    if emp_email and emp_email != username_email:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Phát hiện lệch email giữa hồ sơ nhân viên ({emp_email}) và tài khoản ({username_email}). Vui lòng đồng bộ qua luồng Đổi email chính thức trước khi gửi lời mời.",
        )

    assert username_email is not None
    sb = get_supabase_auth_service()
    existing_linked_auth_id = str(target["auth_user_id"]) if target.get("auth_user_id") else None

    # 1. Inspect real Supabase Auth state before sending invite
    if existing_linked_auth_id:
        try:
            remote_user = sb.get_user_by_id(existing_linked_auth_id)
        except SupabaseAuthConfigError as exc:
            failure = _record_invitation_failure(
                conn,
                actor=actor,
                user_id=user_id,
                auth_user_id=existing_linked_auth_id,
                email=username_email,
                safe_error=sanitize_auth_error(exc),
                error_code="supabase_not_configured",
            )
            if raise_on_provider_error:
                raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=failure)
            return failure
        except SupabaseAuthError as exc:
            failure = _record_invitation_failure(
                conn,
                actor=actor,
                user_id=user_id,
                auth_user_id=existing_linked_auth_id,
                email=username_email,
                safe_error=exc.safe_message,
                error_code=exc.code,
            )
            if raise_on_provider_error:
                raise HTTPException(status_code=exc.status_code, detail=failure)
            return failure

        if remote_user is not None and remote_user.is_email_confirmed:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Tài khoản trên Supabase Auth đã xác nhận email. Không thể gửi lại lời mời — vui lòng hướng dẫn nhân viên dùng chức năng Quên mật khẩu.",
            )
        if remote_user is None:
            # Stale link (deleted in Supabase Auth) -> clear safely before fresh invite
            conn.execute("UPDATE users SET auth_user_id = NULL WHERE user_id = ?", (user_id,))
            existing_linked_auth_id = None
    else:
        # Check if an unlinked auth.users record already owns this email — NEVER auto-link!
        try:
            unlinked_remote = sb.find_user_by_email(username_email)
        except SupabaseAuthConfigError as exc:
            failure = _record_invitation_failure(
                conn,
                actor=actor,
                user_id=user_id,
                auth_user_id=None,
                email=username_email,
                safe_error=sanitize_auth_error(exc),
                error_code="supabase_not_configured",
            )
            if raise_on_provider_error:
                raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=failure)
            return failure
        except SupabaseAuthError as exc:
            failure = _record_invitation_failure(
                conn,
                actor=actor,
                user_id=user_id,
                auth_user_id=None,
                email=username_email,
                safe_error=exc.safe_message,
                error_code=exc.code,
            )
            if raise_on_provider_error:
                raise HTTPException(status_code=exc.status_code, detail=failure)
            return failure

        if unlinked_remote is not None:
            conflict_msg = (
                f"Email {username_email} đã tồn tại trong Supabase Auth (auth_user_id={unlinked_remote.id}) "
                "nhưng chưa được liên kết với tài khoản này. Hệ thống không tự động gộp theo email để tránh chiếm tài khoản — "
                "Admin cần xác minh thủ công và liên kết hoặc xử lý trên màn hình Di chuyển tài khoản."
            )
            _record_invitation_failure(
                conn,
                actor=actor,
                user_id=user_id,
                auth_user_id=None,
                email=username_email,
                safe_error=conflict_msg,
                error_code="existing_auth_user_conflict",
            )
            detail_payload = {
                "error_code": "existing_auth_user_conflict",
                "message": conflict_msg,
                "existing_auth_user_id": unlinked_remote.id,
                "email_confirmed": unlinked_remote.is_email_confirmed,
            }
            if raise_on_provider_error:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=detail_payload)
            return {"sent": False, "status": "failed", "auth_status": "invite_failed", **detail_payload}

    # 2. Dispatch real Supabase Auth invitation
    target_redirect = redirect_to or settings.get_auth_redirect_url()
    try:
        invited_auth_user = sb.invite_user_by_email(
            username_email,
            redirect_to=target_redirect,
            metadata={
                "employee_id": target["employee_id"],
                "full_name": target["full_name"],
                "department_id": target["department_id"],
            },
        )
    except SupabaseAuthConfigError as exc:
        failure = _record_invitation_failure(
            conn,
            actor=actor,
            user_id=user_id,
            auth_user_id=existing_linked_auth_id,
            email=username_email,
            safe_error=sanitize_auth_error(exc),
            error_code="supabase_not_configured",
        )
        if raise_on_provider_error:
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=failure)
        return failure
    except SupabaseAuthError as exc:
        failure = _record_invitation_failure(
            conn,
            actor=actor,
            user_id=user_id,
            auth_user_id=existing_linked_auth_id,
            email=username_email,
            safe_error=exc.safe_message,
            error_code=exc.code,
        )
        if raise_on_provider_error:
            raise HTTPException(status_code=exc.status_code, detail=failure)
        return failure

    # 3. Verify 1:1 auth_user_id uniqueness before persisting
    conflict_owner = conn.execute(
        "SELECT user_id FROM users WHERE auth_user_id = ? AND user_id != ?",
        (invited_auth_user.id, user_id),
    ).fetchone()
    if conflict_owner:
        err_msg = f"auth_user_id {invited_auth_user.id} đã được liên kết với tài khoản khác ({conflict_owner['user_id']})."
        failure = _record_invitation_failure(
            conn,
            actor=actor,
            user_id=user_id,
            auth_user_id=None,
            email=username_email,
            safe_error=err_msg,
            error_code="auth_user_id_already_linked",
        )
        if raise_on_provider_error:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=failure)
        return failure

    now = _utc_now()
    expires_at = now + datetime.timedelta(seconds=settings.supabase_invite_expiry_seconds)
    now_str = _fmt_ts(now)
    expires_str = _fmt_ts(expires_at)

    conn.execute(
        """
        UPDATE users
        SET auth_user_id = ?,
            auth_status = 'invitation_pending',
            invited_at = ?,
            invite_expires_at = ?,
            auth_last_error = NULL
        WHERE user_id = ?
        """,
        (invited_auth_user.id, now_str, expires_str, user_id),
    )

    latest_inv = _latest_invitation_for_user(conn, user_id)
    if is_resend and latest_inv and latest_inv["invitation_status"] == "pending":
        new_resend_count = int(latest_inv["resend_count"]) + 1
        conn.execute(
            """
            UPDATE account_invitations
            SET auth_user_id = ?,
                invited_by = ?,
                sent_at = ?,
                expires_at = ?,
                resend_count = ?,
                last_error = NULL,
                updated_at = ?
            WHERE invitation_id = ?
            """,
            (
                invited_auth_user.id,
                actor.user_id,
                now_str,
                expires_str,
                new_resend_count,
                now_str,
                latest_inv["invitation_id"],
            ),
        )
        invitation_id = latest_inv["invitation_id"]
    else:
        prev_resend = int(latest_inv["resend_count"]) if latest_inv else 0
        new_resend_count = prev_resend + 1 if (is_resend and latest_inv is not None) else 0
        # Supersede any prior pending rows safely
        conn.execute(
            """
            UPDATE account_invitations
            SET invitation_status = 'revoked', revoked_at = COALESCE(revoked_at, ?), updated_at = ?
            WHERE user_id = ? AND invitation_status = 'pending'
            """,
            (now_str, now_str, user_id),
        )
        cur = conn.execute(
            """
            INSERT INTO account_invitations (
                user_id, auth_user_id, email, invitation_status, invited_by,
                sent_at, expires_at, resend_count, last_error, created_at, updated_at
            ) VALUES (?, ?, ?, 'pending', ?, ?, ?, ?, NULL, ?, ?)
            """,
            (
                user_id,
                invited_auth_user.id,
                username_email,
                actor.user_id,
                now_str,
                expires_str,
                new_resend_count,
                now_str,
                now_str,
            ),
        )
        invitation_id = cur.lastrowid

    sync_user_role_mapping(conn, user_id, target["role"], assigned_by_user_id=actor.user_id)
    write_activity_log(
        conn,
        actor_user_id=actor.user_id,
        action="resend_account_invitation" if is_resend else "send_account_invitation",
        entity_type="user",
        entity_id=user_id,
        before_obj={"auth_status": current_auth_status, "auth_user_id": target.get("auth_user_id")},
        after_obj={
            "auth_status": "invitation_pending",
            "auth_user_id": invited_auth_user.id,
            "email": username_email,
            "invitation_id": invitation_id,
            "resend_count": new_resend_count,
            "expires_at": expires_str,
        },
    )
    conn.commit()

    return {
        "sent": True,
        "status": "pending",
        "auth_status": "invitation_pending",
        "user_id": user_id,
        "employee_id": target["employee_id"],
        "auth_user_id": invited_auth_user.id,
        "email": username_email,
        "invitation_id": invitation_id,
        "sent_at": now_str,
        "expires_at": expires_str,
        "resend_count": new_resend_count,
        "smtp_configured": settings.supabase_smtp_configured,
        "message": "Đã gọi Supabase Auth gửi email lời mời kích hoạt tài khoản.",
    }


def revoke_account_invitation(
    conn: sqlite3.Connection,
    *,
    actor: AuthenticatedUser,
    user_id: str,
    delete_pending_auth_user: bool = True,
    reason: Optional[str] = None,
) -> Dict[str, Any]:
    """Revoke a pending invitation safely without deleting employee or `public.users`."""
    sync_expired_invitations(conn, user_id=user_id)
    target = _fetch_account_target(conn, user_id)
    if not target:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy tài khoản.")

    _assert_actor_can_manage_target_role(actor, target["role"])

    current_auth_status = str(target.get("auth_status") or "legacy")
    if current_auth_status == "active":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Không thể thu hồi lời mời của tài khoản đã kích hoạt. Hãy dùng chức năng Khóa tài khoản nếu cần ngừng truy cập.",
        )

    now_str = _fmt_ts(_utc_now())
    deleted_remote_auth = False
    auth_user_id = str(target["auth_user_id"]) if target.get("auth_user_id") else None

    if delete_pending_auth_user and auth_user_id:
        sb = get_supabase_auth_service()
        if sb.is_admin_configured():
            remote = sb.get_user_by_id(auth_user_id)
            if remote is not None and remote.is_email_confirmed:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="User trên Supabase Auth đã xác nhận email, không thể xóa pending auth user.",
                )
            if remote is not None:
                sb.delete_user(auth_user_id, should_soft_delete=False)
                deleted_remote_auth = True
            auth_user_id = None

    has_legacy_pwd = bool(target.get("password_hash")) and target.get("legacy_login_disabled_at") is None
    if int(target["is_active"]) != 1:
        next_status = "disabled"
    elif has_legacy_pwd:
        next_status = "legacy"
    else:
        next_status = "invite_expired"

    conn.execute(
        """
        UPDATE users
        SET auth_user_id = ?,
            auth_status = ?,
            invite_expires_at = NULL,
            auth_last_error = NULL
        WHERE user_id = ?
        """,
        (auth_user_id, next_status, user_id),
    )
    conn.execute(
        """
        UPDATE account_invitations
        SET invitation_status = 'revoked',
            revoked_at = ?,
            last_error = COALESCE(?, last_error),
            updated_at = ?
        WHERE user_id = ? AND invitation_status = 'pending'
        """,
        (now_str, reason, now_str, user_id),
    )
    write_activity_log(
        conn,
        actor_user_id=actor.user_id,
        action="revoke_account_invitation",
        entity_type="user",
        entity_id=user_id,
        before_obj={"auth_status": current_auth_status, "auth_user_id": target.get("auth_user_id")},
        after_obj={
            "auth_status": next_status,
            "auth_user_id": auth_user_id,
            "deleted_pending_auth_user": deleted_remote_auth,
            "reason": reason,
        },
    )
    conn.commit()
    return {
        "status": "ok",
        "user_id": user_id,
        "auth_status": next_status,
        "deleted_pending_auth_user": deleted_remote_auth,
        "message": "Đã thu hồi lời mời kích hoạt tài khoản.",
    }


def list_account_invitations_history(
    conn: sqlite3.Connection,
    *,
    actor: AuthenticatedUser,
    user_id: str,
) -> Dict[str, Any]:
    sync_expired_invitations(conn, user_id=user_id)
    target = _fetch_account_target(conn, user_id)
    if not target:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy tài khoản.")
    _assert_actor_can_manage_target_role(actor, target["role"])

    rows = conn.execute(
        """
        SELECT
            ai.invitation_id,
            ai.user_id,
            ai.auth_user_id,
            ai.email,
            ai.invitation_status,
            ai.invited_by,
            inviter.username AS invited_by_username,
            ai.sent_at,
            ai.expires_at,
            ai.accepted_at,
            ai.revoked_at,
            ai.resend_count,
            ai.last_error,
            ai.created_at,
            ai.updated_at
        FROM account_invitations ai
        LEFT JOIN users inviter ON inviter.user_id = ai.invited_by
        WHERE ai.user_id = ?
        ORDER BY ai.invitation_id DESC
        LIMIT 50
        """,
        (user_id,),
    ).fetchall()

    items = []
    for r in rows:
        item = dict(r)
        if item.get("auth_user_id"):
            item["auth_user_id"] = str(item["auth_user_id"])
        for ts_col in ("sent_at", "expires_at", "accepted_at", "revoked_at", "created_at", "updated_at"):
            item[ts_col] = _iso_or_none(item.get(ts_col))
        items.append(item)

    return {
        "user_id": user_id,
        "employee_id": target["employee_id"],
        "auth_status": target["auth_status"],
        "auth_user_id": str(target["auth_user_id"]) if target.get("auth_user_id") else None,
        "total": len(items),
        "items": items,
    }


def link_existing_auth_user(
    conn: sqlite3.Connection,
    *,
    actor: AuthenticatedUser,
    user_id: str,
    auth_user_id: str,
    confirm_identity_verified: bool,
) -> Dict[str, Any]:
    """Admin-only manual linking of a verified existing `auth.users` ID to a `public.users` account."""
    if not actor.has_permission("account.manage"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Chỉ Quản trị viên hệ thống (Admin) mới được phép liên kết thủ công tài khoản Supabase Auth.",
        )
    if not confirm_identity_verified:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Admin bắt buộc phải xác nhận đã kiểm tra danh tính nhân viên (confirm_identity_verified=true).",
        )
    try:
        normalized_auth_id = str(uuid.UUID(auth_user_id.strip()))
    except Exception:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="auth_user_id không phải định dạng UUID hợp lệ.")

    target = _fetch_account_target(conn, user_id)
    if not target:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy tài khoản.")

    if target.get("auth_user_id") and str(target["auth_user_id"]) != normalized_auth_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Tài khoản này đã được liên kết với một auth_user_id khác.",
        )

    other = conn.execute(
        "SELECT user_id FROM users WHERE auth_user_id = ? AND user_id != ?",
        (normalized_auth_id, user_id),
    ).fetchone()
    if other:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"auth_user_id này đã được liên kết với tài khoản {other['user_id']}.",
        )

    sb = get_supabase_auth_service()
    remote = sb.get_user_by_id(normalized_auth_id)
    if remote is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy auth_user_id tương ứng trong Supabase Auth.",
        )

    username_email = normalize_email(target["username"])
    remote_email = normalize_email(remote.email)
    if not remote_email or remote_email != username_email:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Email trên Supabase Auth ({remote_email}) không khớp với tài khoản nội bộ ({username_email}).",
        )

    now_str = _fmt_ts(_utc_now())
    next_status = "active" if remote.is_email_confirmed else "invitation_pending"
    conn.execute(
        """
        UPDATE users
        SET auth_user_id = ?,
            auth_status = ?,
            activated_at = CASE WHEN ? = 'active' THEN COALESCE(activated_at, ?) ELSE activated_at END,
            legacy_login_disabled_at = CASE WHEN ? = 'active' THEN COALESCE(legacy_login_disabled_at, ?) ELSE legacy_login_disabled_at END,
            auth_last_error = NULL
        WHERE user_id = ?
        """,
        (normalized_auth_id, next_status, next_status, now_str, next_status, now_str, user_id),
    )
    sync_user_role_mapping(conn, user_id, target["role"], assigned_by_user_id=actor.user_id)
    write_activity_log(
        conn,
        actor_user_id=actor.user_id,
        action="link_existing_auth_user",
        entity_type="user",
        entity_id=user_id,
        before_obj={"auth_user_id": target.get("auth_user_id"), "auth_status": target.get("auth_status")},
        after_obj={
            "auth_user_id": normalized_auth_id,
            "auth_status": next_status,
            "email_confirmed": remote.is_email_confirmed,
        },
    )
    conn.commit()
    return {
        "status": "ok",
        "user_id": user_id,
        "auth_user_id": normalized_auth_id,
        "auth_status": next_status,
        "message": "Đã liên kết thủ công tài khoản Supabase Auth thành công.",
    }


def change_account_email(
    conn: sqlite3.Connection,
    *,
    actor: AuthenticatedUser,
    user_id: str,
    new_email: str,
    sync_supabase_auth: bool = True,
) -> Dict[str, Any]:
    """Explicit, audited email change workflow keeping `employees.email`, `users.username`, and `auth.users.email` aligned."""
    normalized = normalize_email(new_email)
    if not is_valid_email(normalized):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Địa chỉ email mới không hợp lệ.")
    assert normalized is not None

    target = _fetch_account_target(conn, user_id)
    if not target:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy tài khoản.")
    _assert_actor_can_manage_target_role(actor, target["role"])

    dup_user = conn.execute(
        "SELECT user_id FROM users WHERE LOWER(username) = ? AND user_id != ?",
        (normalized, user_id),
    ).fetchone()
    if dup_user:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Email {normalized} đã được sử dụng bởi tài khoản {dup_user['user_id']}.",
        )
    dup_emp = conn.execute(
        "SELECT employee_id FROM employees WHERE LOWER(email) = ? AND employee_id != ?",
        (normalized, target["employee_id"]),
    ).fetchone()
    if dup_emp:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Email {normalized} đã thuộc hồ sơ nhân viên {dup_emp['employee_id']}.",
        )

    supabase_synced = False
    auth_user_id = str(target["auth_user_id"]) if target.get("auth_user_id") else None
    if auth_user_id and sync_supabase_auth:
        sb = get_supabase_auth_service()
        if not sb.is_admin_configured():
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Tài khoản đã liên kết Supabase Auth nhưng Backend chưa cấu hình SUPABASE_SECRET_KEY để đồng bộ email.",
            )
        # Do NOT force email_confirm=True — require verification of the new email address!
        sb.update_user_by_id(auth_user_id, {"email": normalized, "email_confirm": False})
        supabase_synced = True

    old_username = target["username"]
    old_emp_email = target.get("employee_email")
    conn.execute("UPDATE users SET username = ? WHERE user_id = ?", (normalized, user_id))
    conn.execute("UPDATE employees SET email = ? WHERE employee_id = ?", (normalized, target["employee_id"]))

    write_activity_log(
        conn,
        actor_user_id=actor.user_id,
        action="change_account_email",
        entity_type="user",
        entity_id=user_id,
        before_obj={"username": old_username, "employee_email": old_emp_email},
        after_obj={
            "username": normalized,
            "employee_email": normalized,
            "supabase_synced": supabase_synced,
            "requires_email_verification": supabase_synced,
        },
    )
    conn.commit()
    return {
        "status": "ok",
        "user_id": user_id,
        "employee_id": target["employee_id"],
        "old_email": old_username,
        "new_email": normalized,
        "supabase_synced": supabase_synced,
        "message": (
            "Đã cập nhật email và yêu cầu xác minh email mới trên Supabase Auth."
            if supabase_synced
            else "Đã đồng bộ email giữa hồ sơ nhân viên và tài khoản nội bộ."
        ),
    }


def create_account_for_employee_and_invite(
    conn: sqlite3.Connection,
    *,
    actor: AuthenticatedUser,
    employee_id: str,
    send_invite: bool = True,
    raise_on_provider_error: bool = False,
) -> Dict[str, Any]:
    """Create a passwordless `public.users` record for an unlinked employee and optionally send Supabase invite."""
    emp = conn.execute(
        """
        SELECT employee_id, full_name, department_id, role, employment_status, email
        FROM employees
        WHERE employee_id = ?
        """,
        (employee_id,),
    ).fetchone()
    if not emp:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy nhân viên.")

    _assert_actor_can_manage_target_role(actor, emp["role"])

    if emp["employment_status"] != "active":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Không thể tạo tài khoản cho nhân viên không còn hoạt động.",
        )

    existing_user = conn.execute(
        "SELECT user_id FROM users WHERE employee_id = ?",
        (employee_id,),
    ).fetchone()
    if existing_user:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Nhân viên {employee_id} đã có tài khoản ({existing_user['user_id']}).",
        )

    email = normalize_email(emp["email"])
    if not is_valid_email(email):
        return {
            "account_created": False,
            "status": "no_email",
            "message": "Nhân viên chưa có email hợp lệ nên chưa thể tạo tài khoản và gửi lời mời Supabase Auth.",
        }
    assert email is not None

    dup_username = conn.execute(
        "SELECT user_id FROM users WHERE LOWER(username) = ?",
        (email,),
    ).fetchone()
    if dup_username:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Email {email} đã thuộc tài khoản đăng nhập {dup_username['user_id']}.",
        )

    user_id = f"USR-{uuid.uuid4().hex[:8].upper()}"
    conn.execute(
        """
        INSERT INTO users (
            user_id, username, password_hash, employee_id, is_active,
            must_change_password, auth_status
        ) VALUES (?, ?, NULL, ?, 1, 0, 'invitation_pending')
        """,
        (user_id, email, employee_id),
    )
    sync_user_role_mapping(conn, user_id, emp["role"], assigned_by_user_id=actor.user_id)
    write_activity_log(
        conn,
        actor_user_id=actor.user_id,
        action="create_account",
        entity_type="user",
        entity_id=user_id,
        after_obj={
            "username": email,
            "employee_id": employee_id,
            "role": emp["role"],
            "auth_mode": "supabase_invite",
            "password_stored_locally": False,
        },
    )
    conn.commit()

    invitation_result: Optional[Dict[str, Any]] = None
    if send_invite:
        invitation_result = send_account_invitation(
            conn,
            actor=actor,
            user_id=user_id,
            is_resend=False,
            raise_on_provider_error=raise_on_provider_error,
        )

    return {
        "account_created": True,
        "user_id": user_id,
        "username": email,
        "employee_id": employee_id,
        "role": emp["role"],
        "auth_status": invitation_result.get("auth_status", "invitation_pending") if invitation_result else "invitation_pending",
        "invitation": invitation_result,
    }


def build_migration_dry_run(conn: sqlite3.Connection) -> Dict[str, Any]:
    """Audit all `public.users`, `public.employees`, and `auth.users` WITHOUT sending any email or mutating auth."""
    sync_expired_invitations(conn)

    user_rows = conn.execute(
        """
        SELECT
            u.user_id,
            u.username,
            u.employee_id,
            u.is_active,
            u.auth_user_id,
            u.auth_status,
            u.invited_at,
            u.invite_expires_at,
            u.activated_at,
            u.auth_last_error,
            u.last_login_at,
            e.full_name,
            e.department_id,
            d.name AS department_name,
            e.role,
            e.employment_status,
            e.email AS employee_email
        FROM users u
        JOIN employees e ON e.employee_id = u.employee_id
        JOIN departments d ON d.department_id = e.department_id
        ORDER BY u.user_id
        """
    ).fetchall()

    emp_rows = conn.execute(
        """
        SELECT
            e.employee_id,
            e.full_name,
            e.department_id,
            d.name AS department_name,
            e.role,
            e.employment_status,
            e.email,
            u.user_id
        FROM employees e
        JOIN departments d ON d.department_id = e.department_id
        LEFT JOIN users u ON u.employee_id = e.employee_id
        ORDER BY e.employee_id
        """
    ).fetchall()

    # Latest invitation per user
    latest_inv_map: Dict[str, Dict[str, Any]] = {}
    for inv in conn.execute(
        """
        SELECT invitation_id, user_id, invitation_status, sent_at, expires_at, accepted_at, revoked_at, resend_count, last_error
        FROM account_invitations
        ORDER BY invitation_id DESC
        """
    ).fetchall():
        uid = str(inv["user_id"])
        if uid not in latest_inv_map:
            d_inv = dict(inv)
            for k in ("sent_at", "expires_at", "accepted_at", "revoked_at"):
                d_inv[k] = _iso_or_none(d_inv.get(k))
            latest_inv_map[uid] = d_inv

    # Inspect remote Supabase Auth users read-only (zero emails sent)
    sb = get_supabase_auth_service()
    supabase_admin_configured = sb.is_admin_configured()
    supabase_admin_reachable = False
    supabase_admin_error: Optional[str] = None
    remote_users: List[SupabaseAuthUser] = []
    if supabase_admin_configured:
        try:
            remote_users = sb.list_all_users()
            supabase_admin_reachable = True
        except Exception as exc:
            supabase_admin_error = sanitize_auth_error(exc)

    remote_by_email: Dict[str, SupabaseAuthUser] = {}
    remote_by_id: Dict[str, SupabaseAuthUser] = {}
    for ru in remote_users:
        remote_by_id[ru.id] = ru
        if ru.email:
            remote_by_email[ru.email.strip().lower()] = ru

    # Detect duplicate emails across public.users
    email_counts: Dict[str, int] = {}
    linked_auth_ids: set[str] = set()
    for r in user_rows:
        em = normalize_email(r["username"])
        if em:
            email_counts[em] = email_counts.get(em, 0) + 1
        if r["auth_user_id"]:
            linked_auth_ids.add(str(r["auth_user_id"]))

    accounts_report: List[Dict[str, Any]] = []
    counts = {
        "total_users": len(user_rows),
        "total_employees": len(emp_rows),
        "linked_active_count": 0,
        "invitation_pending_count": 0,
        "invite_failed_count": 0,
        "invite_expired_count": 0,
        "legacy_count": 0,
        "disabled_count": 0,
        "eligible_for_invite_count": 0,
        "missing_email_count": 0,
        "invalid_email_count": 0,
        "duplicate_email_count": 0,
        "email_mismatch_count": 0,
        "existing_unlinked_auth_users_count": 0,
        "ineligible_count": 0,
    }

    for r in user_rows:
        auth_status = str(r["auth_status"] or "legacy")
        username_email = normalize_email(r["username"])
        emp_email = normalize_email(r["employee_email"])
        auth_uid = str(r["auth_user_id"]) if r["auth_user_id"] else None
        is_active = int(r["is_active"]) == 1 and r["employment_status"] == "active"

        if auth_status == "active":
            counts["linked_active_count"] += 1
        elif auth_status == "invitation_pending":
            counts["invitation_pending_count"] += 1
        elif auth_status == "invite_failed":
            counts["invite_failed_count"] += 1
        elif auth_status == "invite_expired":
            counts["invite_expired_count"] += 1
        elif auth_status == "disabled":
            counts["disabled_count"] += 1
        else:
            counts["legacy_count"] += 1

        issues: List[str] = []
        existing_unlinked_auth: Optional[SupabaseAuthUser] = None

        if not username_email:
            issues.append("missing_email")
            counts["missing_email_count"] += 1
        elif not is_valid_email(username_email):
            issues.append("invalid_email")
            counts["invalid_email_count"] += 1

        if username_email and email_counts.get(username_email, 0) > 1:
            issues.append("duplicate_email")
            counts["duplicate_email_count"] += 1

        if emp_email and username_email and emp_email != username_email:
            issues.append("email_mismatch")
            counts["email_mismatch_count"] += 1

        if not auth_uid and username_email and username_email in remote_by_email:
            existing_unlinked_auth = remote_by_email[username_email]
            issues.append("existing_auth_user_conflict")
            counts["existing_unlinked_auth_users_count"] += 1

        if not is_active or auth_status == "disabled":
            issues.append("inactive_or_disabled")

        if auth_status == "active":
            eligibility = "already_active"
        elif issues:
            if "existing_auth_user_conflict" in issues:
                eligibility = "conflict_existing_auth_user"
            elif "email_mismatch" in issues:
                eligibility = "email_mismatch"
            elif "duplicate_email" in issues:
                eligibility = "duplicate_email"
            elif "missing_email" in issues or "invalid_email" in issues:
                eligibility = "invalid_email"
            else:
                eligibility = "disabled_or_inactive"
            counts["ineligible_count"] += 1
        elif auth_status == "invitation_pending":
            eligibility = "invitation_pending"
        else:
            eligibility = "eligible"
            counts["eligible_for_invite_count"] += 1

        accounts_report.append(
            {
                "user_id": r["user_id"],
                "employee_id": r["employee_id"],
                "full_name": r["full_name"],
                "department_name": r["department_name"],
                "role": r["role"],
                "username": r["username"],
                "employee_email": r["employee_email"],
                "is_active": int(r["is_active"]) == 1,
                "employment_status": r["employment_status"],
                "auth_user_id": auth_uid,
                "auth_status": auth_status,
                "auth_provider": "supabase" if auth_status == "active" else "legacy",
                "invited_at": _iso_or_none(r["invited_at"]),
                "invite_expires_at": _iso_or_none(r["invite_expires_at"]),
                "activated_at": _iso_or_none(r["activated_at"]),
                "auth_last_error": r["auth_last_error"],
                "last_login_at": _iso_or_none(r["last_login_at"]),
                "eligibility": eligibility,
                "issues": issues,
                "existing_auth_user_id": existing_unlinked_auth.id if existing_unlinked_auth else None,
                "existing_auth_email_confirmed": existing_unlinked_auth.is_email_confirmed if existing_unlinked_auth else None,
                "latest_invitation": latest_inv_map.get(r["user_id"]),
            }
        )

    unlinked_employees: List[Dict[str, Any]] = []
    for er in emp_rows:
        if er["user_id"] is None:
            em = normalize_email(er["email"])
            emp_issues: List[str] = []
            if not em:
                emp_issues.append("missing_email")
            elif not is_valid_email(em):
                emp_issues.append("invalid_email")
            if er["employment_status"] != "active":
                emp_issues.append("inactive_employee")
            unlinked_employees.append(
                {
                    "employee_id": er["employee_id"],
                    "full_name": er["full_name"],
                    "department_name": er["department_name"],
                    "role": er["role"],
                    "employment_status": er["employment_status"],
                    "email": er["email"],
                    "eligible_for_account_creation": len(emp_issues) == 0,
                    "issues": emp_issues,
                }
            )

    orphan_auth_users = [
        ru.to_safe_dict() for ru in remote_users if ru.id not in linked_auth_ids
    ]

    return {
        "dry_run": True,
        "emails_sent": 0,
        "summary": {
            **counts,
            "unlinked_employees_count": len(unlinked_employees),
            "orphan_auth_users_count": len(orphan_auth_users),
            "supabase_auth_enabled": settings.supabase_auth_enabled,
            "supabase_admin_configured": supabase_admin_configured,
            "supabase_admin_reachable": supabase_admin_reachable,
            "supabase_admin_error": supabase_admin_error,
            "smtp_configured": settings.supabase_smtp_configured,
            "auth_migration_mode": settings.auth_migration_mode,
        },
        "accounts": accounts_report,
        "unlinked_employees": unlinked_employees,
        "orphan_auth_users": orphan_auth_users,
    }


def execute_bulk_migration_invites(
    conn: sqlite3.Connection,
    *,
    actor: AuthenticatedUser,
    user_ids: List[str],
    confirm: bool,
    max_batch_size: int = 25,
    delay_ms: int = 150,
) -> Dict[str, Any]:
    """Send Supabase Auth invitations in controlled batches with explicit confirmation & rate-limit protection."""
    if not actor.has_permission("account.manage"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Chỉ Quản trị viên hệ thống (Admin) mới được phép chạy gửi lời mời di chuyển hàng loạt.",
        )

    dedup_ids: List[str] = []
    seen: set[str] = set()
    for uid in user_ids:
        cleaned = str(uid).strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            dedup_ids.append(cleaned)

    if not dedup_ids:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Danh sách tài khoản cần gửi lời mời đang trống.")

    if len(dedup_ids) > max_batch_size:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Mỗi đợt gửi hàng loạt tối đa {max_batch_size} tài khoản để tránh chạm giới hạn tốc độ gửi email (rate limit).",
        )

    dry_run = build_migration_dry_run(conn)
    account_map = {a["user_id"]: a for a in dry_run["accounts"]}

    preview_items: List[Dict[str, Any]] = []
    eligible_targets: List[str] = []
    skipped_items: List[Dict[str, Any]] = []
    for uid in dedup_ids:
        acc = account_map.get(uid)
        if not acc:
            skipped_items.append({"user_id": uid, "status": "skipped", "reason": "not_found"})
            continue
        if acc["eligibility"] not in ("eligible", "invitation_pending"):
            skipped_items.append(
                {
                    "user_id": uid,
                    "email": acc["username"],
                    "status": "skipped",
                    "reason": acc["eligibility"],
                    "issues": acc["issues"],
                }
            )
            continue
        eligible_targets.append(uid)
        preview_items.append(
            {
                "user_id": uid,
                "employee_id": acc["employee_id"],
                "full_name": acc["full_name"],
                "email": acc["username"],
                "role": acc["role"],
                "current_auth_status": acc["auth_status"],
                "action": "resend" if acc["auth_status"] == "invitation_pending" else "invite",
            }
        )

    if not confirm:
        return {
            "confirmed": False,
            "emails_sent": 0,
            "eligible_count": len(eligible_targets),
            "skipped_count": len(skipped_items),
            "smtp_configured": settings.supabase_smtp_configured,
            "preview": preview_items,
            "skipped": skipped_items,
            "message": "Đây là bản xem trước (confirm=false). Chưa có email nào được gửi.",
        }

    results: List[Dict[str, Any]] = list(skipped_items)
    sent_count = 0
    failed_count = 0
    rate_limited_stopped = False

    for idx, uid in enumerate(eligible_targets):
        if idx > 0 and delay_ms > 0:
            time.sleep(min(delay_ms, 2000) / 1000.0)
        acc = account_map[uid]
        is_resend = acc["auth_status"] == "invitation_pending"
        try:
            res = send_account_invitation(
                conn,
                actor=actor,
                user_id=uid,
                is_resend=is_resend,
                raise_on_provider_error=False,
            )
            if res.get("sent"):
                sent_count += 1
                results.append({"user_id": uid, "email": acc["username"], "status": "sent", "invitation_id": res.get("invitation_id")})
            else:
                failed_count += 1
                results.append(
                    {
                        "user_id": uid,
                        "email": acc["username"],
                        "status": "failed",
                        "error_code": res.get("error_code"),
                        "error": res.get("error"),
                    }
                )
                if res.get("error_code") == "rate_limited":
                    rate_limited_stopped = True
                    # Mark remaining accounts as deferred due to rate limit
                    for rem_uid in eligible_targets[idx + 1 :]:
                        rem_acc = account_map[rem_uid]
                        results.append(
                            {
                                "user_id": rem_uid,
                                "email": rem_acc["username"],
                                "status": "deferred_rate_limit",
                                "reason": "Tạm dừng đợt gửi do Supabase Auth báo giới hạn tốc độ (429).",
                            }
                        )
                    break
        except HTTPException as exc:
            failed_count += 1
            results.append(
                {
                    "user_id": uid,
                    "email": acc["username"],
                    "status": "failed",
                    "error": str(exc.detail),
                }
            )

    write_activity_log(
        conn,
        actor_user_id=actor.user_id,
        action="bulk_migration_invite",
        entity_type="user",
        entity_id="BULK",
        after_obj={
            "requested": len(dedup_ids),
            "sent_count": sent_count,
            "failed_count": failed_count,
            "skipped_count": len(skipped_items),
            "rate_limited_stopped": rate_limited_stopped,
        },
    )
    conn.commit()

    return {
        "confirmed": True,
        "emails_sent": sent_count,
        "failed_count": failed_count,
        "skipped_count": len(skipped_items),
        "rate_limited_stopped": rate_limited_stopped,
        "smtp_configured": settings.supabase_smtp_configured,
        "results": results,
    }
