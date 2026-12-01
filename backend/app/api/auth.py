from __future__ import annotations

import datetime
import logging
import re
import sqlite3
from fastapi import APIRouter, Depends, HTTPException, status

from app.api.routes import build_screens
from app.core.config import settings
from app.core.security import (
    AuthenticatedUser,
    create_access_token,
    get_current_user,
    get_db_dependency,
    get_supabase_invitation_user,
    hash_password,
    load_authenticated_user,
    revoke_token,
    sync_user_role_mapping,
    verify_password,
    write_activity_log,
)
from app.db.connection import is_postgres_connection
from app.schemas.auth import (
    AuthPublicConfigResponse,
    ChangePasswordRequest,
    CompleteInvitationResponse,
    ForgotPasswordRequest,
    LoginRequest,
    LoginResponse,
    SelfProfileUpdateRequest,
    UserProfileResponse,
)
from app.services.supabase_auth_service import (
    SupabaseAuthConfigError,
    SupabaseAuthError,
    get_supabase_auth_service,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["auth"])

_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")


def _utc_now_str() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _build_profile_response(conn: sqlite3.Connection, user: AuthenticatedUser) -> UserProfileResponse:
    used_row = conn.execute(
        """
        SELECT COALESCE(SUM(leave_days), 0) AS used_days
        FROM v_leave_requests
        WHERE employee_id = ? AND leave_type = 'annual' AND status = 'approved'
        """,
        (user.employee_id,),
    ).fetchone()
    used_days = round(float(used_row["used_days"]), 4) if used_row else 0.0
    remaining_days = max(0.0, round(user.annual_leave_balance - used_days, 4))

    screens = build_screens(settings.allow_manager_employee_read)
    user_perms = set(user.permissions)
    allowed_screens = []
    for s in screens:
        if s.permission:
            if s.permission in user_perms:
                allowed_screens.append(s.id)
        elif s.any_permissions:
            if any(p in user_perms for p in s.any_permissions):
                allowed_screens.append(s.id)
        elif user.role in s.allowed_roles:
            allowed_screens.append(s.id)

    return UserProfileResponse(
        user_id=user.user_id,
        username=user.username,
        employee_id=user.employee_id,
        full_name=user.full_name,
        role=user.role,
        department_id=user.department_id,
        department_name=user.department_name,
        position=user.position,
        manager_id=user.manager_id,
        manager_name=user.manager_name,
        start_date=user.start_date,
        annual_leave_balance=user.annual_leave_balance,
        used_annual_leave=used_days,
        remaining_annual_leave=remaining_days,
        employment_status=user.employment_status,
        email=user.email,
        phone=user.phone,
        must_change_password=user.must_change_password,
        auth_user_id=user.auth_user_id,
        auth_status=user.auth_status,
        auth_provider=user.auth_provider,
        invited_at=user.invited_at,
        activated_at=user.activated_at,
        permissions=sorted(user_perms),
        allowed_screens=allowed_screens,
    )


@router.get("/auth/config", response_model=AuthPublicConfigResponse)
def get_public_auth_config() -> AuthPublicConfigResponse:
    """Return strictly non-secret frontend auth configuration (NEVER exposes SUPABASE_SECRET_KEY)."""
    sb_url = settings.supabase_url or None
    sb_anon = settings.supabase_anon_key or None
    return AuthPublicConfigResponse(
        supabase_auth_enabled=settings.supabase_auth_enabled,
        auth_migration_mode=settings.auth_migration_mode,
        supabase_url=sb_url,
        supabase_anon_key=sb_anon,
        redirect_url=settings.get_auth_redirect_url(),
        reset_password_redirect_url=settings.get_reset_password_redirect_url(),
        invite_expiry_seconds=settings.supabase_invite_expiry_seconds,
        smtp_configured=settings.supabase_smtp_configured,
        client_ready=bool(settings.supabase_auth_enabled and sb_url and sb_anon),
    )


@router.post("/auth/login", response_model=LoginResponse)
def login(
    payload: LoginRequest,
    conn: sqlite3.Connection = Depends(get_db_dependency),
) -> LoginResponse:
    """Legacy password login — strictly allowed ONLY during `hybrid` mode for non-migrated accounts."""
    if settings.auth_migration_mode == "supabase_only":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Hệ thống đã chuyển hoàn toàn sang Supabase Auth. Vui lòng đăng nhập qua cổng Supabase Auth.",
        )

    username = payload.username.strip().lower()
    try:
        row = conn.execute(
            """
            SELECT u.user_id, u.username, u.password_hash, u.employee_id, u.is_active,
                   u.auth_status, u.legacy_login_disabled_at, e.employment_status
            FROM users u
            JOIN employees e ON e.employee_id = u.employee_id
            WHERE LOWER(u.username) = ?
            """,
            (username,),
        ).fetchone()
        row_dict = dict(row) if row is not None else None
    except Exception:
        if is_postgres_connection(conn):
            conn.rollback()
        row = conn.execute(
            """
            SELECT u.user_id, u.username, u.password_hash, u.employee_id, u.is_active, e.employment_status
            FROM users u
            JOIN employees e ON e.employee_id = u.employee_id
            WHERE LOWER(u.username) = ?
            """,
            (username,),
        ).fetchone()
        row_dict = dict(row) if row is not None else None
        if row_dict is not None:
            row_dict.setdefault("auth_status", "legacy")
            row_dict.setdefault("legacy_login_disabled_at", None)

    if not row_dict:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Tên đăng nhập hoặc mật khẩu không chính xác.",
        )

    auth_status = str(row_dict.get("auth_status") or "legacy")
    if int(row_dict["is_active"]) != 1 or row_dict["employment_status"] != "active" or auth_status == "disabled":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Tài khoản đã bị khóa hoặc nhân viên đã ngừng hoạt động.",
        )

    # Once activated on Supabase Auth (or passwordless invited user), legacy login is permanently disabled
    if auth_status == "active" or row_dict.get("legacy_login_disabled_at") is not None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Tài khoản này đã chuyển sang xác thực Supabase Auth. Vui lòng đăng nhập bằng mật khẩu Supabase Auth.",
        )

    if not row_dict.get("password_hash"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Tài khoản này chưa thiết lập mật khẩu lần đầu qua email lời mời kích hoạt.",
        )

    if not verify_password(payload.password, row_dict["password_hash"]):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Tên đăng nhập hoặc mật khẩu không chính xác.",
        )

    now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn.execute("UPDATE users SET last_login_at = ? WHERE user_id = ?", (now_str, row_dict["user_id"]))
    write_activity_log(
        conn,
        actor_user_id=row_dict["user_id"],
        action="login_success",
        entity_type="user",
        entity_id=row_dict["user_id"],
        after_obj={"username": row_dict["username"], "auth_provider": "legacy", "login_at": now_str},
    )
    conn.commit()

    token, jti, expires_in = create_access_token(row_dict["user_id"], row_dict["employee_id"])
    user = load_authenticated_user(conn, row_dict["user_id"], token_jti=jti, auth_provider="legacy")
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Không thể tải thông tin tài khoản.")

    return LoginResponse(
        access_token=token,
        expires_in=expires_in,
        user=_build_profile_response(conn, user),
    )


@router.get("/auth/invitation-session")
def get_invitation_session(
    current_user: AuthenticatedUser = Depends(get_supabase_invitation_user),
    conn: sqlite3.Connection = Depends(get_db_dependency),
):
    """Verify an invited user's active Supabase session before displaying /set-password."""
    inv_row = conn.execute(
        """
        SELECT invitation_id, invitation_status, sent_at, expires_at, accepted_at, revoked_at, resend_count
        FROM account_invitations
        WHERE user_id = ?
        ORDER BY invitation_id DESC
        LIMIT 1
        """,
        (current_user.user_id,),
    ).fetchone()

    inv_status = str(inv_row["invitation_status"]) if inv_row else None
    if current_user.auth_status != "active" and inv_status == "revoked":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Lời mời kích hoạt tài khoản đã bị thu hồi. Vui lòng liên hệ HR/Admin.",
        )

    return {
        "status": "ok",
        "user_id": current_user.user_id,
        "employee_id": current_user.employee_id,
        "full_name": current_user.full_name,
        "email": current_user.email or current_user.username,
        "department_name": current_user.department_name,
        "position": current_user.position,
        "role": current_user.role.value,
        "auth_status": current_user.auth_status,
        "already_active": current_user.auth_status == "active",
        "invitation": dict(inv_row) if inv_row else None,
    }


@router.post("/auth/complete-invitation", response_model=CompleteInvitationResponse)
def complete_invitation(
    current_user: AuthenticatedUser = Depends(get_supabase_invitation_user),
    conn: sqlite3.Connection = Depends(get_db_dependency),
) -> CompleteInvitationResponse:
    """Finalize first-time password activation after `supabase.auth.updateUser({ password })`.

    Atomically:
    - Verifies latest invitation was not revoked.
    - Marks `users.auth_status = 'active'`, `activated_at = NOW`, `legacy_login_disabled_at = NOW`,
      `must_change_password = 0`, `auth_last_error = NULL`, `last_login_at = NOW`.
    - Marks pending `account_invitations` as `'accepted'` with `accepted_at = NOW`.
    - Ensures `user_roles` mapping matches `employees.role`.
    - Writes `activity_logs` audit event (`complete_invitation`).
    """
    latest_inv = conn.execute(
        """
        SELECT invitation_id, invitation_status
        FROM account_invitations
        WHERE user_id = ?
        ORDER BY invitation_id DESC
        LIMIT 1
        """,
        (current_user.user_id,),
    ).fetchone()

    if current_user.auth_status != "active" and latest_inv and latest_inv["invitation_status"] == "revoked":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Lời mời kích hoạt tài khoản đã bị thu hồi. Không thể hoàn tất kích hoạt.",
        )

    already_active = current_user.auth_status == "active"
    now_str = _utc_now_str()

    if not already_active:
        conn.execute(
            """
            UPDATE users
            SET auth_status = 'active',
                activated_at = COALESCE(activated_at, ?),
                legacy_login_disabled_at = COALESCE(legacy_login_disabled_at, ?),
                must_change_password = 0,
                auth_last_error = NULL,
                last_login_at = ?
            WHERE user_id = ?
            """,
            (now_str, now_str, now_str, current_user.user_id),
        )
        conn.execute(
            """
            UPDATE account_invitations
            SET invitation_status = 'accepted',
                accepted_at = COALESCE(accepted_at, ?),
                updated_at = ?
            WHERE user_id = ? AND invitation_status IN ('pending', 'expired')
            """,
            (now_str, now_str, current_user.user_id),
        )
        sync_user_role_mapping(conn, current_user.user_id, current_user.role.value, assigned_by_user_id=None)
        write_activity_log(
            conn,
            actor_user_id=current_user.user_id,
            action="complete_invitation",
            entity_type="user",
            entity_id=current_user.user_id,
            before_obj={"auth_status": current_user.auth_status},
            after_obj={
                "auth_status": "active",
                "auth_user_id": current_user.auth_user_id,
                "legacy_login_disabled": True,
                "role": current_user.role.value,
            },
        )
        conn.commit()

    refreshed = load_authenticated_user(
        conn,
        auth_user_id=current_user.auth_user_id,
        token_jti=current_user.token_jti,
        token_exp=current_user.token_exp,
        auth_provider="supabase",
    )
    if refreshed is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Không thể hoàn tất kích hoạt tài khoản.",
        )

    return CompleteInvitationResponse(
        status="ok",
        message="Kích hoạt tài khoản và thiết lập mật khẩu thành công."
        if not already_active
        else "Tài khoản của bạn đã được kích hoạt trước đó.",
        already_active=already_active,
        user=_build_profile_response(conn, refreshed),
    )


@router.post("/auth/forgot-password")
def forgot_password(
    payload: ForgotPasswordRequest,
    conn: sqlite3.Connection = Depends(get_db_dependency),
):
    """Trigger Supabase password recovery email with strict anti-enumeration response.

    ALWAYS returns identical generic message regardless of whether the email exists.
    """
    generic_response = {
        "status": "ok",
        "message": "Nếu email hợp lệ và đã được đăng ký, hệ thống sẽ gửi hướng dẫn đặt lại mật khẩu.",
    }
    email = payload.email.strip().lower()
    if not _EMAIL_RE.match(email):
        return generic_response

    sb_service = get_supabase_auth_service()
    if not settings.supabase_auth_enabled or not settings.supabase_url:
        return generic_response

    try:
        sb_service.send_recovery_email(email, redirect_to=settings.get_reset_password_redirect_url())
    except (SupabaseAuthConfigError, SupabaseAuthError) as exc:
        logger.warning("Password recovery dispatch skipped/failed (anti-enumeration preserved): %s", exc)
    except Exception:
        logger.warning("Unexpected password recovery dispatch failure (anti-enumeration preserved).")

    return generic_response


@router.post("/auth/logout")
def logout(
    current_user: AuthenticatedUser = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db_dependency),
):
    expires_at_str = None
    if current_user.token_exp:
        expires_at_str = datetime.datetime.fromtimestamp(
            current_user.token_exp, tz=datetime.timezone.utc
        ).strftime("%Y-%m-%d %H:%M:%S")
    revoke_token(
        current_user.token_jti,
        conn=conn,
        user_id=current_user.user_id,
        expires_at=expires_at_str,
    )
    write_activity_log(
        conn,
        actor_user_id=current_user.user_id,
        action="logout",
        entity_type="user",
        entity_id=current_user.user_id,
        after_obj={"auth_provider": current_user.auth_provider},
    )
    conn.commit()
    return {"status": "ok", "message": "Đăng xuất thành công."}


@router.get("/auth/me", response_model=UserProfileResponse)
def get_me(
    current_user: AuthenticatedUser = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db_dependency),
) -> UserProfileResponse:
    if current_user.auth_provider == "supabase":
        try:
            now_str = _utc_now_str()
            conn.execute("UPDATE users SET last_login_at = ? WHERE user_id = ?", (now_str, current_user.user_id))
            conn.commit()
        except Exception:
            conn.rollback()
    return _build_profile_response(conn, current_user)


@router.post("/auth/change-password")
def change_password(
    payload: ChangePasswordRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db_dependency),
):
    if current_user.auth_provider == "supabase" or current_user.auth_status == "active":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Tài khoản đang sử dụng Supabase Auth. Vui lòng đổi mật khẩu trực tiếp qua Supabase Auth trên trang Hồ sơ hoặc Quên mật khẩu.",
        )

    row = conn.execute(
        "SELECT password_hash FROM users WHERE user_id = ?",
        (current_user.user_id,),
    ).fetchone()
    if not row or not verify_password(payload.current_password, row["password_hash"]):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Mật khẩu hiện tại không đúng.")

    new_hash = hash_password(payload.new_password)
    conn.execute(
        "UPDATE users SET password_hash = ?, must_change_password = 0 WHERE user_id = ?",
        (new_hash, current_user.user_id),
    )
    write_activity_log(
        conn,
        actor_user_id=current_user.user_id,
        action="change_password",
        entity_type="user",
        entity_id=current_user.user_id,
    )
    conn.commit()
    return {"status": "ok", "message": "Đổi mật khẩu thành công."}


@router.get("/profile", response_model=UserProfileResponse)
def get_profile(
    current_user: AuthenticatedUser = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db_dependency),
) -> UserProfileResponse:
    return _build_profile_response(conn, current_user)


@router.patch("/profile", response_model=UserProfileResponse)
def update_self_profile(
    payload: SelfProfileUpdateRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db_dependency),
) -> UserProfileResponse:
    """Only safe contact fields (phone) can be updated by the user. Role/department/balance are forbidden."""
    before_obj = {"phone": current_user.phone}
    conn.execute(
        "UPDATE employees SET phone = ? WHERE employee_id = ?",
        (payload.phone, current_user.employee_id),
    )
    write_activity_log(
        conn,
        actor_user_id=current_user.user_id,
        action="update_self_profile",
        entity_type="employee",
        entity_id=current_user.employee_id,
        before_obj=before_obj,
        after_obj={"phone": payload.phone},
    )
    conn.commit()
    refreshed = load_authenticated_user(
        conn,
        user_id=current_user.user_id,
        token_jti=current_user.token_jti,
        token_exp=current_user.token_exp,
        auth_provider=current_user.auth_provider,
    )
    assert refreshed is not None
    return _build_profile_response(conn, refreshed)
