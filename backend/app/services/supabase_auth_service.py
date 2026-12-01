from __future__ import annotations

import hashlib
import logging
import re
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

import httpx
import jwt
from jwt import PyJWKClient

from app.core.config import settings

logger = logging.getLogger(__name__)

_SECRET_LEAK_RE = re.compile(
    r"(sb_secret_[A-Za-z0-9_\-]+|eyJ[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+|token=[A-Za-z0-9_\-\.%]+|action_link=\S+)",
    re.IGNORECASE,
)


def sanitize_auth_error(raw: Any) -> str:
    """Strip any potential secrets, JWTs, tokens, or action_links from error messages before logging/persisting."""
    text = str(raw or "").strip()
    if not text:
        return "Lỗi không xác định khi giao tiếp với Supabase Auth."
    cleaned = _SECRET_LEAK_RE.sub("[REDACTED]", text)
    if len(cleaned) > 400:
        cleaned = cleaned[:397] + "..."
    return cleaned


class SupabaseAuthConfigError(RuntimeError):
    """Raised when required Supabase Auth server-side configuration is missing or disabled."""


class SupabaseAuthError(RuntimeError):
    """Raised when a Supabase Auth Admin API request fails."""

    def __init__(self, message: str, *, code: str = "supabase_auth_error", status_code: int = 502):
        safe = sanitize_auth_error(message)
        super().__init__(safe)
        self.safe_message = safe
        self.code = code
        self.status_code = status_code


class SupabaseJwtVerificationError(RuntimeError):
    """Raised when cryptographic verification of a Supabase JWT fails."""

    def __init__(self, message: str, *, code: str = "invalid_token"):
        super().__init__(message)
        self.code = code


@dataclass
class SupabaseAuthUser:
    id: str
    email: Optional[str] = None
    email_confirmed_at: Optional[str] = None
    invited_at: Optional[str] = None
    last_sign_in_at: Optional[str] = None
    banned_until: Optional[str] = None
    user_metadata: Dict[str, Any] = field(default_factory=dict)

    @property
    def is_email_confirmed(self) -> bool:
        return bool(self.email_confirmed_at)

    def to_safe_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "email": self.email,
            "email_confirmed_at": self.email_confirmed_at,
            "invited_at": self.invited_at,
            "last_sign_in_at": self.last_sign_in_at,
            "banned_until": self.banned_until,
        }


@dataclass
class VerifiedSupabaseJwt:
    auth_user_id: str
    email: Optional[str]
    exp: Optional[int]
    iat: Optional[int]
    session_id: Optional[str]
    token_jti: str
    raw_claims: Dict[str, Any] = field(default_factory=dict)


def _to_iso_str(value: Any) -> Optional[str]:
    if value is None:
        return None
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


def _convert_sdk_user(user_obj: Any) -> Optional[SupabaseAuthUser]:
    if user_obj is None:
        return None
    if isinstance(user_obj, SupabaseAuthUser):
        return user_obj
    if hasattr(user_obj, "user") and getattr(user_obj, "user") is not None:
        user_obj = getattr(user_obj, "user")
    if isinstance(user_obj, dict):
        uid = user_obj.get("id")
        if not uid:
            return None
        return SupabaseAuthUser(
            id=str(uid),
            email=(str(user_obj["email"]).strip().lower() if user_obj.get("email") else None),
            email_confirmed_at=_to_iso_str(user_obj.get("email_confirmed_at") or user_obj.get("confirmed_at")),
            invited_at=_to_iso_str(user_obj.get("invited_at")),
            last_sign_in_at=_to_iso_str(user_obj.get("last_sign_in_at")),
            banned_until=_to_iso_str(user_obj.get("banned_until")),
            user_metadata=dict(user_obj.get("user_metadata") or {}),
        )
    uid = getattr(user_obj, "id", None)
    if not uid:
        return None
    email = getattr(user_obj, "email", None)
    return SupabaseAuthUser(
        id=str(uid),
        email=str(email).strip().lower() if email else None,
        email_confirmed_at=_to_iso_str(
            getattr(user_obj, "email_confirmed_at", None) or getattr(user_obj, "confirmed_at", None)
        ),
        invited_at=_to_iso_str(getattr(user_obj, "invited_at", None)),
        last_sign_in_at=_to_iso_str(getattr(user_obj, "last_sign_in_at", None)),
        banned_until=_to_iso_str(getattr(user_obj, "banned_until", None)),
        user_metadata=dict(getattr(user_obj, "user_metadata", None) or {}),
    )


class SupabaseAuthService:
    """Backend-only Supabase Auth Admin API wrapper & cryptographic JWT verifier.

    Security invariants:
    - Uses SUPABASE_SECRET_KEY / SUPABASE_SERVICE_ROLE_KEY strictly on the server.
    - Never logs tokens, passwords, secret keys, or Supabase action_links.
    - Verifies Supabase JWT signatures via JWKS (ES256/RS256/EdDSA) or configured JWT secret,
      strictly validating `iss`, `aud="authenticated"`, `exp`, and UUID `sub`.
    - Never reads or trusts `user_metadata.role` or JWT `role` for HR RBAC authorization.
    """

    def __init__(
        self,
        *,
        jwks_key_resolver: Optional[Callable[[str], Any]] = None,
    ) -> None:
        self._client: Any = None
        self._client_cache_key: Optional[tuple[str, str]] = None
        self._jwks_client: Optional[PyJWKClient] = None
        self._jwks_url_cache: Optional[str] = None
        self._custom_jwks_key_resolver = jwks_key_resolver

    def is_admin_configured(self) -> bool:
        return settings.is_supabase_admin_configured()

    def is_jwt_verification_configured(self) -> bool:
        return settings.is_supabase_jwt_configured() or self._custom_jwks_key_resolver is not None

    def _get_client(self) -> Any:
        if not settings.supabase_auth_enabled:
            raise SupabaseAuthConfigError("Chức năng Supabase Auth hiện đang tắt (SUPABASE_AUTH_ENABLED=false).")
        url = settings.supabase_url.strip().rstrip("/")
        secret_key = settings.supabase_secret_key.strip()
        if not url or not secret_key:
            raise SupabaseAuthConfigError(
                "Thiếu cấu hình SUPABASE_URL hoặc SUPABASE_SECRET_KEY trên Backend để gọi Supabase Auth Admin API."
            )
        cache_key = (url, secret_key)
        if self._client is None or self._client_cache_key != cache_key:
            from supabase import create_client
            from supabase.lib.client_options import SyncClientOptions

            self._client = create_client(
                url,
                secret_key,
                options=SyncClientOptions(auto_refresh_token=False, persist_session=False),
            )
            self._client_cache_key = cache_key
        return self._client

    def _get_jwks_client(self) -> PyJWKClient:
        url = settings.supabase_url.strip().rstrip("/")
        if not url:
            raise SupabaseJwtVerificationError(
                "Thiếu SUPABASE_URL để tải JWKS xác thực token.", code="jwks_unavailable"
            )
        jwks_url = f"{url}/auth/v1/.well-known/jwks.json"
        if self._jwks_client is None or self._jwks_url_cache != jwks_url:
            self._jwks_client = PyJWKClient(jwks_url, cache_keys=True, lifespan=300)
            self._jwks_url_cache = jwks_url
        return self._jwks_client

    def is_likely_supabase_token(self, token: str) -> bool:
        """Heuristically route Bearer token between Supabase JWT verifier and legacy HS256 verifier.

        This NEVER grants trust — the routed verifier still performs full cryptographic verification.
        """
        try:
            header = jwt.get_unverified_header(token)
            alg = str(header.get("alg") or "").upper()
            if alg in ("ES256", "ES384", "ES512", "RS256", "RS384", "RS512", "EDDSA"):
                return True
            unverified = jwt.decode(
                token,
                options={
                    "verify_signature": False,
                    "verify_exp": False,
                    "verify_aud": False,
                    "verify_iss": False,
                },
            )
            iss = str(unverified.get("iss") or "")
            aud = unverified.get("aud")
            if settings.supabase_url and iss.rstrip("/") == f"{settings.supabase_url.rstrip('/')}/auth/v1":
                return True
            if "/auth/v1" in iss and (aud == "authenticated" or (isinstance(aud, list) and "authenticated" in aud)):
                return True
            return False
        except Exception:
            return False

    def verify_supabase_jwt(self, token: str) -> VerifiedSupabaseJwt:
        """Cryptographically verify a Supabase Auth access token and return validated identity claims."""
        if not settings.supabase_auth_enabled:
            raise SupabaseJwtVerificationError("Supabase Auth hiện không được bật.", code="disabled")

        try:
            header = jwt.get_unverified_header(token)
        except jwt.InvalidTokenError as exc:
            raise SupabaseJwtVerificationError("Header JWT không hợp lệ.", code="invalid_token") from exc

        alg = str(header.get("alg") or "")
        if not alg or alg.lower() == "none":
            raise SupabaseJwtVerificationError("Thuật toán JWT không hợp lệ.", code="invalid_alg")

        expected_iss = f"{settings.supabase_url.rstrip('/')}/auth/v1" if settings.supabase_url else None
        decode_kwargs: Dict[str, Any] = {
            "audience": "authenticated",
            "options": {"require": ["exp", "sub", "aud"]},
        }
        if expected_iss:
            decode_kwargs["issuer"] = expected_iss
            decode_kwargs["options"]["require"].append("iss")

        try:
            if alg in ("ES256", "ES384", "ES512", "RS256", "RS384", "RS512", "EdDSA"):
                if self._custom_jwks_key_resolver is not None:
                    signing_key = self._custom_jwks_key_resolver(token)
                else:
                    jwks_client = self._get_jwks_client()
                    signing_key = jwks_client.get_signing_key_from_jwt(token).key
                claims = jwt.decode(token, signing_key, algorithms=[alg], **decode_kwargs)
            elif alg == "HS256":
                if not settings.supabase_jwt_secret:
                    raise SupabaseJwtVerificationError(
                        "Không hỗ trợ token HS256 khi chưa cấu hình SUPABASE_JWT_SECRET.",
                        code="invalid_alg",
                    )
                claims = jwt.decode(
                    token,
                    settings.supabase_jwt_secret,
                    algorithms=["HS256"],
                    **decode_kwargs,
                )
            else:
                raise SupabaseJwtVerificationError(f"Thuật toán JWT {alg} không được hỗ trợ.", code="invalid_alg")
        except jwt.ExpiredSignatureError as exc:
            raise SupabaseJwtVerificationError(
                "Phiên đăng nhập Supabase Auth đã hết hạn. Vui lòng đăng nhập lại.", code="expired"
            ) from exc
        except jwt.InvalidIssuerError as exc:
            raise SupabaseJwtVerificationError("Issuer của Supabase JWT không khớp.", code="invalid_issuer") from exc
        except jwt.InvalidAudienceError as exc:
            raise SupabaseJwtVerificationError("Audience của Supabase JWT không hợp lệ.", code="invalid_audience") from exc
        except jwt.InvalidSignatureError as exc:
            raise SupabaseJwtVerificationError("Chữ ký Supabase JWT không hợp lệ.", code="invalid_signature") from exc
        except SupabaseJwtVerificationError:
            raise
        except jwt.PyJWKClientError as exc:
            logger.warning("Failed fetching Supabase JWKS: %s", sanitize_auth_error(exc))
            raise SupabaseJwtVerificationError(
                "Không thể xác minh chữ ký Supabase Auth JWKS.", code="jwks_unavailable"
            ) from exc
        except jwt.InvalidTokenError as exc:
            raise SupabaseJwtVerificationError("Supabase JWT không hợp lệ.", code="invalid_token") from exc

        sub = str(claims.get("sub") or "").strip()
        try:
            normalized_sub = str(uuid.UUID(sub))
        except Exception as exc:
            raise SupabaseJwtVerificationError("Claim sub trong Supabase JWT không phải UUID hợp lệ.", code="invalid_sub") from exc

        session_id = str(claims.get("session_id") or "").strip() or None
        raw_jti = str(claims.get("jti") or "").strip()
        if raw_jti:
            token_jti = raw_jti
        elif session_id:
            token_jti = f"sb_sess:{session_id}"
        else:
            token_jti = f"sb_tok:{hashlib.sha256(token.encode('utf-8')).hexdigest()[:32]}"

        email_claim = claims.get("email")
        return VerifiedSupabaseJwt(
            auth_user_id=normalized_sub,
            email=str(email_claim).strip().lower() if email_claim else None,
            exp=int(claims["exp"]) if claims.get("exp") is not None else None,
            iat=int(claims["iat"]) if claims.get("iat") is not None else None,
            session_id=session_id,
            token_jti=token_jti,
            raw_claims={
                "sub": normalized_sub,
                "iss": claims.get("iss"),
                "aud": claims.get("aud"),
                "exp": claims.get("exp"),
                "iat": claims.get("iat"),
                "session_id": session_id,
            },
        )

    def invite_user_by_email(
        self,
        email: str,
        *,
        redirect_to: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> SupabaseAuthUser:
        """Create/invite an employee via Supabase Auth Admin API.

        Note: Never include authoritative RBAC `role` or `permissions` in `metadata`.
        """
        client = self._get_client()
        safe_meta: Dict[str, Any] = {}
        if metadata:
            for key in ("employee_id", "full_name", "department_id"):
                if key in metadata and metadata[key] is not None:
                    safe_meta[key] = str(metadata[key])
        options: Dict[str, Any] = {
            "redirect_to": redirect_to or settings.get_auth_redirect_url(),
        }
        if safe_meta:
            options["data"] = safe_meta

        try:
            resp = client.auth.admin.invite_user_by_email(email.strip().lower(), options)
            user = _convert_sdk_user(resp)
            if not user:
                raise SupabaseAuthError(
                    "Supabase Auth không trả về auth_user_id sau khi gửi lời mời.",
                    code="invalid_response",
                )
            return user
        except SupabaseAuthError:
            raise
        except Exception as exc:
            msg = sanitize_auth_error(exc)
            lower = msg.lower()
            code = "invite_failed"
            http_status = 502
            if "rate limit" in lower or "429" in lower or "too many" in lower:
                code = "rate_limited"
                http_status = 429
            elif "already been registered" in lower or "already exists" in lower or "email_exists" in lower:
                code = "user_already_exists"
                http_status = 409
            elif "smtp" in lower or "mail" in lower or "email" in lower:
                code = "email_delivery_error"
                http_status = 502
            logger.warning("Supabase invite_user_by_email failed (code=%s): %s", code, msg)
            raise SupabaseAuthError(msg, code=code, status_code=http_status) from exc

    def get_user_by_id(self, auth_user_id: str) -> Optional[SupabaseAuthUser]:
        client = self._get_client()
        try:
            resp = client.auth.admin.get_user_by_id(auth_user_id)
            return _convert_sdk_user(resp)
        except Exception as exc:
            msg = sanitize_auth_error(exc)
            lower = msg.lower()
            if "not found" in lower or "404" in lower or "user_not_found" in lower:
                return None
            logger.warning("Supabase get_user_by_id failed: %s", msg)
            raise SupabaseAuthError(msg, code="get_user_failed") from exc

    def list_all_users(self, *, max_pages: int = 20, per_page: int = 200) -> List[SupabaseAuthUser]:
        client = self._get_client()
        users: List[SupabaseAuthUser] = []
        try:
            for page in range(1, max_pages + 1):
                batch = client.auth.admin.list_users(page=page, per_page=per_page)
                if not batch:
                    break
                parsed_count = 0
                for item in batch:
                    parsed = _convert_sdk_user(item)
                    if parsed:
                        users.append(parsed)
                        parsed_count += 1
                if parsed_count < per_page:
                    break
            return users
        except Exception as exc:
            msg = sanitize_auth_error(exc)
            logger.warning("Supabase list_users failed: %s", msg)
            raise SupabaseAuthError(msg, code="list_users_failed") from exc

    def find_user_by_email(self, email: str, *, max_pages: int = 20) -> Optional[SupabaseAuthUser]:
        target = email.strip().lower()
        for user in self.list_all_users(max_pages=max_pages):
            if user.email and user.email.strip().lower() == target:
                return user
        return None

    def update_user_by_id(self, auth_user_id: str, attributes: Dict[str, Any]) -> SupabaseAuthUser:
        client = self._get_client()
        try:
            resp = client.auth.admin.update_user_by_id(auth_user_id, attributes)
            user = _convert_sdk_user(resp)
            if not user:
                raise SupabaseAuthError("Supabase Auth không trả về dữ liệu user sau khi cập nhật.")
            return user
        except SupabaseAuthError:
            raise
        except Exception as exc:
            msg = sanitize_auth_error(exc)
            logger.warning("Supabase update_user_by_id failed: %s", msg)
            raise SupabaseAuthError(msg, code="update_user_failed") from exc

    def set_user_banned(self, auth_user_id: str, banned: bool) -> SupabaseAuthUser:
        return self.update_user_by_id(auth_user_id, {"ban_duration": "876000h" if banned else "none"})

    def delete_user(self, auth_user_id: str, *, should_soft_delete: bool = False) -> None:
        client = self._get_client()
        try:
            client.auth.admin.delete_user(auth_user_id, should_soft_delete=should_soft_delete)
        except Exception as exc:
            msg = sanitize_auth_error(exc)
            if "not found" in msg.lower() or "404" in msg.lower():
                return
            logger.warning("Supabase delete_user failed: %s", msg)
            raise SupabaseAuthError(msg, code="delete_user_failed") from exc

    def send_recovery_email(self, email: str, *, redirect_to: Optional[str] = None) -> bool:
        """Trigger Supabase password recovery email without ever revealing whether the email exists."""
        if not settings.supabase_auth_enabled or not settings.supabase_url:
            raise SupabaseAuthConfigError("Chưa cấu hình SUPABASE_URL cho đặt lại mật khẩu.")
        api_key = settings.supabase_anon_key or settings.supabase_secret_key
        if not api_key:
            raise SupabaseAuthConfigError("Chưa cấu hình khóa API Supabase cho đặt lại mật khẩu.")

        target_redirect = redirect_to or settings.get_reset_password_redirect_url()
        recover_url = f"{settings.supabase_url.rstrip('/')}/auth/v1/recover"
        try:
            with httpx.Client(timeout=12.0) as http_client:
                res = http_client.post(
                    recover_url,
                    params={"redirect_to": target_redirect},
                    headers={
                        "apikey": api_key,
                        "Content-Type": "application/json",
                    },
                    json={"email": email.strip().lower()},
                )
            if res.status_code >= 500:
                raise SupabaseAuthError(
                    f"Supabase recovery endpoint trả về HTTP {res.status_code}.",
                    code="recovery_failed",
                    status_code=502,
                )
            return True
        except SupabaseAuthError:
            raise
        except Exception as exc:
            msg = sanitize_auth_error(exc)
            logger.warning("Supabase send_recovery_email failed: %s", msg)
            raise SupabaseAuthError(msg, code="recovery_failed") from exc


_service_singleton: Optional[SupabaseAuthService] = None


def get_supabase_auth_service() -> SupabaseAuthService:
    global _service_singleton
    if _service_singleton is None:
        _service_singleton = SupabaseAuthService()
    return _service_singleton


def set_supabase_auth_service(service: Optional[SupabaseAuthService]) -> None:
    """Allow tests to inject a mock/fake SupabaseAuthService cleanly."""
    global _service_singleton
    _service_singleton = service


def reset_supabase_auth_service() -> None:
    global _service_singleton
    _service_singleton = None
