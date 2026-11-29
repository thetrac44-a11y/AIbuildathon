"""Configuration for the standalone, loopback-only webcam demo."""

from __future__ import annotations

import os
from datetime import timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
MODEL_ROOT = ROOT / "models"
DB_PATH = DATA_DIR / "demo.db"
KEY_PATH = DATA_DIR / "face.key"
FRONTEND_DIR = ROOT / "frontend"

MODEL_NAME = "buffalo_l"
PROVIDER = "CPUExecutionProvider"
LOCAL_TZ = timezone(timedelta(hours=7), "UTC+07")
ENROLL_SAMPLES = 4
MIN_FACE_SIZE = 80
MIN_BRIGHTNESS = 40.0
MAX_IMAGE_BYTES = 8 * 1024 * 1024
MAX_IMAGE_PIXELS = 12_000_000
RECOGNITION_TTL_SECONDS = 45
SCAN_COOLDOWN_SECONDS = 2.0

# Experimental values only. Calibrate on consenting participants before real use.
MATCH_THRESHOLD = float(os.getenv("FACE_DEMO_MATCH_THRESHOLD", "0.45"))
SECOND_BEST_MARGIN = float(os.getenv("FACE_DEMO_SECOND_BEST_MARGIN", "0.06"))
ENROLL_CONSISTENCY = float(os.getenv("FACE_DEMO_ENROLL_CONSISTENCY", "0.35"))
DUPLICATE_THRESHOLD = float(os.getenv("FACE_DEMO_DUPLICATE_THRESHOLD", "0.55"))

