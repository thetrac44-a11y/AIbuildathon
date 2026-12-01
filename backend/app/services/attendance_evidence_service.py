"""Attendance Evidence Capture, Private Storage, Short-Lived Signed URLs, Audit & Retention Service.

Security & Immutability Guarantees:
- NEVER stores Base64 image data in PostgreSQL or SQLite.
- NEVER exposes raw private Storage object paths or permanent public URLs in API responses.
- NEVER logs image payloads, base64 strings, or Storage secret keys.
- Keeps attendance evidence strictly separated from `face_profiles` biometric embeddings;
  evidence images are NEVER reused for AI or facial-recognition training.
- Evidence storage failure NEVER rolls back or loses a committed attendance event.
- Every sensitive evidence view / signed-URL issuance is recorded in append-only `attendance_review_audit_logs`.
"""

from __future__ import annotations

import base64
import datetime
import hashlib
import hmac
import io
import json
import logging
import os
import secrets
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

import httpx
from fastapi import HTTPException, status
from PIL import Image, UnidentifiedImageError

from app.core.config import settings
from app.core.security import AuthenticatedUser
from app.db.connection import is_postgres_connection

logger = logging.getLogger(__name__)

ALLOWED_EVIDENCE_MIMES = frozenset({"image/jpeg", "image/png", "image/webp"})
VALID_CAPTURE_POLICIES = frozenset({"disabled", "special_cases", "always"})
_DEFAULT_LOCAL_STORE_DIR = Path(tempfile.gettempdir()) / "hr_attendance_private_evidence"


def _utc_now(override: Optional[datetime.datetime] = None) -> datetime.datetime:
    if override is not None:
        if override.tzinfo is None:
            return override.replace(tzinfo=datetime.timezone.utc)
        return override.astimezone(datetime.timezone.utc)
    return datetime.datetime.now(datetime.timezone.utc)


def _fmt_ts(dt: datetime.datetime) -> str:
    return dt.astimezone(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _parse_ts_utc(raw: Any) -> Optional[datetime.datetime]:
    if raw is None:
        return None
    if isinstance(raw, datetime.datetime):
        return raw.astimezone(datetime.timezone.utc) if raw.tzinfo else raw.replace(tzinfo=datetime.timezone.utc)
    s = str(raw).strip()
    if not s:
        return None
    try:
        iso = s.replace("Z", "+00:00")
        dt = datetime.datetime.fromisoformat(iso)
        return dt.astimezone(datetime.timezone.utc) if dt.tzinfo else dt.replace(tzinfo=datetime.timezone.utc)
    except Exception:
        try:
            return datetime.datetime.strptime(s[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=datetime.timezone.utc)
        except Exception:
            return None


def _bool_db(conn: Any, val: bool) -> Any:
    return bool(val) if is_postgres_connection(conn) else (1 if val else 0)


def _get_local_store_root() -> Path:
    custom = (settings.evidence_local_store_dir or "").strip()
    root = Path(custom) if custom else _DEFAULT_LOCAL_STORE_DIR
    root.mkdir(parents=True, exist_ok=True)
    return root


def _use_supabase_storage(conn: Any) -> bool:
    """Use live Supabase Storage when backend is configured for Supabase PostgreSQL + Storage secrets."""
    return bool(
        is_postgres_connection(conn)
        and settings.supabase_url
        and settings.supabase_secret_key
    )


# =============================================================================
# 1. RUNTIME POLICY LOADER & TRIGGER DECISION
# =============================================================================

def load_evidence_runtime_policy(conn: Any) -> Dict[str, Any]:
    """Load configurable evidence capture & retention policy from `system_settings` with safe env fallbacks."""
    raw_map: Dict[str, str] = {}
    try:
        rows = conn.execute(
            "SELECT setting_key, setting_value FROM system_settings WHERE category = 'evidence'"
        ).fetchall()
        for r in rows:
            raw_map[str(r["setting_key"])] = str(r["setting_value"]).strip()
    except Exception:
        if is_postgres_connection(conn):
            conn.rollback()

    def _int(key: str, default: int, min_val: int, max_val: int) -> int:
        try:
            val = int(float(raw_map.get(key, default)))
        except Exception:
            val = default
        return max(min_val, min(max_val, val))

    capture_policy = raw_map.get("evidence.capture_policy", settings.evidence_capture_policy).strip().lower()
    if capture_policy not in VALID_CAPTURE_POLICIES:
        capture_policy = "special_cases"

    bucket = raw_map.get("evidence.storage_bucket", settings.evidence_storage_bucket).strip() or "attendance-evidence"
    return {
        "capture_policy": capture_policy,
        "storage_bucket": bucket,
        "retention_days": _int("evidence.retention_days", settings.evidence_retention_days, 1, 3650),
        "signed_url_ttl_seconds": _int("evidence.signed_url_ttl_seconds", settings.evidence_signed_url_ttl_seconds, 15, 900),
        "max_file_bytes": _int("evidence.max_file_bytes", settings.evidence_max_file_bytes, 32_768, 5 * 1024 * 1024),
    }


def should_capture_attendance_evidence(
    policy: Dict[str, Any],
    *,
    warning_rule_codes: Iterable[str],
    work_classification: Optional[str],
    needs_hr_review: bool,
) -> Tuple[bool, str]:
    """Determine whether an already-persisted valid attendance event requires visual evidence capture.

    - `disabled`: never captures images.
    - `always`: captures for every valid attendance event.
    - `special_cases` (default): normal weekday attendance does NOT store images;
      captures for R1–R8 warnings, unscheduled weekend/Sunday/holiday, out-of-window / early checkout,
      approved-leave conflict, or any event marked `needs_hr_review`.
    """
    mode = str(policy.get("capture_policy") or "special_cases").lower()
    if mode == "disabled":
        return False, ""
    if mode == "always":
        return True, "POLICY_ALWAYS"

    codes = [str(c).strip() for c in warning_rule_codes if str(c).strip()]
    if codes:
        return True, f"ALERT:{','.join(codes[:4])}"
    if work_classification in ("weekend_unscheduled", "holiday_unscheduled", "on_approved_leave_punch"):
        return True, f"CLASS:{work_classification.upper()}"
    if needs_hr_review:
        return True, "PENDING_HR_REVIEW"
    return False, ""


# =============================================================================
# 2. APPEND-ONLY AUDIT LOG HELPER
# =============================================================================

def write_review_audit_log(
    conn: Any,
    *,
    actor_user_id: str,
    actor_role: str,
    action: str,
    anomaly_id: Optional[int] = None,
    attendance_id: Optional[int] = None,
    evidence_id: Optional[int] = None,
    previous_status: Optional[str] = None,
    new_status: Optional[str] = None,
    note: Optional[str] = None,
    metadata: Optional[Dict[str, Any]] = None,
    ip_address: Optional[str] = None,
) -> None:
    """Append an immutable audit row into `attendance_review_audit_logs` (never overwrites history)."""
    meta_str = json.dumps(metadata or {}, ensure_ascii=False, default=str)
    conn.execute(
        """
        INSERT INTO attendance_review_audit_logs (
            actor_user_id, actor_role, action, anomaly_id, attendance_id, evidence_id,
            previous_status, new_status, note, metadata_json, ip_address
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            actor_user_id,
            actor_role,
            action,
            anomaly_id,
            attendance_id,
            evidence_id,
            previous_status,
            new_status,
            (note or "").strip() or None,
            meta_str,
            ip_address,
        ),
    )


# =============================================================================
# 3. IMAGE VALIDATION & SANITIZATION (ZERO BASE64 IN DB, EXIF STRIPPED)
# =============================================================================

def validate_and_sanitize_evidence_image(
    image_data: str | bytes,
    *,
    max_file_bytes: int,
) -> Tuple[bytes, str, str]:
    """Validate MIME/magic bytes & size, strip EXIF via PIL re-encode, return `(jpeg_bytes, mime, sha256)`."""
    declared_mime: Optional[str] = None
    if isinstance(image_data, str):
        raw_str = image_data.strip()
        if raw_str.startswith("data:"):
            header, _, b64_part = raw_str.partition(",")
            mime_part = header[5:].split(";", 1)[0].strip().lower()
            declared_mime = mime_part
            if declared_mime not in ALLOWED_EVIDENCE_MIMES:
                raise ValueError(f"Định dạng ảnh bằng chứng không hợp lệ ({declared_mime}).")
            try:
                raw_bytes = base64.b64decode(b64_part, validate=True)
            except Exception as exc:
                raise ValueError("Dữ liệu ảnh base64 không hợp lệ.") from exc
        else:
            try:
                raw_bytes = base64.b64decode(raw_str, validate=True)
            except Exception as exc:
                raise ValueError("Dữ liệu ảnh không hợp lệ.") from exc
    elif isinstance(image_data, (bytes, bytearray)):
        raw_bytes = bytes(image_data)
    else:
        raise ValueError("Định dạng dữ liệu ảnh không được hỗ trợ.")

    if not raw_bytes:
        raise ValueError("Ảnh bằng chứng bị rỗng.")
    if len(raw_bytes) > max_file_bytes:
        raise ValueError(f"Dung lượng ảnh vượt quá giới hạn cho phép ({max_file_bytes} bytes).")

    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            fmt = (img.format or "").upper()
            fmt_to_mime = {"JPEG": "image/jpeg", "JPG": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp"}
            actual_mime = fmt_to_mime.get(fmt)
            if actual_mime not in ALLOWED_EVIDENCE_MIMES:
                raise ValueError("Tệp không phải ảnh JPEG/PNG/WebP hợp lệ.")
            # Re-encode clean RGB JPEG (strips EXIF / GPS / embedded comments; enforces compact size)
            rgb = img.convert("RGB")
            if max(rgb.width, rgb.height) > 1280:
                rgb.thumbnail((1280, 1280), Image.Resampling.LANCZOS)
            out_buf = io.BytesIO()
            rgb.save(out_buf, format="JPEG", quality=82, optimize=True)
            sanitized = out_buf.getvalue()
    except ValueError:
        raise
    except (UnidentifiedImageError, OSError) as exc:
        raise ValueError("Không thể giải mã tệp ảnh bằng chứng hợp lệ.") from exc

    if len(sanitized) > max_file_bytes:
        raise ValueError("Ảnh sau chuẩn hóa vẫn vượt quá giới hạn dung lượng.")

    checksum = hashlib.sha256(sanitized).hexdigest()
    return sanitized, "image/jpeg", checksum


# =============================================================================
# 4. PRIVATE STORAGE BACKEND (SUPABASE STORAGE PRIVATE BUCKET + LOCAL FALLBACK)
# =============================================================================

def _supabase_headers(content_type: Optional[str] = None) -> Dict[str, str]:
    hdrs = {
        "apikey": settings.supabase_secret_key,
        "Authorization": f"Bearer {settings.supabase_secret_key}",
    }
    if content_type:
        hdrs["Content-Type"] = content_type
    return hdrs


def ensure_private_evidence_bucket(bucket_name: str) -> Dict[str, Any]:
    """Ensure the Supabase Storage bucket exists and is strictly PRIVATE (`public: False`)."""
    if not (settings.supabase_url and settings.supabase_secret_key):
        return {"configured": False, "bucket": bucket_name, "public": False}

    base = f"{settings.supabase_url}/storage/v1/bucket"
    with httpx.Client(timeout=10.0) as client:
        resp = client.get(f"{base}/{bucket_name}", headers=_supabase_headers())
        if resp.status_code == 200:
            info = resp.json()
            if info.get("public") is True:
                # Enforce private-only bucket security
                client.put(
                    f"{base}/{bucket_name}",
                    headers=_supabase_headers("application/json"),
                    json={
                        "public": False,
                        "file_size_limit": 2 * 1024 * 1024,
                        "allowed_mime_types": ["image/jpeg", "image/png", "image/webp"],
                    },
                )
            return {"configured": True, "created": False, "bucket": bucket_name, "public": False}

        create_resp = client.post(
            base,
            headers=_supabase_headers("application/json"),
            json={
                "id": bucket_name,
                "name": bucket_name,
                "public": False,
                "file_size_limit": 2 * 1024 * 1024,
                "allowed_mime_types": ["image/jpeg", "image/png", "image/webp"],
            },
        )
        if create_resp.status_code not in (200, 201, 409):
            raise RuntimeError(f"Supabase Storage bucket setup failed (HTTP {create_resp.status_code})")
        return {"configured": True, "created": True, "bucket": bucket_name, "public": False}


def _upload_object_bytes(
    conn: Any,
    *,
    bucket: str,
    object_path: str,
    data: bytes,
    mime_type: str,
) -> None:
    """Upload sanitized image bytes to private Supabase Storage (or isolated local store in SQLite mode)."""
    if _use_supabase_storage(conn):
        url = f"{settings.supabase_url}/storage/v1/object/{bucket}/{object_path}"
        hdrs = _supabase_headers(mime_type)
        hdrs["x-upsert"] = "false"
        with httpx.Client(timeout=10.0) as client:
            resp = client.post(url, headers=hdrs, content=data)
            if resp.status_code not in (200, 201):
                raise RuntimeError(f"Storage upload failed (HTTP {resp.status_code})")
        return

    # Local isolated private storage (SQLite dev / unit tests — NEVER in webroot or DB)
    root = _get_local_store_root().resolve()
    target = (root / object_path).resolve()
    if not str(target).startswith(str(root)):
        raise ValueError("Invalid storage object path.")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)


def _delete_object_bytes(conn: Any, *, bucket: str, object_path: str) -> bool:
    """Delete an object from private Supabase Storage or local private store."""
    if not object_path:
        return False
    if _use_supabase_storage(conn):
        url = f"{settings.supabase_url}/storage/v1/object/{bucket}/{object_path}"
        with httpx.Client(timeout=10.0) as client:
            resp = client.delete(url, headers=_supabase_headers())
            return resp.status_code in (200, 204, 404)

    root = _get_local_store_root().resolve()
    target = (root / object_path).resolve()
    if str(target).startswith(str(root)) and target.exists():
        target.unlink(missing_ok=True)
        return True
    return False


def _sign_local_media_token(evidence_id: int, expires_at_unix: int) -> str:
    nonce = secrets.token_hex(8)
    payload = f"{evidence_id}:{expires_at_unix}:{nonce}"
    sig = hmac.new(
        settings.jwt_secret_key.encode("utf-8"),
        payload.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    raw = f"{payload}:{sig}".encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii")


def verify_and_read_local_signed_media(conn: Any, token: str) -> Tuple[bytes, str]:
    """Validate short-lived HMAC media token + expiry + DB status and stream sanitized bytes."""
    try:
        decoded = base64.urlsafe_b64decode(token.encode("ascii")).decode("utf-8")
        parts = decoded.split(":")
        if len(parts) != 4:
            raise ValueError("malformed token")
        ev_id_str, exp_str, nonce, provided_sig = parts
        evidence_id = int(ev_id_str)
        exp_unix = int(exp_str)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Liên kết xem bằng chứng không hợp lệ.",
        ) from exc

    expected_sig = hmac.new(
        settings.jwt_secret_key.encode("utf-8"),
        f"{evidence_id}:{exp_unix}:{nonce}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(expected_sig, provided_sig):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Chữ ký liên kết xem bằng chứng không hợp lệ.",
        )

    if int(time.time()) > exp_unix:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Liên kết xem bằng chứng đã hết hạn. Vui lòng tải lại để cấp liên kết mới.",
        )

    row = conn.execute(
        """
        SELECT evidence_id, storage_object_path, mime_type, upload_status, expires_at
        FROM attendance_evidence
        WHERE evidence_id = ?
        """,
        (evidence_id,),
    ).fetchone()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy bằng chứng.")
    if str(row["upload_status"]) != "uploaded" or not row["storage_object_path"]:
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="Bằng chứng đã hết hạn lưu trữ hoặc không còn khả dụng.",
        )

    exp_dt = _parse_ts_utc(row["expires_at"])
    if exp_dt is not None and _utc_now() > exp_dt:
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="Bằng chứng đã hết thời hạn lưu trữ theo chính sách bảo mật.",
        )

    root = _get_local_store_root().resolve()
    target = (root / str(row["storage_object_path"])).resolve()
    if not str(target).startswith(str(root)) or not target.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tệp bằng chứng không còn tồn tại.")

    return target.read_bytes(), str(row["mime_type"] or "image/jpeg")


def _generate_signed_url(
    conn: Any,
    *,
    evidence_id: int,
    bucket: str,
    object_path: str,
    ttl_seconds: int,
) -> Tuple[str, str]:
    """Return `(short_lived_signed_url, expires_at_iso_utc)` without ever exposing raw bucket paths publicly."""
    now_dt = _utc_now()
    exp_dt = now_dt + datetime.timedelta(seconds=ttl_seconds)

    if _use_supabase_storage(conn):
        sign_endpoint = f"{settings.supabase_url}/storage/v1/object/sign/{bucket}/{object_path}"
        with httpx.Client(timeout=10.0) as client:
            resp = client.post(
                sign_endpoint,
                headers=_supabase_headers("application/json"),
                json={"expiresIn": ttl_seconds},
            )
            if resp.status_code != 200:
                raise RuntimeError(f"Failed to issue signed URL (HTTP {resp.status_code})")
            signed_rel = resp.json().get("signedURL") or resp.json().get("signedUrl")
            if not signed_rel:
                raise RuntimeError("Supabase Storage did not return signedURL")
            if signed_rel.startswith("http"):
                return signed_rel, exp_dt.isoformat()
            prefix = "/storage/v1" if not signed_rel.startswith("/storage/v1") else ""
            return f"{settings.supabase_url}{prefix}{signed_rel}", exp_dt.isoformat()

    token = _sign_local_media_token(evidence_id, int(exp_dt.timestamp()))
    return f"/api/attendance-evidence/media/{token}", exp_dt.isoformat()


# =============================================================================
# 5. FAULT-ISOLATED POST-ATTENDANCE EVIDENCE CAPTURE
# =============================================================================

def capture_and_store_attendance_evidence(
    conn: Any,
    *,
    attendance_id: int,
    employee_id: str,
    event_type: str,
    image_data: str | bytes,
    trigger_reason: str,
    evidence_type: str = "face_snapshot",
    captured_at: Optional[datetime.datetime] = None,
) -> Dict[str, Any]:
    """Validate, upload to private bucket, and persist evidence metadata for an already-committed attendance event.

    STRICT FAULT ISOLATION:
    - Any validation or storage outage records an `upload_status='failed'` metadata row (zero raw image data)
      and NEVER raises out to lose or roll back the committed attendance record.
    """
    policy = load_evidence_runtime_policy(conn)
    bucket = str(policy["storage_bucket"])
    retention_days = int(policy["retention_days"])
    max_bytes = int(policy["max_file_bytes"])

    cap_dt = _utc_now(captured_at)
    exp_dt = cap_dt + datetime.timedelta(days=retention_days)
    cap_str = _fmt_ts(cap_dt)
    exp_str = _fmt_ts(exp_dt)

    # Verify explicit biometric consent record exists for this employee
    consent_verified = False
    try:
        fp_row = conn.execute(
            "SELECT consent_given FROM face_profiles WHERE employee_id = ?",
            (employee_id,),
        ).fetchone()
        consent_verified = bool(fp_row and fp_row["consent_given"])
    except Exception:
        if is_postgres_connection(conn):
            conn.rollback()

    clean_emp = "".join(ch for ch in employee_id.upper() if ch.isalnum() or ch in ("_", "-")) or "EMP"
    rand_hex = secrets.token_hex(8)
    object_path = (
        f"evidence/{cap_dt.strftime('%Y')}/{cap_dt.strftime('%m')}/{clean_emp}/"
        f"att_{attendance_id}_{event_type}_{cap_dt.strftime('%Y%m%dT%H%M%SZ')}_{rand_hex}.jpg"
    )

    upload_status = "uploaded"
    upload_error: Optional[str] = None
    mime_type: Optional[str] = None
    file_size: Optional[int] = None
    checksum: Optional[str] = None
    saved_path: Optional[str] = None

    try:
        sanitized_bytes, mime_type, checksum = validate_and_sanitize_evidence_image(
            image_data, max_file_bytes=max_bytes
        )
        file_size = len(sanitized_bytes)
        _upload_object_bytes(
            conn,
            bucket=bucket,
            object_path=object_path,
            data=sanitized_bytes,
            mime_type=mime_type,
        )
        saved_path = object_path
    except Exception as exc:
        upload_status = "failed"
        saved_path = None
        # Redacted safe error text (never leaks raw image payload or API keys)
        upload_error = str(exc)[:240] or "Lỗi tải ảnh bằng chứng lên kho lưu trữ."
        logger.warning(
            "Attendance evidence upload failed (attendance_id=%s, employee_id=%s, reason=%s): %s",
            attendance_id,
            employee_id,
            trigger_reason,
            upload_error,
        )

    evidence_id: Optional[int] = None
    try:
        cur = conn.execute(
            """
            INSERT INTO attendance_evidence (
                attendance_id, employee_id, event_type, evidence_type,
                storage_bucket, storage_object_path, mime_type, file_size_bytes,
                sha256_checksum, trigger_reason, upload_status, upload_error,
                consent_verified, captured_at, expires_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                attendance_id,
                employee_id,
                event_type,
                evidence_type,
                bucket,
                saved_path,
                mime_type,
                file_size,
                checksum,
                trigger_reason[:120],
                upload_status,
                upload_error,
                _bool_db(conn, consent_verified),
                cap_str,
                exp_str,
            ),
        )
        raw_id = cur.lastrowid
        if raw_id is None:
            ref = conn.execute(
                """
                SELECT evidence_id FROM attendance_evidence
                WHERE attendance_id = ? AND event_type = ?
                ORDER BY evidence_id DESC LIMIT 1
                """,
                (attendance_id, event_type),
            ).fetchone()
            evidence_id = int(ref["evidence_id"]) if ref else None
        else:
            evidence_id = int(raw_id)
        conn.commit()
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        logger.exception(
            "Failed persisting attendance_evidence metadata (attendance_id=%s remains committed)",
            attendance_id,
        )
        upload_status = "failed"
        upload_error = "Không thể lưu metadata bằng chứng chấm công."

    return {
        "captured": upload_status == "uploaded",
        "evidence_id": evidence_id,
        "upload_status": upload_status,
        "trigger_reason": trigger_reason,
        "captured_at": cap_str,
        "expires_at": exp_str,
        "upload_error": upload_error,
    }


# =============================================================================
# 6. EVIDENCE QUERIES, SIGNED VIEWING & RETENTION PURGE
# =============================================================================

def compute_effective_upload_status(row: Dict[str, Any], now_utc: Optional[datetime.datetime] = None) -> str:
    st = str(row.get("upload_status") or "none")
    if st == "uploaded":
        exp = _parse_ts_utc(row.get("expires_at"))
        if exp is not None and _utc_now(now_utc) > exp:
            return "expired"
        if not row.get("storage_object_path"):
            return "expired"
        return "available"
    if st in ("failed", "expired", "deleted"):
        return "expired" if st == "deleted" else st
    return "none"


def get_attendance_evidence_summary_map(
    conn: Any,
    attendance_ids: Iterable[int],
) -> Dict[int, Dict[str, Any]]:
    """Batch-resolve evidence indicator (`available` | `failed` | `expired` | `none`) for attendance IDs."""
    ids = [int(i) for i in set(attendance_ids) if i is not None]
    if not ids:
        return {}
    placeholders = ", ".join(["?"] * len(ids))
    rows = conn.execute(
        f"""
        SELECT evidence_id, attendance_id, event_type, upload_status, storage_object_path, expires_at, captured_at
        FROM attendance_evidence
        WHERE attendance_id IN ({placeholders})
        ORDER BY evidence_id DESC
        """,
        ids,
    ).fetchall()

    now_dt = _utc_now()
    grouped: Dict[int, List[Dict[str, Any]]] = {}
    for r in rows:
        d = dict(r)
        grouped.setdefault(int(d["attendance_id"]), []).append(d)

    out: Dict[int, Dict[str, Any]] = {}
    for aid in ids:
        ev_rows = grouped.get(aid, [])
        if not ev_rows:
            out[aid] = {"evidence_status": "none", "evidence_count": 0}
            continue
        statuses = [compute_effective_upload_status(er, now_dt) for er in ev_rows]
        if "available" in statuses:
            agg = "available"
        elif "failed" in statuses:
            agg = "failed"
        elif "expired" in statuses:
            agg = "expired"
        else:
            agg = "none"
        out[aid] = {
            "evidence_status": agg,
            "evidence_count": len(ev_rows),
        }
    return out


def list_evidence_for_attendance(
    conn: Any,
    *,
    attendance_id: int,
    actor: AuthenticatedUser,
    issue_signed_urls: bool = True,
    ip_address: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Return sanitized evidence list for one attendance record (NEVER exposes storage_object_path!)."""
    policy = load_evidence_runtime_policy(conn)
    ttl = int(policy["signed_url_ttl_seconds"])
    now_dt = _utc_now()

    rows = conn.execute(
        """
        SELECT
            evidence_id, attendance_id, employee_id, event_type, evidence_type,
            storage_bucket, storage_object_path, mime_type, file_size_bytes,
            trigger_reason, upload_status, upload_error, consent_verified,
            captured_at, expires_at, deleted_at, created_at
        FROM attendance_evidence
        WHERE attendance_id = ?
        ORDER BY evidence_id DESC
        """,
        (attendance_id,),
    ).fetchall()

    items: List[Dict[str, Any]] = []
    audited_any = False
    for r in rows:
        d = dict(r)
        eff_status = compute_effective_upload_status(d, now_dt)
        signed_url: Optional[str] = None
        signed_expires_at: Optional[str] = None
        signed_error: Optional[str] = None

        if issue_signed_urls and eff_status == "available" and d.get("storage_object_path"):
            try:
                signed_url, signed_expires_at = _generate_signed_url(
                    conn,
                    evidence_id=int(d["evidence_id"]),
                    bucket=str(d["storage_bucket"] or policy["storage_bucket"]),
                    object_path=str(d["storage_object_path"]),
                    ttl_seconds=ttl,
                )
            except Exception as exc:
                signed_error = "Không thể tạo liên kết xem ảnh tạm thời."
                logger.warning("Signed URL generation failed for evidence_id=%s: %s", d["evidence_id"], exc)

            write_review_audit_log(
                conn,
                actor_user_id=actor.user_id,
                actor_role=actor.role.value,
                action="evidence_viewed",
                attendance_id=int(d["attendance_id"]),
                evidence_id=int(d["evidence_id"]),
                note=f"Xem bằng chứng {d['event_type']} (TTL {ttl}s)",
                metadata={"event_type": d["event_type"], "ttl_seconds": ttl, "signed_ok": bool(signed_url)},
                ip_address=ip_address,
            )
            audited_any = True

        # SECURITY: NEVER include `storage_object_path` or `storage_bucket` internals in API output!
        items.append(
            {
                "evidence_id": int(d["evidence_id"]),
                "attendance_id": int(d["attendance_id"]),
                "employee_id": str(d["employee_id"]),
                "event_type": str(d["event_type"]),
                "evidence_type": str(d["evidence_type"]),
                "mime_type": d["mime_type"],
                "file_size_bytes": d["file_size_bytes"],
                "trigger_reason": str(d["trigger_reason"]),
                "upload_status": eff_status,
                "raw_upload_status": str(d["upload_status"]),
                "upload_error": d["upload_error"] or signed_error,
                "consent_verified": bool(d["consent_verified"]),
                "captured_at": str(d["captured_at"]),
                "expires_at": str(d["expires_at"]),
                "signed_url": signed_url,
                "signed_url_expires_at": signed_expires_at,
                "signed_url_ttl_seconds": ttl if signed_url else None,
            }
        )

    if audited_any:
        conn.commit()
    return items


def issue_single_evidence_signed_url(
    conn: Any,
    *,
    evidence_id: int,
    actor: AuthenticatedUser,
    ttl_override: Optional[int] = None,
    ip_address: Optional[str] = None,
) -> Dict[str, Any]:
    """Issue a short-lived signed URL for a single authorized evidence record and audit the access."""
    policy = load_evidence_runtime_policy(conn)
    ttl = int(ttl_override) if ttl_override is not None else int(policy["signed_url_ttl_seconds"])
    ttl = max(1, min(900, ttl))

    row = conn.execute(
        """
        SELECT
            ev.evidence_id, ev.attendance_id, ev.employee_id, ev.event_type,
            ev.storage_bucket, ev.storage_object_path, ev.upload_status, ev.expires_at,
            e.department_id
        FROM attendance_evidence ev
        JOIN employees e ON e.employee_id = ev.employee_id
        WHERE ev.evidence_id = ?
        """,
        (evidence_id,),
    ).fetchone()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy bằng chứng chấm công.")

    d = dict(row)
    eff_status = compute_effective_upload_status(d)
    if eff_status != "available" or not d.get("storage_object_path"):
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="Bằng chứng chấm công không khả dụng hoặc đã hết hạn lưu trữ.",
        )

    signed_url, signed_expires_at = _generate_signed_url(
        conn,
        evidence_id=int(d["evidence_id"]),
        bucket=str(d["storage_bucket"] or policy["storage_bucket"]),
        object_path=str(d["storage_object_path"]),
        ttl_seconds=ttl,
    )
    write_review_audit_log(
        conn,
        actor_user_id=actor.user_id,
        actor_role=actor.role.value,
        action="evidence_signed_url_issued",
        attendance_id=int(d["attendance_id"]),
        evidence_id=int(d["evidence_id"]),
        note=f"Cấp liên kết xem bằng chứng tạm thời ({ttl}s)",
        metadata={"ttl_seconds": ttl},
        ip_address=ip_address,
    )
    conn.commit()
    return {
        "evidence_id": int(d["evidence_id"]),
        "attendance_id": int(d["attendance_id"]),
        "signed_url": signed_url,
        "signed_url_expires_at": signed_expires_at,
        "signed_url_ttl_seconds": ttl,
    }


def purge_expired_attendance_evidence(
    conn: Any,
    *,
    actor_user_id: str,
    actor_role: str,
    now_override: Optional[datetime.datetime] = None,
) -> Dict[str, Any]:
    """Securely delete expired attendance evidence images past their configured retention period."""
    now_dt = _utc_now(now_override)
    now_str = _fmt_ts(now_dt)

    rows = conn.execute(
        """
        SELECT evidence_id, attendance_id, storage_bucket, storage_object_path, expires_at
        FROM attendance_evidence
        WHERE upload_status = 'uploaded'
        """
    ).fetchall()

    purged_ids: List[int] = []
    failed_ids: List[int] = []
    for r in rows:
        exp_dt = _parse_ts_utc(r["expires_at"])
        if exp_dt is None or exp_dt > now_dt:
            continue
        ev_id = int(r["evidence_id"])
        att_id = int(r["attendance_id"])
        try:
            if r["storage_object_path"]:
                _delete_object_bytes(
                    conn,
                    bucket=str(r["storage_bucket"] or settings.evidence_storage_bucket),
                    object_path=str(r["storage_object_path"]),
                )
            conn.execute(
                """
                UPDATE attendance_evidence
                SET upload_status = 'expired',
                    storage_object_path = NULL,
                    deleted_at = ?
                WHERE evidence_id = ?
                """,
                (now_str, ev_id),
            )
            write_review_audit_log(
                conn,
                actor_user_id=actor_user_id,
                actor_role=actor_role,
                action="evidence_retention_purged",
                attendance_id=att_id,
                evidence_id=ev_id,
                previous_status="uploaded",
                new_status="expired",
                note="Xóa ảnh bằng chứng hết hạn theo chính sách lưu trữ (retention).",
            )
            purged_ids.append(ev_id)
        except Exception:
            logger.exception("Failed purging expired evidence_id=%s", ev_id)
            failed_ids.append(ev_id)

    conn.commit()
    return {
        "purged_count": len(purged_ids),
        "failed_count": len(failed_ids),
        "purged_evidence_ids": purged_ids,
        "checked_at": now_str,
    }
