"""Read-only local demo readiness check. Run: python backend/scripts/doctor.py."""
from __future__ import annotations

import importlib.util
import os
from pathlib import Path
import sys


BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
sys.path.insert(0, str(BACKEND))


def check(name: str, ok: bool, detail: str = '') -> bool:
    print(f"{'OK' if ok else 'MISSING'}  {name}{': ' + detail if detail else ''}")
    return ok


def main() -> int:
    from dotenv import load_dotenv

    load_dotenv(BACKEND / '.env')
    required = ('fastapi', 'pydantic', 'docx', 'pypdf', 'sqlglot', 'psycopg', 'supabase', 'onnxruntime')
    core_checks = [check(f'Python module {name}', importlib.util.find_spec(name) is not None) for name in required]
    face_checks = [check(f'Face module {name}', importlib.util.find_spec(name) is not None) for name in ('cv2', 'insightface')]
    from app.services.face_service import resolve_model_root
    from app.core.config import settings

    pack = resolve_model_root() / 'models' / settings.face_model_name
    required_models = ('det_10g.onnx', 'w600k_r50.onnx', '2d106det.onnx')
    missing_models = [name for name in required_models if not (pack / name).is_file()]
    model_ok = check('Face model pack', not missing_models,
                     str(pack) + (f"; missing: {', '.join(missing_models)}" if missing_models else ''))
    key = os.getenv('FACE_ENCRYPTION_KEY', '')
    try:
        from cryptography.fernet import Fernet
        Fernet(key.encode())
        key_ok = True
    except (ValueError, UnicodeError):
        key_ok = False
    check('FACE_ENCRYPTION_KEY', key_ok, 'valid Fernet key' if key_ok else 'set in backend/.env or secret store')
    portal_ok = check('Portal dependencies', (ROOT / 'frontend/node_modules/@supabase/supabase-js').is_dir())
    kiosk_ok = check('Kiosk dependencies', (ROOT / 'kiosk-frontend/node_modules/vite').is_dir())
    print('Camera access on another device requires HTTPS. This does not test recognition accuracy or liveness.')
    return 0 if all((*core_checks, *face_checks, model_ok, key_ok, portal_ok, kiosk_ok)) else 1


if __name__ == '__main__':
    raise SystemExit(main())
