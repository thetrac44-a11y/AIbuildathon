"""FastAPI workflow tests with a mock face engine and temporary SQLite."""

from __future__ import annotations

import base64
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import main as demo_main
from face_engine import Observation


def frame(tone: int) -> str:
    image = np.full((280, 280, 3), tone, dtype=np.uint8)
    ok, encoded = cv2.imencode(".jpg", image)
    assert ok
    return "data:image/jpeg;base64," + base64.b64encode(encoded).decode()


class FakeEngine:
    ready = True
    error = None

    def __init__(self) -> None:
        self.mode = "known"

    def observe(self, image: np.ndarray) -> list[Observation]:
        if self.mode == "none":
            return []
        vector = np.zeros(512, dtype=np.float32)
        vector[1 if self.mode == "unknown" else 0] = 1
        quality = self.mode != "poor"
        face = Observation([50, 50, 200, 200], .98, vector, 110.0, 150, quality, "OK" if quality else "Ảnh thiếu sáng")
        return [face, face] if self.mode == "multi" else [face]


class ApiWorkflowTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.engine = FakeEngine()
        self.app = demo_main.create_app(root / "demo.db", root / "face.key", self.engine)
        self.client_context = TestClient(self.app, base_url="http://127.0.0.1")
        self.client = self.client_context.__enter__()
        self.cooldown_patch = patch.object(demo_main, "SCAN_COOLDOWN_SECONDS", 0.0)
        self.cooldown_patch.start()
        self.frames = [frame(tone) for tone in (90, 100, 110, 120)]

    def tearDown(self) -> None:
        self.cooldown_patch.stop()
        self.client_context.__exit__(None, None, None)
        self.temp.cleanup()

    def employee(self, code: str = "D001") -> dict:
        result = self.client.post("/api/employees", json={
            "employee_code": code, "full_name": "Người đồng ý test", "department": "Demo", "position": "Volunteer",
        })
        self.assertEqual(result.status_code, 201, result.text)
        return result.json()

    def enroll(self, employee_id: int) -> None:
        result = self.client.post("/api/face/enroll", json={"employee_id": employee_id, "consent": True, "frames": self.frames})
        self.assertEqual(result.status_code, 200, result.text)

    def recognize(self) -> dict:
        result = self.client.post("/api/face/recognize", json={"image": self.frames[0]})
        self.assertEqual(result.status_code, 200, result.text)
        return result.json()

    def test_camera_frame_preview_states(self) -> None:
        self.assertTrue(self.client.get("/api/health").json()["model_ready"])
        for mode, expected_count in [("none", 0), ("known", 1), ("multi", 2)]:
            self.engine.mode = mode
            response = self.client.post("/api/face/preview", json={"image": self.frames[0]})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(len(response.json()["faces"]), expected_count)
        self.engine.mode = "poor"
        response = self.client.post("/api/face/preview", json={"image": self.frames[0]})
        self.assertFalse(response.json()["faces"][0]["quality_ok"])
        self.assertEqual(self.client.post("/api/face/preview", json={"image": "bad"}).status_code, 400)

    def test_enrollment_requires_consent_and_unique_code(self) -> None:
        employee = self.employee()
        duplicate = self.client.post("/api/employees", json={
            "employee_code": "D001", "full_name": "Other", "department": "Demo", "position": "Volunteer",
        })
        self.assertEqual(duplicate.status_code, 409)
        denied = self.client.post("/api/face/enroll", json={"employee_id": employee["id"], "consent": False, "frames": self.frames})
        self.assertEqual(denied.status_code, 400)
        self.enroll(employee["id"])
        self.assertEqual(self.client.post("/api/face/enroll", json={"employee_id": employee["id"], "consent": True, "frames": self.frames}).status_code, 409)
        second = self.employee("D002")
        suspected = self.client.post("/api/face/enroll", json={"employee_id": second["id"], "consent": True, "frames": self.frames})
        self.assertEqual(suspected.status_code, 409)
        self.assertTrue(self.client.get("/api/employees").json()[1]["has_face"])

    def test_recognize_unknown_and_attendance_flow(self) -> None:
        employee = self.employee()
        self.enroll(employee["id"])
        self.engine.mode = "unknown"
        self.assertFalse(self.recognize()["recognized"])
        self.engine.mode = "multi"
        self.assertEqual(self.client.post("/api/face/recognize", json={"image": self.frames[0]}).status_code, 400)
        self.engine.mode = "known"
        early = self.recognize()["recognition_token"]
        self.assertEqual(self.client.post("/api/attendance/check-out", json={"recognition_token": early}).status_code, 409)
        token = self.recognize()["recognition_token"]
        checked_in = self.client.post("/api/attendance/check-in", json={"recognition_token": token})
        self.assertEqual(checked_in.status_code, 200, checked_in.text)
        self.assertEqual(self.client.post("/api/attendance/check-in", json={"recognition_token": token}).status_code, 400)
        duplicate = self.recognize()["recognition_token"]
        self.assertEqual(self.client.post("/api/attendance/check-in", json={"recognition_token": duplicate}).status_code, 409)
        checkout_token = self.recognize()["recognition_token"]
        checked_out = self.client.post("/api/attendance/check-out", json={"recognition_token": checkout_token})
        self.assertEqual(checked_out.status_code, 200, checked_out.text)
        again = self.recognize()["recognition_token"]
        self.assertEqual(self.client.post("/api/attendance/check-out", json={"recognition_token": again}).status_code, 409)
        self.assertEqual(self.client.get("/api/attendance").json()[0]["status"], "completed")
        self.assertGreaterEqual(len(self.client.get("/api/scan-logs").json()), 2)
        self.assertEqual(self.client.get("/api/dashboard").json()["check_ins"], 1)

    def test_profile_delete_and_disable(self) -> None:
        employee = self.employee()
        self.enroll(employee["id"])
        self.assertEqual(self.client.delete(f"/api/face/profiles/{employee['id']}").status_code, 200)
        self.assertFalse(self.client.get("/api/employees").json()[0]["has_face"])
        self.assertEqual(self.client.patch(f"/api/employees/{employee['id']}", json={"is_active": False}).status_code, 200)
        self.assertEqual(self.client.post("/api/face/enroll", json={"employee_id": employee["id"], "consent": True, "frames": self.frames}).status_code, 400)


if __name__ == "__main__":
    unittest.main()
