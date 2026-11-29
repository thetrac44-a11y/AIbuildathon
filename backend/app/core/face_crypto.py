"""Versioned authenticated encryption for 512-d face embeddings.

Security principles:
- NEVER store plaintext embeddings in the database.
- NEVER read or write a plaintext key file in the repository (no FaceFlow `face.key`).
- Read keys dynamically from environment (`FACE_ENCRYPTION_KEY`, optional `FACE_ENCRYPTION_FALLBACK_KEYS`).
- Refuse automatic fallback keys when APP_ENV=production.
- Support key rotation cleanly via `v<id>:<fernet_token>` ciphertext envelopes.
"""

from __future__ import annotations

import base64
import hashlib
import os
from typing import List, Tuple

import numpy as np
from cryptography.fernet import Fernet, InvalidToken

from app.core.config import settings

KEY_PREFIX_SEP = ":"
DEFAULT_KEY_VERSION = "v1"


class FaceCryptoError(RuntimeError):
    """Raised when biometric encryption keys are missing or decryption fails."""


def _normalize_fernet_key(raw_key: str) -> bytes:
    cleaned = raw_key.strip()
    if not cleaned:
        raise FaceCryptoError("Khóa mã hóa sinh trắc học không được để trống.")
    try:
        # Validate direct Fernet key (32-byte urlsafe base64)
        Fernet(cleaned.encode("ascii"))
        return cleaned.encode("ascii")
    except Exception:
        # Derive deterministic 32-byte Fernet key from high-entropy secret string (>=32 chars)
        if len(cleaned) < 32:
            raise FaceCryptoError(
                "FACE_ENCRYPTION_KEY phải là Fernet key chuẩn hoặc chuỗi bí mật tối thiểu 32 ký tự."
            )
        digest = hashlib.sha256(cleaned.encode("utf-8")).digest()
        return base64.urlsafe_b64encode(digest)


def _load_key_ring() -> List[Tuple[str, Fernet]]:
    """Return ordered list of `(key_version, Fernet)` with primary key first."""
    ring: List[Tuple[str, Fernet]] = []
    primary_version = os.getenv("FACE_ENCRYPTION_KEY_VERSION", DEFAULT_KEY_VERSION).strip() or DEFAULT_KEY_VERSION
    env_primary = os.getenv("FACE_ENCRYPTION_KEY", "").strip()

    if env_primary:
        ring.append((primary_version, Fernet(_normalize_fernet_key(env_primary))))
    else:
        if settings.app_env.lower() == "production":
            raise FaceCryptoError(
                "SECURITY ERROR: FACE_ENCRYPTION_KEY bắt buộc phải được cấu hình khi APP_ENV=production."
            )
        # Development / test fallback derived from JWT secret (never persisted to disk)
        dev_seed = f"hr-copilot-dev-face-key::{settings.jwt_secret_key}"
        dev_key = base64.urlsafe_b64encode(hashlib.sha256(dev_seed.encode("utf-8")).digest())
        ring.append((f"{primary_version}-dev", Fernet(dev_key)))

    # Optional rotation fallback keys: "v0:<key>,v1:<key>"
    fallbacks = os.getenv("FACE_ENCRYPTION_FALLBACK_KEYS", "").strip()
    if fallbacks:
        for idx, item in enumerate(fallbacks.split(",")):
            token = item.strip()
            if not token:
                continue
            if ":" in token:
                ver, raw = token.split(":", 1)
                ver = ver.strip() or f"fallback-{idx}"
            else:
                ver, raw = f"fallback-{idx}", token
            ring.append((ver, Fernet(_normalize_fernet_key(raw))))
    return ring


def encrypt_embedding(embedding: np.ndarray, expected_dim: int = 512) -> str:
    """Serialize L2-normalized float32 embedding and encrypt as versioned UTF-8 ciphertext."""
    vector = np.asarray(embedding, dtype="<f4").reshape(-1)
    if vector.size != expected_dim or not np.isfinite(vector).all():
        raise ValueError(f"Embedding phải có đúng {expected_dim} phần tử hữu hạn.")
    norm = float(np.linalg.norm(vector))
    if norm <= 0.0:
        raise ValueError("Embedding có norm bằng 0, không hợp lệ.")
    unit_vec = (vector / norm).astype("<f4")
    ring = _load_key_ring()
    key_version, cipher = ring[0]
    token_str = cipher.encrypt(unit_vec.tobytes()).decode("ascii")
    return f"{key_version}{KEY_PREFIX_SEP}{token_str}"


def decrypt_embedding(ciphertext: str, expected_dim: int = 512) -> np.ndarray:
    """Decrypt versioned ciphertext back into a unit-norm float32 numpy vector."""
    if not isinstance(ciphertext, str) or not ciphertext.strip():
        raise FaceCryptoError("Ciphertext embedding rỗng hoặc không hợp lệ.")
    raw = ciphertext.strip()
    key_ver_hint = None
    token_part = raw
    if KEY_PREFIX_SEP in raw:
        key_ver_hint, token_part = raw.split(KEY_PREFIX_SEP, 1)

    ring = _load_key_ring()
    ordered = list(ring)
    if key_ver_hint:
        ordered.sort(key=lambda pair: 0 if pair[0] == key_ver_hint else 1)

    token_bytes = token_part.encode("ascii")
    decrypted: bytes | None = None
    for _, cipher in ordered:
        try:
            decrypted = cipher.decrypt(token_bytes)
            break
        except InvalidToken:
            continue

    if decrypted is None:
        raise FaceCryptoError("Không thể giải mã embedding; vui lòng kiểm tra FACE_ENCRYPTION_KEY.")

    vector = np.frombuffer(decrypted, dtype="<f4").copy()
    if vector.size != expected_dim or not np.isfinite(vector).all():
        raise FaceCryptoError(
            f"Kích thước embedding sau giải mã ({vector.size}) không khớp kỳ vọng ({expected_dim})."
        )
    norm = float(np.linalg.norm(vector))
    if norm <= 0.0:
        raise FaceCryptoError("Embedding sau giải mã có norm bằng 0.")
    return (vector / norm).astype(np.float32)
