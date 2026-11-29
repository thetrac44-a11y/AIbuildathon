"""SQLite storage and encryption for the standalone demo."""

from __future__ import annotations

import os
import sqlite3
from contextlib import closing
from pathlib import Path

import numpy as np
from cryptography.fernet import Fernet, InvalidToken

from config import DB_PATH, KEY_PATH


SCHEMA = """
CREATE TABLE IF NOT EXISTS employees (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    employee_code TEXT NOT NULL UNIQUE,
    full_name TEXT NOT NULL,
    department TEXT NOT NULL,
    position TEXT NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 1 CHECK(is_active IN (0, 1)),
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS face_profiles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    employee_id INTEGER NOT NULL UNIQUE REFERENCES employees(id) ON DELETE CASCADE,
    embedding BLOB NOT NULL,
    model_name TEXT NOT NULL,
    sample_count INTEGER NOT NULL,
    consent_at TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS attendance (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    employee_id INTEGER NOT NULL REFERENCES employees(id) ON DELETE CASCADE,
    work_date TEXT NOT NULL,
    check_in TEXT NOT NULL,
    check_out TEXT,
    status TEXT NOT NULL CHECK(status IN ('checked_in', 'completed')),
    source TEXT NOT NULL DEFAULT 'face',
    created_at TEXT NOT NULL,
    UNIQUE(employee_id, work_date)
);
CREATE TABLE IF NOT EXISTS scan_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    employee_id INTEGER REFERENCES employees(id) ON DELETE SET NULL,
    scan_time TEXT NOT NULL,
    result TEXT NOT NULL,
    similarity REAL,
    message TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_attendance_date ON attendance(work_date DESC);
CREATE INDEX IF NOT EXISTS idx_scan_logs_time ON scan_logs(scan_time DESC);
CREATE INDEX IF NOT EXISTS idx_face_profiles_employee ON face_profiles(employee_id);
"""


def connect(path: Path = DB_PATH) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=10, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 10000")
    return conn


def init_db(path: Path = DB_PATH) -> None:
    with closing(connect(path)) as conn:
        conn.executescript(SCHEMA)
        conn.commit()


def get_cipher(key_path: Path = KEY_PATH) -> Fernet:
    configured = os.getenv("FACE_DEMO_KEY")
    if configured:
        return Fernet(configured.encode("ascii"))
    key_path.parent.mkdir(parents=True, exist_ok=True)
    if not key_path.exists():
        key = Fernet.generate_key()
        try:
            descriptor = os.open(key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            pass
        else:
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(key)
                handle.flush()
                os.fsync(handle.fileno())
    return Fernet(key_path.read_bytes().strip())


def encrypt_embedding(embedding: np.ndarray, cipher: Fernet) -> bytes:
    vector = np.asarray(embedding, dtype="<f4").reshape(-1)
    if vector.size != 512 or not np.isfinite(vector).all():
        raise ValueError("Embedding cần có 512 giá trị hữu hạn.")
    return cipher.encrypt(vector.tobytes())


def decrypt_embedding(value: bytes, cipher: Fernet) -> np.ndarray:
    try:
        vector = np.frombuffer(cipher.decrypt(value), dtype="<f4").copy()
    except InvalidToken as exc:
        raise RuntimeError("Không giải mã được embedding; kiểm tra khóa demo.") from exc
    if vector.size != 512 or not np.isfinite(vector).all():
        raise RuntimeError("Embedding trong database không hợp lệ.")
    norm = float(np.linalg.norm(vector))
    if norm == 0:
        raise RuntimeError("Embedding trong database có norm bằng 0.")
    return vector / norm

