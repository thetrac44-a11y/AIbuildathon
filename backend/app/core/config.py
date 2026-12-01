import os
from typing import List
from pydantic import BaseModel
from dotenv import load_dotenv

load_dotenv()


class Settings(BaseModel):
    app_name: str = os.getenv("APP_NAME", "HR Attendance Copilot API")
    app_env: str = os.getenv("APP_ENV", "development")
    version: str = "1.0.0"
    database_url: str = os.getenv("DATABASE_URL", "sqlite:///./hr_attendance.db")
    jwt_secret_key: str = os.getenv(
        "JWT_SECRET_KEY",
        "dev-only-jwt-secret-key-change-in-production-32bytes",
    )
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = int(os.getenv("JWT_EXPIRE_MINUTES", "480"))
    allow_manager_employee_read: bool = os.getenv("ALLOW_MANAGER_EMPLOYEE_READ", "true").lower() == "true"
    cors_origins: List[str] = [
        origin.strip()
        for origin in os.getenv(
            "CORS_ORIGINS",
            "http://localhost:5173,http://127.0.0.1:5173,http://localhost:5174,http://127.0.0.1:5174",
        ).split(",")
        if origin.strip()
    ]

    # Business rules from PDF specification
    work_start_time: str = "08:30:00"
    work_end_time: str = "17:30:00"
    lunch_break_hours: float = 1.0
    standard_work_hours: float = 8.0
    late_grace_minutes: int = 5
    company_timezone: str = os.getenv("COMPANY_TIMEZONE", "Asia/Ho_Chi_Minh")
    ai_query_timeout_seconds: int = 3
    ai_query_max_rows: int = 200

    # Phase 3 LLM Provider settings (API keys are read dynamically from env, NEVER stored in DB)
    llm_provider: str = os.getenv("LLM_PROVIDER", "gemini")
    llm_model: str = os.getenv("LLM_MODEL", "gemini-2.5-flash")
    llm_timeout_seconds: float = float(os.getenv("LLM_TIMEOUT_SECONDS", "12.0"))
    llm_max_retries: int = int(os.getenv("LLM_MAX_RETRIES", "2"))

    # HR Policy RAG settings (Gemini Embedding API + Supabase pgvector 768-d; API key stays env-only)
    gemini_embedding_model: str = os.getenv("GEMINI_EMBEDDING_MODEL", "gemini-embedding-001")
    hr_policy_embedding_dim: int = 768
    hr_policy_match_threshold: float = float(os.getenv("HR_POLICY_MATCH_THRESHOLD", "0.65"))
    hr_policy_match_count: int = int(os.getenv("HR_POLICY_MATCH_COUNT", "5"))

    # Face Recognition & Separate Face Attendance Kiosk settings
    face_model_name: str = os.getenv("FACE_MODEL_NAME", "buffalo_l")
    face_model_version: str = os.getenv("FACE_MODEL_VERSION", "v1")
    face_model_root: str = os.getenv("FACE_MODEL_ROOT", "")
    face_onnx_provider: str = os.getenv("FACE_ONNX_PROVIDER", "CPUExecutionProvider")
    face_embedding_dim: int = int(os.getenv("FACE_EMBEDDING_DIM", "512"))
    face_min_face_size: int = int(os.getenv("FACE_MIN_FACE_SIZE", "80"))
    face_min_brightness: float = float(os.getenv("FACE_MIN_BRIGHTNESS", "40.0"))
    face_max_image_bytes: int = int(os.getenv("FACE_MAX_IMAGE_BYTES", str(2 * 1024 * 1024)))
    face_max_image_pixels: int = int(os.getenv("FACE_MAX_IMAGE_PIXELS", "12000000"))
    face_match_threshold: float = float(os.getenv("FACE_MATCH_THRESHOLD", "0.45"))
    face_second_best_margin: float = float(os.getenv("FACE_SECOND_BEST_MARGIN", "0.06"))
    face_enroll_min_samples: int = int(os.getenv("FACE_ENROLL_MIN_SAMPLES", "3"))
    face_enroll_max_samples: int = int(os.getenv("FACE_ENROLL_MAX_SAMPLES", "6"))
    face_enroll_consistency: float = float(os.getenv("FACE_ENROLL_CONSISTENCY", "0.35"))
    face_duplicate_threshold: float = float(os.getenv("FACE_DUPLICATE_THRESHOLD", "0.55"))
    face_auto_load_on_startup: bool = os.getenv("FACE_AUTO_LOAD_ON_STARTUP", "false").lower() == "true"

    # Liveness Detection & Optional Presentation Attack Detection (PAD) ONNX settings
    face_liveness_min_frames: int = int(os.getenv("FACE_LIVENESS_MIN_FRAMES", "3"))
    face_liveness_max_frames: int = int(os.getenv("FACE_LIVENESS_MAX_FRAMES", "6"))
    face_liveness_min_score: float = float(os.getenv("FACE_LIVENESS_MIN_SCORE", "0.55"))
    face_liveness_consistency_threshold: float = float(os.getenv("FACE_LIVENESS_CONSISTENCY_THRESHOLD", "0.55"))
    face_pad_model_path: str = os.getenv("FACE_PAD_MODEL_PATH", "")
    face_pad_threshold: float = float(os.getenv("FACE_PAD_THRESHOLD", "0.60"))

    # Kiosk device session & cookie settings (persistent HttpOnly cookies; NEVER store secrets in JS)
    kiosk_pairing_ttl_minutes: int = int(os.getenv("KIOSK_PAIRING_TTL_MINUTES", "15"))
    kiosk_session_ttl_minutes: int = int(os.getenv("KIOSK_SESSION_TTL_MINUTES", "720"))
    kiosk_refresh_ttl_hours: int = int(os.getenv("KIOSK_REFRESH_TTL_HOURS", "720"))
    kiosk_cookie_secure: bool = os.getenv(
        "KIOSK_COOKIE_SECURE",
        "true" if os.getenv("APP_ENV", "development").lower() == "production" else "false",
    ).lower() == "true"
    kiosk_cookie_samesite: str = os.getenv("KIOSK_COOKIE_SAMESITE", "lax")
    kiosk_cookie_domain: str = os.getenv("KIOSK_COOKIE_DOMAIN", "")
    kiosk_online_timeout_seconds: int = int(os.getenv("KIOSK_ONLINE_TIMEOUT_SECONDS", "120"))

    # Kiosk auto check-in/check-out policy defaults (can be tuned via system_settings / env)
    kiosk_auto_punch_enabled: bool = os.getenv("KIOSK_AUTO_PUNCH_ENABLED", "true").lower() == "true"
    kiosk_checkin_window_start: str = os.getenv("KIOSK_CHECKIN_WINDOW_START", "06:00")
    kiosk_checkin_window_end: str = os.getenv("KIOSK_CHECKIN_WINDOW_END", "13:00")
    kiosk_checkout_earliest_time: str = os.getenv("KIOSK_CHECKOUT_EARLIEST_TIME", "12:00")
    kiosk_min_checkout_after_checkin_minutes: int = int(
        os.getenv("KIOSK_MIN_CHECKOUT_AFTER_CHECKIN_MINUTES", "15")
    )
    kiosk_employee_cooldown_seconds: int = int(os.getenv("KIOSK_EMPLOYEE_COOLDOWN_SECONDS", "60"))
    kiosk_scan_interval_ms: int = int(os.getenv("KIOSK_SCAN_INTERVAL_MS", "1800"))

    # Attendance Evidence & Review (Phase 1) — private Storage bucket, short-lived signed URLs & retention
    evidence_capture_policy: str = os.getenv("EVIDENCE_CAPTURE_POLICY", "special_cases").strip().lower()
    evidence_storage_bucket: str = os.getenv("EVIDENCE_STORAGE_BUCKET", "attendance-evidence").strip()
    evidence_retention_days: int = int(os.getenv("EVIDENCE_RETENTION_DAYS", "90"))
    evidence_signed_url_ttl_seconds: int = int(os.getenv("EVIDENCE_SIGNED_URL_TTL_SECONDS", "120"))
    evidence_max_file_bytes: int = int(os.getenv("EVIDENCE_MAX_FILE_BYTES", str(1024 * 1024)))
    evidence_local_store_dir: str = os.getenv("EVIDENCE_LOCAL_STORE_DIR", "").strip()

    # Supabase Auth & Hybrid Migration settings (secret/service_role key stays strictly backend-only)
    supabase_url: str = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
    supabase_anon_key: str = (
        os.getenv("SUPABASE_ANON_KEY") or os.getenv("SUPABASE_PUBLISHABLE_KEY") or ""
    ).strip()
    supabase_secret_key: str = (
        os.getenv("SUPABASE_SECRET_KEY") or os.getenv("SUPABASE_SERVICE_ROLE_KEY") or ""
    ).strip()
    supabase_jwt_secret: str = os.getenv("SUPABASE_JWT_SECRET", "").strip()
    supabase_auth_enabled: bool = os.getenv("SUPABASE_AUTH_ENABLED", "true").lower() == "true"
    auth_migration_mode: str = os.getenv("AUTH_MIGRATION_MODE", "hybrid").strip().lower()
    app_base_url: str = os.getenv("APP_BASE_URL", "http://localhost:5173").strip().rstrip("/")
    supabase_auth_redirect_url: str = os.getenv("SUPABASE_AUTH_REDIRECT_URL", "").strip()
    supabase_invite_expiry_seconds: int = int(os.getenv("SUPABASE_INVITE_EXPIRY_SECONDS", "86400"))
    supabase_smtp_configured: bool = os.getenv("SUPABASE_SMTP_CONFIGURED", "false").lower() == "true"

    def get_auth_redirect_url(self) -> str:
        if self.supabase_auth_redirect_url:
            return self.supabase_auth_redirect_url
        return f"{self.app_base_url.rstrip('/')}/auth/callback"

    def get_reset_password_redirect_url(self) -> str:
        return f"{self.app_base_url.rstrip('/')}/reset-password"

    def is_supabase_admin_configured(self) -> bool:
        return bool(self.supabase_auth_enabled and self.supabase_url and self.supabase_secret_key)

    def is_supabase_jwt_configured(self) -> bool:
        return bool(self.supabase_auth_enabled and (self.supabase_url or self.supabase_jwt_secret))

    def validate_runtime_security(self) -> None:
        """Refuse insecure startup in production with default/short JWT secret."""
        if self.auth_migration_mode not in ("hybrid", "supabase_only"):
            raise RuntimeError(
                "CONFIG ERROR: AUTH_MIGRATION_MODE chỉ chấp nhận 'hybrid' hoặc 'supabase_only'."
            )
        if self.app_env.lower() == "production":
            if (
                len(self.jwt_secret_key) < 32
                or self.jwt_secret_key.startswith("dev-only")
                or self.jwt_secret_key.startswith("change-this")
            ):
                raise RuntimeError(
                    "SECURITY ERROR: JWT_SECRET_KEY phải được cấu hình riêng tối thiểu 32 ký tự khi APP_ENV=production."
                )
            if "*" in self.cors_origins:
                raise RuntimeError(
                    "SECURITY ERROR: Không được dùng CORS wildcard '*' khi bật allow_credentials=True trong production."
                )


settings = Settings()
