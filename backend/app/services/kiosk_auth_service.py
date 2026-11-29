"""Kiosk Device Authentication & One-Time Pairing Service.

Security model:
- Kiosk website NEVER receives an HR JWT and NEVER embeds secrets in JavaScript.
- HR/Admin creates a device and generates a one-time, short-lived pairing code (`XXXX-XXXX-XXXX`).
- Only SHA-256 hashes of pairing codes and session tokens are stored in the database.
- Upon successful activation (`POST /api/kiosk/activate`), backend issues HttpOnly cookies
  (`kiosk_access_token`, `kiosk_refresh_token`) scoped ONLY to `/api/kiosk/*` endpoints.
- Disabled devices or revoked sessions are immediately rejected on every Kiosk API call.
"""

from __future__ import annotations

import datetime
import hashlib
import hmac
import secrets
import sqlite3
import uuid
from typing import Any, Dict, Optional, Tuple

from fastapi import Depends, HTTPException, Request, Response, status
from pydantic import BaseModel

from app.core.config import settings
from app.core.security import get_db_dependency, write_activity_log
from app.db.connection import is_postgres_connection

KIOSK_ACCESS_COOKIE = "kiosk_access_token"
KIOSK_REFRESH_COOKIE = "kiosk_refresh_token"
_PAIRING_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


class AuthenticatedKioskDevice(BaseModel):
    kiosk_device_id: str
    device_name: str
    location_name: Optional[str] = None
    branch_name: Optional[str] = None
    device_status: str
    is_active: bool
    session_id: str
    activated_at: Optional[str] = None
    last_seen_at: Optional[str] = None


def _utc_now() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


def _fmt_utc(dt: datetime.datetime) -> str:
    return dt.astimezone(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _parse_utc(raw: Any) -> Optional[datetime.datetime]:
    if raw is None:
        return None
    if isinstance(raw, datetime.datetime):
        return raw if raw.tzinfo else raw.replace(tzinfo=datetime.timezone.utc)
    s = str(raw).strip()
    if not s:
        return None
    s = s.replace("T", " ").replace("Z", "")
    if "+" in s:
        s = s.split("+", 1)[0].strip()
    for fmt in ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.datetime.strptime(s, fmt).replace(tzinfo=datetime.timezone.utc)
        except ValueError:
            continue
    return None


def _hash_secret(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _normalize_pairing_code(code: str) -> str:
    return "".join(ch for ch in code.upper().strip() if ch.isalnum())


def generate_pairing_code() -> str:
    """Generate a human-enterable 12-char cryptographic pairing code (`XXXX-XXXX-XXXX`)."""
    raw = "".join(secrets.choice(_PAIRING_ALPHABET) for _ in range(12))
    return f"{raw[:4]}-{raw[4:8]}-{raw[8:12]}"


def is_device_online(last_seen_at: Any) -> bool:
    dt = _parse_utc(last_seen_at)
    if dt is None:
        return False
    return (_utc_now() - dt).total_seconds() <= settings.kiosk_online_timeout_seconds


def set_kiosk_session_cookies(response: Response, access_token: str, refresh_token: str) -> None:
    samesite = settings.kiosk_cookie_samesite.lower()
    if samesite not in ("lax", "strict", "none"):
        samesite = "lax"
    cookie_kwargs: Dict[str, Any] = {
        "httponly": True,
        "secure": settings.kiosk_cookie_secure,
        "samesite": samesite,
        "path": "/api/kiosk",
    }
    if settings.kiosk_cookie_domain.strip():
        cookie_kwargs["domain"] = settings.kiosk_cookie_domain.strip()

    response.set_cookie(
        key=KIOSK_ACCESS_COOKIE,
        value=access_token,
        max_age=settings.kiosk_session_ttl_minutes * 60,
        **cookie_kwargs,
    )
    response.set_cookie(
        key=KIOSK_REFRESH_COOKIE,
        value=refresh_token,
        max_age=settings.kiosk_refresh_ttl_hours * 3600,
        **cookie_kwargs,
    )


def clear_kiosk_session_cookies(response: Response) -> None:
    cookie_kwargs: Dict[str, Any] = {"path": "/api/kiosk"}
    if settings.kiosk_cookie_domain.strip():
        cookie_kwargs["domain"] = settings.kiosk_cookie_domain.strip()
    response.delete_cookie(key=KIOSK_ACCESS_COOKIE, **cookie_kwargs)
    response.delete_cookie(key=KIOSK_REFRESH_COOKIE, **cookie_kwargs)


def issue_pairing_code_for_device(
    conn: Any,
    device_id: str,
    actor_user_id: str,
    ttl_minutes: Optional[int] = None,
) -> Dict[str, Any]:
    """Generate and store a one-time expiring SHA-256 pairing code hash for an existing Kiosk device."""
    dev_id = device_id.strip().upper()
    row = conn.execute(
        "SELECT kiosk_device_id, device_name, is_active FROM kiosk_devices WHERE kiosk_device_id = ?",
        (dev_id,),
    ).fetchone()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy thiết bị Kiosk.")

    ttl = ttl_minutes if ttl_minutes is not None else settings.kiosk_pairing_ttl_minutes
    code = generate_pairing_code()
    code_hash = _hash_secret(_normalize_pairing_code(code))
    now = _utc_now()
    expires_str = _fmt_utc(now + datetime.timedelta(minutes=ttl))
    now_str = _fmt_utc(now)

    active_val: Any = True if is_postgres_connection(conn) else 1
    conn.execute(
        """
        UPDATE kiosk_devices
        SET pairing_code_hash = ?,
            pairing_code_expires_at = ?,
            pairing_code_used_at = NULL,
            is_active = ?,
            device_status = CASE WHEN device_status = 'disabled' THEN 'pending_activation' ELSE device_status END,
            deactivated_at = NULL,
            updated_at = ?
        WHERE kiosk_device_id = ?
        """,
        (code_hash, expires_str, active_val, now_str, dev_id),
    )
    write_activity_log(
        conn,
        actor_user_id=actor_user_id,
        action="issue_kiosk_pairing_code",
        entity_type="kiosk_device",
        entity_id=dev_id,
        after_obj={"kiosk_device_id": dev_id, "expires_at": expires_str, "ttl_minutes": ttl},
    )
    conn.commit()
    return {
        "kiosk_device_id": dev_id,
        "pairing_code": code,
        "expires_at": expires_str,
        "ttl_minutes": ttl,
    }


def revoke_all_device_sessions(conn: Any, device_id: str, actor_user_id: Optional[str] = None) -> int:
    """Immediately revoke all active sessions for a given Kiosk device."""
    dev_id = device_id.strip().upper()
    now_str = _fmt_utc(_utc_now())
    cur = conn.execute(
        "UPDATE kiosk_device_sessions SET revoked_at = ? WHERE kiosk_device_id = ? AND revoked_at IS NULL",
        (now_str, dev_id),
    )
    revoked_count = int(cur.rowcount or 0)
    if actor_user_id:
        write_activity_log(
            conn,
            actor_user_id=actor_user_id,
            action="revoke_kiosk_sessions",
            entity_type="kiosk_device",
            entity_id=dev_id,
            after_obj={"revoked_sessions": revoked_count},
        )
    return revoked_count


def activate_kiosk_device(
    conn: Any,
    device_id: str,
    pairing_code: str,
    client_ip: Optional[str] = None,
    user_agent: Optional[str] = None,
) -> Tuple[AuthenticatedKioskDevice, str, str]:
    """Verify one-time pairing code, mark device activated, and create a new Kiosk device session."""
    dev_id = device_id.strip().upper()
    normalized_code = _normalize_pairing_code(pairing_code)
    if len(normalized_code) < 6:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Mã kích hoạt không hợp lệ.")

    row = conn.execute(
        """
        SELECT kiosk_device_id, device_name, location_name, branch_name,
               is_active, device_status, pairing_code_hash, pairing_code_expires_at, pairing_code_used_at
        FROM kiosk_devices
        WHERE kiosk_device_id = ?
        """,
        (dev_id,),
    ).fetchone()
    if not row:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Mã thiết bị hoặc mã kích hoạt không chính xác.",
        )

    if not bool(row["is_active"]) or row["device_status"] == "disabled":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Thiết bị này đã bị vô hiệu hóa. Liên hệ quản trị viên để cấp lại quyền.",
        )

    stored_hash = row["pairing_code_hash"]
    if not stored_hash or row["pairing_code_used_at"] is not None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Mã kích hoạt không hợp lệ hoặc đã được sử dụng. Hãy tạo mã ghép nối mới.",
        )

    exp_dt = _parse_utc(row["pairing_code_expires_at"])
    now = _utc_now()
    if exp_dt is None or now > exp_dt:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Mã kích hoạt đã hết hạn. Vui lòng tạo mã ghép nối mới trên HR Portal.",
        )

    candidate_hash = _hash_secret(normalized_code)
    if not hmac.compare_digest(str(stored_hash), candidate_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Mã thiết bị hoặc mã kích hoạt không chính xác.",
        )

    now_str = _fmt_utc(now)
    session_id = f"KS-{uuid.uuid4().hex[:16]}"
    access_token = f"ka_{secrets.token_urlsafe(36)}"
    refresh_token = f"kr_{secrets.token_urlsafe(36)}"
    access_exp = _fmt_utc(now + datetime.timedelta(minutes=settings.kiosk_session_ttl_minutes))
    refresh_exp = _fmt_utc(now + datetime.timedelta(hours=settings.kiosk_refresh_ttl_hours))

    # Consume pairing code (one-time use) and revoke any prior session on this device
    revoke_all_device_sessions(conn, dev_id)
    active_val: Any = True if is_postgres_connection(conn) else 1
    conn.execute(
        """
        UPDATE kiosk_devices
        SET pairing_code_used_at = ?,
            pairing_code_hash = NULL,
            device_status = 'active',
            is_active = ?,
            activated_at = ?,
            deactivated_at = NULL,
            last_seen_at = ?,
            updated_at = ?
        WHERE kiosk_device_id = ?
        """,
        (now_str, active_val, now_str, now_str, now_str, dev_id),
    )
    conn.execute(
        """
        INSERT INTO kiosk_device_sessions (
            session_id, kiosk_device_id, access_token_hash, refresh_token_hash,
            expires_at, refresh_expires_at, last_used_at, client_ip, user_agent, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            session_id,
            dev_id,
            _hash_secret(access_token),
            _hash_secret(refresh_token),
            access_exp,
            refresh_exp,
            now_str,
            client_ip,
            (user_agent or "")[:255],
            now_str,
        ),
    )
    conn.commit()

    device = AuthenticatedKioskDevice(
        kiosk_device_id=dev_id,
        device_name=row["device_name"],
        location_name=row["location_name"],
        branch_name=row["branch_name"],
        device_status="active",
        is_active=True,
        session_id=session_id,
        activated_at=now_str,
        last_seen_at=now_str,
    )
    return device, access_token, refresh_token


def refresh_kiosk_session(
    conn: Any,
    refresh_token: Optional[str],
    client_ip: Optional[str] = None,
) -> Tuple[AuthenticatedKioskDevice, str, str]:
    """Rotate access & refresh tokens using a valid non-revoked refresh cookie."""
    if not refresh_token or len(refresh_token) < 16:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Phiên thiết bị Kiosk không hợp lệ hoặc đã đăng xuất.",
        )
    refresh_hash = _hash_secret(refresh_token)
    row = conn.execute(
        """
        SELECT s.session_id, s.kiosk_device_id, s.refresh_expires_at, s.revoked_at,
               d.device_name, d.location_name, d.branch_name, d.device_status, d.is_active, d.activated_at
        FROM kiosk_device_sessions s
        JOIN kiosk_devices d ON d.kiosk_device_id = s.kiosk_device_id
        WHERE s.refresh_token_hash = ?
        """,
        (refresh_hash,),
    ).fetchone()
    if not row or row["revoked_at"] is not None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Phiên thiết bị Kiosk đã bị thu hồi. Vui lòng kích hoạt lại thiết bị.",
        )
    if not bool(row["is_active"]) or row["device_status"] != "active":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Thiết bị Kiosk đã bị vô hiệu hóa.",
        )
    ref_exp = _parse_utc(row["refresh_expires_at"])
    now = _utc_now()
    if ref_exp is None or now > ref_exp:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Phiên làm mới Kiosk đã hết hạn. Vui lòng kích hoạt lại thiết bị.",
        )

    now_str = _fmt_utc(now)
    new_access = f"ka_{secrets.token_urlsafe(36)}"
    new_refresh = f"kr_{secrets.token_urlsafe(36)}"
    new_access_exp = _fmt_utc(now + datetime.timedelta(minutes=settings.kiosk_session_ttl_minutes))
    new_refresh_exp = _fmt_utc(now + datetime.timedelta(hours=settings.kiosk_refresh_ttl_hours))

    conn.execute(
        """
        UPDATE kiosk_device_sessions
        SET access_token_hash = ?, refresh_token_hash = ?,
            expires_at = ?, refresh_expires_at = ?, last_used_at = ?, client_ip = COALESCE(?, client_ip)
        WHERE session_id = ?
        """,
        (
            _hash_secret(new_access),
            _hash_secret(new_refresh),
            new_access_exp,
            new_refresh_exp,
            now_str,
            client_ip,
            row["session_id"],
        ),
    )
    conn.execute(
        "UPDATE kiosk_devices SET last_seen_at = ?, updated_at = ? WHERE kiosk_device_id = ?",
        (now_str, now_str, row["kiosk_device_id"]),
    )
    conn.commit()

    device = AuthenticatedKioskDevice(
        kiosk_device_id=row["kiosk_device_id"],
        device_name=row["device_name"],
        location_name=row["location_name"],
        branch_name=row["branch_name"],
        device_status="active",
        is_active=True,
        session_id=row["session_id"],
        activated_at=str(row["activated_at"]) if row["activated_at"] else None,
        last_seen_at=now_str,
    )
    return device, new_access, new_refresh


def logout_kiosk_session(conn: Any, access_token: Optional[str], refresh_token: Optional[str]) -> None:
    """Revoke the current Kiosk session by access or refresh cookie."""
    now_str = _fmt_utc(_utc_now())
    if access_token:
        conn.execute(
            "UPDATE kiosk_device_sessions SET revoked_at = ? WHERE access_token_hash = ? AND revoked_at IS NULL",
            (now_str, _hash_secret(access_token)),
        )
    if refresh_token:
        conn.execute(
            "UPDATE kiosk_device_sessions SET revoked_at = ? WHERE refresh_token_hash = ? AND revoked_at IS NULL",
            (now_str, _hash_secret(refresh_token)),
        )
    conn.commit()


def get_current_kiosk_device(
    request: Request,
    conn: sqlite3.Connection = Depends(get_db_dependency),
) -> AuthenticatedKioskDevice:
    """FastAPI dependency that strictly authenticates a Kiosk device via HttpOnly cookie.

    NEVER accepts an HR user JWT Bearer token, and NEVER grants HR user permissions.
    """
    token = request.cookies.get(KIOSK_ACCESS_COOKIE)
    if not token or len(token) < 16:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Thiết bị chưa được kích hoạt hoặc phiên Kiosk đã hết hạn.",
        )

    token_hash = _hash_secret(token)
    row = conn.execute(
        """
        SELECT s.session_id, s.kiosk_device_id, s.expires_at, s.revoked_at,
               d.device_name, d.location_name, d.branch_name, d.device_status, d.is_active,
               d.activated_at, d.last_seen_at
        FROM kiosk_device_sessions s
        JOIN kiosk_devices d ON d.kiosk_device_id = s.kiosk_device_id
        WHERE s.access_token_hash = ?
        """,
        (token_hash,),
    ).fetchone()

    if not row or row["revoked_at"] is not None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Phiên xác thực thiết bị Kiosk không hợp lệ hoặc đã bị thu hồi.",
        )

    if not bool(row["is_active"]) or row["device_status"] != "active":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Thiết bị Kiosk đã bị vô hiệu hóa; mọi thao tác quét bị từ chối.",
        )

    exp_dt = _parse_utc(row["expires_at"])
    now = _utc_now()
    if exp_dt is None or now > exp_dt:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Phiên thiết bị Kiosk đã hết hạn. Vui lòng làm mới phiên.",
        )

    now_str = _fmt_utc(now)
    conn.execute(
        "UPDATE kiosk_device_sessions SET last_used_at = ? WHERE session_id = ?",
        (now_str, row["session_id"]),
    )
    conn.execute(
        "UPDATE kiosk_devices SET last_seen_at = ? WHERE kiosk_device_id = ?",
        (now_str, row["kiosk_device_id"]),
    )
    conn.commit()

    return AuthenticatedKioskDevice(
        kiosk_device_id=row["kiosk_device_id"],
        device_name=row["device_name"],
        location_name=row["location_name"],
        branch_name=row["branch_name"],
        device_status=str(row["device_status"]),
        is_active=True,
        session_id=row["session_id"],
        activated_at=str(row["activated_at"]) if row["activated_at"] else None,
        last_seen_at=now_str,
    )
