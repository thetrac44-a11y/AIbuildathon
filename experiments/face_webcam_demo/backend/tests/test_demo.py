"""Isolated logic tests; never touch data/demo.db or a real webcam."""

from __future__ import annotations

import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from attendance_service import AttendanceConflict, mark_attendance
from database import connect, decrypt_embedding, encrypt_embedding, get_cipher, init_db
from face_engine import FaceInputError, Observation, require_one
from face_service import FaceConflict, RecognitionGrants, enroll_profile, match_face


TZ = timezone(timedelta(hours=7))


def vector(index: int) -> np.ndarray:
    value = np.zeros(512, dtype=np.float32)
    value[index] = 1.0
    return value


def observation(index: int, quality: bool = True) -> Observation:
    return Observation([10, 10, 180, 180], .98, vector(index), 100.0, 170, quality, "OK" if quality else "Ảnh kém")


class DemoLogicTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name)
        self.db_path = self.path / "demo.db"
        init_db(self.db_path)
        self.conn = connect(self.db_path)
        self.cipher = get_cipher(self.path / "face.key")
        for code, name in [("TEST001", "Người thử 1"), ("TEST002", "Người thử 2")]:
            self.conn.execute(
                "INSERT INTO employees(employee_code, full_name, department, position, created_at) VALUES (?, ?, 'Test', 'Volunteer', '2026-11-28T08:00:00+07:00')",
                (code, name),
            )
        self.conn.commit()

    def tearDown(self) -> None:
        self.conn.close()
        self.temp.cleanup()

    def enroll(self, employee_id: int, face_index: int) -> dict:
        return enroll_profile(self.conn, self.cipher, employee_id, [observation(face_index) for _ in range(4)], True, "2026-11-28T08:00:00+07:00")

    def test_no_one_and_multiple_faces(self) -> None:
        with self.assertRaises(FaceInputError):
            require_one([])
        self.assertEqual(require_one([observation(0)]).face_size, 170)
        with self.assertRaises(FaceInputError):
            require_one([observation(0), observation(1)])
        with self.assertRaises(FaceInputError):
            require_one([observation(0, False)])

    def test_enrollment_requires_consent_and_blocks_duplicate_profiles(self) -> None:
        with self.assertRaises(ValueError):
            enroll_profile(self.conn, self.cipher, 1, [observation(0) for _ in range(4)], False, "now")
        self.enroll(1, 0)
        with self.assertRaises(FaceConflict):
            self.enroll(1, 0)
        with self.assertRaises(FaceConflict):
            self.enroll(2, 0)
        with self.assertRaises(ValueError):
            enroll_profile(self.conn, self.cipher, 2, [observation(1), observation(1), observation(1), observation(2)], True, "now")

    def test_encryption_and_recognition_survive_reopen(self) -> None:
        self.enroll(1, 0)
        raw = self.conn.execute("SELECT embedding FROM face_profiles WHERE employee_id = 1").fetchone()[0]
        self.assertNotEqual(raw, vector(0).tobytes())
        self.assertEqual(len(decrypt_embedding(raw, self.cipher)), 512)
        self.conn.close()
        self.conn = connect(self.db_path)
        cipher_after_restart = get_cipher(self.path / "face.key")
        self.assertEqual(match_face(self.conn, cipher_after_restart, observation(0))["employee_code"], "TEST001")
        self.assertIsNone(match_face(self.conn, cipher_after_restart, observation(1)))

    def test_employee_code_unique(self) -> None:
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute(
                "INSERT INTO employees(employee_code, full_name, department, position, created_at) VALUES ('TEST001','Again','Test','Test','now')"
            )
        self.conn.rollback()

    def test_recognition_grant_is_one_time(self) -> None:
        grants = RecognitionGrants()
        token = grants.issue(1)
        self.assertEqual(grants.consume(token), 1)
        with self.assertRaises(ValueError):
            grants.consume(token)
        with self.assertRaises(ValueError):
            grants.consume("forged-token")

    def test_attendance_sequence_and_persistence(self) -> None:
        at = datetime(2026, 11, 28, 8, 2, 15, tzinfo=TZ)
        with self.assertRaises(AttendanceConflict):
            mark_attendance(self.conn, 1, "check-out", at)
        check_in = mark_attendance(self.conn, 1, "check-in", at)
        self.assertEqual(check_in["work_date"], "2026-11-28")
        with self.assertRaises(AttendanceConflict):
            mark_attendance(self.conn, 1, "check-in", at + timedelta(seconds=1))
        with self.assertRaises(AttendanceConflict):
            mark_attendance(self.conn, 1, "check-out", at)
        check_out = mark_attendance(self.conn, 1, "check-out", at + timedelta(seconds=1))
        self.assertEqual(check_out["action"], "check-out")
        with self.assertRaises(AttendanceConflict):
            mark_attendance(self.conn, 1, "check-out", at + timedelta(seconds=2))
        self.conn.close()
        self.conn = connect(self.db_path)
        row = self.conn.execute("SELECT check_in, check_out, status FROM attendance WHERE employee_id = 1").fetchone()
        self.assertEqual(row["status"], "completed")
        self.assertIsNotNone(row["check_out"])


if __name__ == "__main__":
    unittest.main()
