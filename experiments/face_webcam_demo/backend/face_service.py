"""Enrollment, matching, and short-lived server-side recognition grants."""

from __future__ import annotations

import hashlib
import secrets
import sqlite3
import threading
import time

import numpy as np
from cryptography.fernet import Fernet

from config import DUPLICATE_THRESHOLD, ENROLL_CONSISTENCY, ENROLL_SAMPLES, MATCH_THRESHOLD, MODEL_NAME, RECOGNITION_TTL_SECONDS, SECOND_BEST_MARGIN
from database import decrypt_embedding, encrypt_embedding
from face_engine import Observation


class FaceConflict(ValueError):
    pass


def enroll_profile(
    conn: sqlite3.Connection,
    cipher: Fernet,
    employee_id: int,
    observations: list[Observation],
    consent: bool,
    now: str,
) -> dict:
    if not consent:
        raise ValueError("Cần xác nhận đồng ý thu thập dữ liệu khuôn mặt.")
    if len(observations) != ENROLL_SAMPLES:
        raise ValueError(f"Cần đúng {ENROLL_SAMPLES} frame đạt chất lượng.")
    if any(not face.quality_ok for face in observations):
        raise ValueError("Có frame không đạt chất lượng; hãy chụp lại.")
    vectors = [face.embedding for face in observations]
    for i in range(len(vectors)):
        for j in range(i + 1, len(vectors)):
            if float(np.dot(vectors[i], vectors[j])) < ENROLL_CONSISTENCY:
                raise ValueError("Các frame không giống cùng một khuôn mặt; hãy đăng ký lại.")
    representative = np.mean(vectors, axis=0)
    representative /= np.linalg.norm(representative)

    conn.execute("BEGIN IMMEDIATE")
    try:
        employee = conn.execute("SELECT id, employee_code, full_name, is_active FROM employees WHERE id = ?", (employee_id,)).fetchone()
        if employee is None or not employee["is_active"]:
            raise ValueError("Nhân viên không tồn tại hoặc đã bị vô hiệu hóa.")
        if conn.execute("SELECT 1 FROM face_profiles WHERE employee_id = ?", (employee_id,)).fetchone():
            raise FaceConflict("Nhân viên đã có hồ sơ khuôn mặt. Hãy xóa hồ sơ cũ trước khi đăng ký lại.")
        for existing in conn.execute("SELECT employee_id, embedding FROM face_profiles"):
            vector = decrypt_embedding(existing["embedding"], cipher)
            if float(np.dot(representative, vector)) >= DUPLICATE_THRESHOLD:
                raise FaceConflict("Khuôn mặt có thể đã thuộc hồ sơ khác. Cần quản trị viên xác minh trước khi đăng ký.")
        conn.execute(
            "INSERT INTO face_profiles(employee_id, embedding, model_name, sample_count, consent_at, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (employee_id, encrypt_embedding(representative, cipher), MODEL_NAME, len(vectors), now, now, now),
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return {"employee_id": employee_id, "employee_code": employee["employee_code"], "full_name": employee["full_name"], "sample_count": len(vectors)}


def match_face(conn: sqlite3.Connection, cipher: Fernet, observation: Observation) -> dict | None:
    candidates = []
    rows = conn.execute(
        """SELECT e.id, e.employee_code, e.full_name, e.department, e.position, fp.embedding
           FROM face_profiles fp JOIN employees e ON e.id = fp.employee_id
           WHERE e.is_active = 1"""
    ).fetchall()
    for row in rows:
        similarity = float(np.dot(observation.embedding, decrypt_embedding(row["embedding"], cipher)))
        candidates.append((similarity, row))
    candidates.sort(key=lambda pair: pair[0], reverse=True)
    if not candidates:
        return None
    best_score, best = candidates[0]
    second_score = candidates[1][0] if len(candidates) > 1 else None
    if best_score < MATCH_THRESHOLD or (second_score is not None and best_score - second_score < SECOND_BEST_MARGIN):
        return None
    return {
        "employee_id": best["id"],
        "employee_code": best["employee_code"],
        "full_name": best["full_name"],
        "department": best["department"],
        "position": best["position"],
        "similarity": round(best_score, 4),
    }


class RecognitionGrants:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._grants: dict[str, tuple[int, float]] = {}

    def issue(self, employee_id: int) -> str:
        token = secrets.token_urlsafe(32)
        digest = hashlib.sha256(token.encode()).hexdigest()
        with self._lock:
            now = time.monotonic()
            self._grants = {key: value for key, value in self._grants.items() if value[1] > now}
            self._grants[digest] = (employee_id, now + RECOGNITION_TTL_SECONDS)
        return token

    def consume(self, token: str) -> int:
        if not isinstance(token, str) or len(token) > 200:
            raise ValueError("Phiên nhận diện không hợp lệ.")
        digest = hashlib.sha256(token.encode()).hexdigest()
        with self._lock:
            grant = self._grants.pop(digest, None)
        if grant is None or grant[1] <= time.monotonic():
            raise ValueError("Phiên nhận diện đã hết hạn hoặc đã dùng. Hãy nhận diện lại.")
        return grant[0]


class ScanCooldown:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._last: dict[str, float] = {}

    def allow(self, client_key: str, interval: float) -> bool:
        now = time.monotonic()
        with self._lock:
            previous = self._last.get(client_key, 0.0)
            if now - previous < interval:
                return False
            self._last[client_key] = now
            return True

